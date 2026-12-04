"""SPY/QQQ 1-minute history from IBKR, stored on disk (v2 phase 2a; owner "yes" to the research-first plan, 2026-12-05).

Gate A (Dec 20) needs SPY/QQQ from 2016 (DATA-PLAN-2026-12-05, set D) including 2022 to backtest the opening-range breakout and the noise-area
momentum strategies. Free from IBKR, but IBKR answers one session of 1-minute bars per request and allows about 60
history requests per 10 minutes, so about 5,500 requests (2 names x 11 years) take a few nights. This job:

* runs only while the US market is closed, from 30 minutes after the close to 30 minutes before the open, a few
  requests per engine loop, through the feed's own pacing and breaker (the live feed starts each session with its
  10-minute IBKR history window untouched);
* works newest day first, so 2022 onward arrives first, then 2016-2021;
* resumes where it stopped: a day already on disk is never asked again;
* knows which days traded from IBKR's own daily bars (one request per symbol per year), because the platform's
  holiday table only covers 2026-2027. A day without a daily bar is a holiday. An EMPTY minute answer on a trading
  day is an error (ib_async returns an empty list on IBKR errors such as pacing or no data), never a holiday: it is
  retried at least 6 hours later, and after 3 empty answers it is listed under ``failed`` in the quality report;
* writes one gzip CSV per symbol per day: ``<root>/<SYMBOL>/<yyyy>/<mm>/<dd>.csv.gz`` (ts UTC, open, high, low, close,
  volume). CSV, not Parquet: no new dependency; phase 3 can convert;
* keeps a quality report (``quality.json``): days stored, days with no session, short days (early closes), and days
  with missing minutes inside the session, so a backtest can see every gap.

Research data only: it never feeds an order or a fill.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import threading
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from .market_clock import NY, is_open

SYMBOLS = ("SPY", "QQQ")
START = date(2016, 1, 4)      # DATA-PLAN-2026-12-05 set D: 2016 onward (first session of 2016)
REQUESTS_PER_STEP = 25         # per engine loop (~5 min): ~300 an hour, under the feed's own cap of 55 per 10 minutes
FULL_SESSION = 390             # 09:30-16:00
SHORT_SESSION = 210            # 09:30-13:00 early close
OPEN = time(9, 30)
MARGIN = timedelta(minutes=30)  # no backfill from 30 min before the open until 30 min after the close
RETRY_AFTER = timedelta(hours=6)
MAX_TRIES = 3
MAX_EMPTY_PER_STEP = 3          # several empty answers in a row look like pacing trouble: stop until the next loop


def allowed(now: datetime) -> bool:
    """Outside the regular session and its 30-minute margins on both sides."""
    return not (is_open(now) or is_open(now + MARGIN) or is_open(now - MARGIN))


def default_root(env: Optional[dict] = None) -> Path:
    """``~/OptionsData/ibkr/underlying_1min`` (DATA-PLAN-2026-12-05: market data stays on the Mac, outside the repo)."""
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home())
    return Path(env.get("OPTPLAT_HISTORY_DIR") or home / "OptionsData" / "ibkr" / "underlying_1min")


def day_path(root: Path, symbol: str, day: date) -> Path:
    return root / symbol / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}.csv.gz"


def weekdays_newest_first(start: date, end: date) -> list[date]:
    out, d = [], end
    while d >= start:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def check_day(day: date, bars: Sequence[dict]) -> dict[str, Any]:
    """Count the session's minutes and the missing ones (a gap of more than one minute between bars)."""
    times = sorted(datetime.fromisoformat(b["ts"]).astimezone(NY) for b in bars)
    missing = 0
    for a, b in zip(times, times[1:]):
        missing += max(0, int((b - a).total_seconds() // 60) - 1)
    first = times[0].time() if times else None
    if first is not None and first > OPEN:
        missing += int((datetime.combine(day, first) - datetime.combine(day, OPEN)).total_seconds() // 60)
    kind = "full" if len(times) >= FULL_SESSION - 5 else "short" if len(times) >= SHORT_SESSION - 5 else "partial"
    return {"bars": len(times), "missing_minutes": missing, "kind": kind,
            "first": first.isoformat() if first else None, "last": times[-1].time().isoformat() if times else None}


def write_day(path: Path, bars: Sequence[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts", "open", "high", "low", "close", "volume"])
    for b in sorted(bars, key=lambda x: x["ts"]):
        w.writerow([b["ts"], b["open"], b["high"], b["low"], b["close"], b["volume"]])
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", newline="") as fh:
        fh.write(buf.getvalue())
    os.replace(tmp, path)


def read_day(path: Path) -> list[dict]:
    with gzip.open(path, "rt", newline="") as fh:
        return [{"ts": r["ts"], **{k: float(r[k]) for k in ("open", "high", "low", "close", "volume")}}
                for r in csv.DictReader(fh)]


class MinuteBackfill:
    def __init__(self, feed: Any, root: Path, *, symbols: Sequence[str] = SYMBOLS, start: date = START,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.feed, self.root, self.symbols, self.start, self.clock = feed, Path(root), tuple(symbols), start, clock
        self._lock = threading.Lock()
        self.quality = self._load_quality()
        self.remaining: Optional[int] = None   # days left after the last step; None = not counted yet

    # ---- quality report -----------------------------------------------------------------------------------------
    def _qpath(self) -> Path:
        return self.root / "quality.json"

    def _load_quality(self) -> dict[str, Any]:
        try:
            q = json.loads(self._qpath().read_text())
        except (OSError, ValueError):
            q = {}
        # "no_session" (before 2026-12-05 fix) came from empty minute answers, which may have been IBKR errors: drop it
        # so those days are checked against the trading calendar and asked again.
        q.pop("no_session", None)
        for key in ("days", "calendar", "holidays", "empty", "failed"):
            q.setdefault(key, {})
            for s in self.symbols:
                q[key].setdefault(s, [] if key in ("holidays", "failed") else {})
        q.setdefault("last_error", None)
        q.setdefault("last_step_at", None)
        return q

    def _save_quality(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._qpath().with_suffix(".tmp")
        tmp.write_text(json.dumps(self.quality, sort_keys=True))
        os.replace(tmp, self._qpath())

    # ---- the job --------------------------------------------------------------------------------------------------
    def todo(self, symbol: str) -> list[date]:
        """Weekdays from yesterday (New York) back to ``start``: not on disk, not a holiday, not failed 3 times."""
        today = self.clock().astimezone(NY).date()
        skip = set(self.quality["holidays"][symbol]) | set(self.quality["failed"][symbol])
        return [d for d in weekdays_newest_first(self.start, today - timedelta(days=1))
                if d.isoformat() not in skip and not day_path(self.root, symbol, d).exists()]

    def has_work(self) -> bool:
        """True until every day is stored, a holiday or failed (keepawake holds the Mac awake meanwhile)."""
        return self.remaining is None or self.remaining > 0

    def _calendar(self, symbol: str, year: int) -> tuple[Optional[set[str]], bool]:
        """(trading days of ``year``, whether a request was spent). Past years are asked once; the current year again
        each new day."""
        today = self.clock().astimezone(NY).date()
        cal = self.quality["calendar"][symbol].get(str(year))
        if cal is not None and (year < today.year or cal.get("fetched") == today.isoformat()):
            return set(cal["days"]), False
        days = self.feed.session_days(symbol, year)
        self.quality["calendar"][symbol][str(year)] = {"fetched": today.isoformat(),
                                                       "days": [d.isoformat() for d in days]}
        return {d.isoformat() for d in days}, True

    def step(self, max_requests: int = REQUESTS_PER_STEP) -> dict[str, Any]:
        """Fetch up to ``max_requests`` missing days, newest first, alternating symbols. Near or in market hours:
        does nothing."""
        out: dict[str, Any] = {"fetched": 0, "stored": 0, "holidays": 0, "empty": 0, "skipped": None, "error": None}
        now = self.clock()
        if not allowed(now):
            out["skipped"] = "market open or within 30 minutes of it: live trading keeps the IBKR history budget"
            return out
        if not self._lock.acquire(blocking=False):
            out["skipped"] = "a backfill step is already running"
            return out
        try:
            queues = {s: self.todo(s) for s in self.symbols}
            self._run(queues, out, max_requests, now)
            if not out["error"]:
                self.quality["last_error"] = None
            return out
        finally:
            self.remaining = sum(len(self.todo(s)) for s in self.symbols)
            self.quality["last_step_at"] = now.isoformat()
            self._save_quality()
            self._lock.release()

    def _run(self, queues: dict[str, list[date]], out: dict[str, Any], max_requests: int, now: datetime) -> None:
        empty_in_a_row = 0
        while out["fetched"] < max_requests and any(queues.values()):
            for s in self.symbols:
                if not queues[s] or out["fetched"] >= max_requests:
                    continue
                day = queues[s].pop(0)
                key = day.isoformat()
                tries = self.quality["empty"][s].get(key)
                if tries and now - datetime.fromisoformat(tries["last"]) < RETRY_AFTER:
                    continue
                try:
                    cal, spent = self._calendar(s, day.year)
                    out["fetched"] += int(spent)
                    if key not in cal:
                        self.quality["holidays"][s].append(key)
                        out["holidays"] += 1
                        continue
                    if out["fetched"] >= max_requests:
                        queues[s].insert(0, day)
                        continue
                    bars = self.feed.minute_bars(s, day)
                except Exception as exc:  # noqa: BLE001 - pacing, breaker or timeout: stop, retry next loop
                    out["error"] = f"{s} {day}: {type(exc).__name__}: {str(exc)[:120]}"
                    self.quality["last_error"] = out["error"]
                    return
                out["fetched"] += 1
                if not bars:
                    n = (tries or {}).get("n", 0) + 1
                    self.quality["empty"][s][key] = {"n": n, "last": now.isoformat()}
                    if n >= MAX_TRIES:
                        self.quality["failed"][s].append(key)
                    out["empty"] += 1
                    empty_in_a_row += 1
                    if empty_in_a_row >= MAX_EMPTY_PER_STEP:
                        out["error"] = f"{s} {day}: {empty_in_a_row} empty IBKR answers in a row; pausing until next loop"
                        self.quality["last_error"] = out["error"]
                        return
                    continue
                empty_in_a_row = 0
                write_day(day_path(self.root, s, day), bars)
                self.quality["days"][s][key] = check_day(day, bars)
                self.quality["empty"][s].pop(key, None)
                out["stored"] += 1

    def report(self) -> dict[str, Any]:
        """Progress and gaps per symbol, for GET /api/minute-history."""
        today = self.clock().astimezone(NY).date()
        total = len(weekdays_newest_first(self.start, today - timedelta(days=1)))
        per = {}
        for s in self.symbols:
            days = self.quality["days"][s]
            stored = sorted(days)
            gappy = sorted(d for d, q in days.items() if q["missing_minutes"] > 0 or q["kind"] == "partial")
            per[s] = {"days_stored": len(days), "holidays": len(self.quality["holidays"][s]),
                      "empty_waiting_retry": len(self.quality["empty"][s]) - len(self.quality["failed"][s]),
                      "failed_days": len(self.quality["failed"][s]),
                      "failed_sample": sorted(self.quality["failed"][s])[-10:],
                      "calendar_years": sorted(self.quality["calendar"][s]),
                      "weekdays_wanted": total, "oldest": stored[0] if stored else None,
                      "newest": stored[-1] if stored else None,
                      "short_days": sum(1 for q in days.values() if q["kind"] == "short"),
                      "days_with_missing_minutes": len(gappy), "gap_days_sample": gappy[-10:],
                      "missing_minutes_total": sum(q["missing_minutes"] for q in days.values())}
        return {"root": str(self.root), "start": self.start.isoformat(), "symbols": per,
                "remaining": self.remaining, "allowed_now": allowed(self.clock()),
                "last_error": self.quality.get("last_error"), "last_step_at": self.quality.get("last_step_at"),
                "note": "Research history only. Runs from 30 min after the close to 30 min before the open, through "
                        "the feed's own IBKR pacing. Empty answers on trading days are retried, never taken as holidays."}


def find_feed(provider: Any) -> Optional[Any]:
    """The platform's own IBKR feed behind the provider wrappers, if it can fetch minute bars."""
    seen, obj = 0, provider
    while obj is not None and seen < 5:
        if callable(getattr(obj, "minute_bars", None)):
            return obj
        obj = getattr(obj, "primary", None) or getattr(obj, "_request", None)
        seen += 1
    return None
