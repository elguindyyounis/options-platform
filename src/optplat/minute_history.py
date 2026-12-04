"""SPY/QQQ 1-minute history from IBKR, stored on disk (v2 phase 2a; owner "yes" to the research-first plan, 2026-12-05).

Gate A (Dec 20) needs SPY/QQQ from 2016 (DATA-PLAN-2026-12-05, set D) including 2022 to backtest the opening-range breakout and the noise-area
momentum strategies. Free from IBKR, but IBKR answers one session of 1-minute bars per request and allows about 60
history requests per 10 minutes, so about 5,500 requests (2 names x 11 years) take a few nights. This job:

* runs only while the US market is closed, a few requests per engine loop, through the feed's own pacing and breaker
  (it can never starve live trading of IBKR history requests);
* works newest day first, so 2022 onward arrives first, then 2016-2021;
* resumes where it stopped: a day already on disk, or known to have no session (a holiday), is never asked again;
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

from .market_clock import NY, session_status

SYMBOLS = ("SPY", "QQQ")
START = date(2016, 1, 4)      # DATA-PLAN-2026-12-05 set D: 2016 onward (first session of 2016)
REQUESTS_PER_STEP = 25         # per engine loop (~5 min): ~300 an hour, under the feed's own cap of 55 per 10 minutes
FULL_SESSION = 390             # 09:30-16:00
SHORT_SESSION = 210            # 09:30-13:00 early close
OPEN = time(9, 30)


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

    # ---- quality report -----------------------------------------------------------------------------------------
    def _qpath(self) -> Path:
        return self.root / "quality.json"

    def _load_quality(self) -> dict[str, Any]:
        try:
            return json.loads(self._qpath().read_text())
        except (OSError, ValueError):
            return {"days": {s: {} for s in self.symbols}, "no_session": {s: [] for s in self.symbols},
                    "last_error": None, "last_step_at": None}

    def _save_quality(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._qpath().with_suffix(".tmp")
        tmp.write_text(json.dumps(self.quality, sort_keys=True))
        os.replace(tmp, self._qpath())

    # ---- the job --------------------------------------------------------------------------------------------------
    def todo(self, symbol: str) -> list[date]:
        """Weekdays from yesterday (New York) back to ``start`` not on disk and not known to have no session."""
        today = self.clock().astimezone(NY).date()
        empty = set(self.quality.get("no_session", {}).get(symbol, []))
        return [d for d in weekdays_newest_first(self.start, today - timedelta(days=1))
                if d.isoformat() not in empty and not day_path(self.root, symbol, d).exists()]

    def step(self, max_requests: int = REQUESTS_PER_STEP) -> dict[str, Any]:
        """Fetch up to ``max_requests`` missing days, newest first, alternating symbols. Market hours: does nothing."""
        out: dict[str, Any] = {"fetched": 0, "stored": 0, "no_session": 0, "skipped": None, "error": None}
        if session_status(self.clock())[0]:
            out["skipped"] = "market open: live trading keeps the IBKR history budget"
            return out
        if not self._lock.acquire(blocking=False):
            out["skipped"] = "a backfill step is already running"
            return out
        try:
            queues = {s: self.todo(s) for s in self.symbols}
            while out["fetched"] < max_requests and any(queues.values()):
                for s in self.symbols:
                    if not queues[s] or out["fetched"] >= max_requests:
                        continue
                    day = queues[s].pop(0)
                    try:
                        bars = self.feed.minute_bars(s, day)
                    except Exception as exc:  # noqa: BLE001 - pacing, breaker or timeout: stop, retry next loop
                        out["error"] = f"{s} {day}: {type(exc).__name__}: {str(exc)[:120]}"
                        self.quality["last_error"] = out["error"]
                        return out
                    out["fetched"] += 1
                    if not bars:
                        self.quality.setdefault("no_session", {}).setdefault(s, []).append(day.isoformat())
                        out["no_session"] += 1
                        continue
                    write_day(day_path(self.root, s, day), bars)
                    self.quality.setdefault("days", {}).setdefault(s, {})[day.isoformat()] = check_day(day, bars)
                    out["stored"] += 1
            if not out["error"]:
                self.quality["last_error"] = None
            return out
        finally:
            self.quality["last_step_at"] = self.clock().isoformat()
            self._save_quality()
            self._lock.release()

    def report(self) -> dict[str, Any]:
        """Progress and gaps per symbol, for GET /api/minute-history."""
        today = self.clock().astimezone(NY).date()
        total = len(weekdays_newest_first(self.start, today - timedelta(days=1)))
        per = {}
        for s in self.symbols:
            days = self.quality.get("days", {}).get(s, {})
            stored = sorted(days)
            gappy = sorted(d for d, q in days.items() if q["missing_minutes"] > 0 or q["kind"] == "partial")
            per[s] = {"days_stored": len(days), "no_session_days": len(self.quality.get("no_session", {}).get(s, [])),
                      "weekdays_wanted": total, "oldest": stored[0] if stored else None,
                      "newest": stored[-1] if stored else None,
                      "short_days": sum(1 for q in days.values() if q["kind"] == "short"),
                      "days_with_missing_minutes": len(gappy), "gap_days_sample": gappy[-10:],
                      "missing_minutes_total": sum(q["missing_minutes"] for q in days.values())}
        return {"root": str(self.root), "start": self.start.isoformat(), "symbols": per,
                "last_error": self.quality.get("last_error"), "last_step_at": self.quality.get("last_step_at"),
                "note": "Research history only. Runs while the market is closed, through the feed's own IBKR pacing."}


def find_feed(provider: Any) -> Optional[Any]:
    """The platform's own IBKR feed behind the provider wrappers, if it can fetch minute bars."""
    seen, obj = 0, provider
    while obj is not None and seen < 5:
        if callable(getattr(obj, "minute_bars", None)):
            return obj
        obj = getattr(obj, "primary", None) or getattr(obj, "_request", None)
        seen += 1
    return None
