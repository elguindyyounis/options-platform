"""ThetaData sets A-C: plan, fetch, store, check (DATA-PLAN-2026-12-05, "Build spec" item 2).

* Sets: A ``quote`` (1-minute NBBO), B ``greeks`` (1-minute first-order greeks and IV), both SPY/QQQ, 0-14 days to
  expiry, strikes within 5% of the day's open; C ``eod`` (end-of-day chain) and ``open_interest`` (whole chain).
* Days: the trading days of the IBKR set D calendar (``minute_history`` quality.json), newest first from the latest
  finished session (after 18:00 New York) back to 2016-01-01. The day's open and early closes come from set D too,
  so a day waits until set D has it. A holiday is never asked for.
* Storage: CSV.gz like set D (no new dependency), ``<root>/thetadata/<dataset>/<SYM>/<yyyy>/<mm>/<dd>.csv.gz`` plus a
  ``.quality.json`` beside it, written to a temp file, fsynced, then renamed. A SQLite manifest keeps rows, minutes,
  sha256 and size per file; a file whose size or mtime changed is re-hashed on start and fetched again on mismatch.
* One batch per run (launchd every 15 minutes) of at most ~14 minutes, 4 requests at a time, behind a mkdir lock.
  Stops below 50 GB free. While days are left it holds the Mac awake with a self-expiring ``caffeinate``.
* ThetaData errors: 429/474/571/572 wait and retry (backoff with jitter, inside the batch); 570 splits the day by
  expiration; 472 on a trading day and other errors are retried after 6 hours and listed as failed after 3 tries;
  471 (no permission) and the disk guard stop the run and alert the owner (NEEDS YOU). A Terminal that is not
  answering stops the run quietly: launchd restarts it.

Endpoint names and row fields follow the DATA-PLAN notes (thetadata.net docs, 2026-12-05); the setup script's
check-day test is the first real check against the Terminal.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import threading
import time as _time
from array import array
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from ..market_clock import NY
from ..minute_history import day_path, read_day

BASE_URL = "http://127.0.0.1:25503/v3"
SYMBOLS = ("SPY", "QQQ")
START = date(2016, 1, 1)
MAX_DTE = 14
BAND = 0.05                       # strikes within 5% of the day's open
CONCURRENCY = 4                   # ThetaData Options Standard: 4 concurrent requests
BATCH_S = 14 * 60
MIN_FREE_BYTES = 50 * 1024 ** 3
RETRY_AFTER = timedelta(hours=6)
MAX_TRIES = 3
MAX_WAIT_S = 30 * 60
NEW_DAY_AFTER = time(18, 0)       # a session counts as finished after 18:00 New York
FULL, SHORT = 390, 210
ALERT_EVERY = timedelta(hours=6)
HOLD_S = 1200                     # caffeinate hold; each run renews it, it ends by itself
LOCK_STALE_S = 30 * 60

TRANSIENT = {429, 474, 571, 572}
PERMISSION, NO_DATA, LARGE = 471, 472, 570


class Stop(Exception):
    """Stops the whole run: ``reason`` is permission, disk or terminal_down."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class Failed(Exception):
    """One day of one dataset failed; ``code`` is the ThetaData status or a short word."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Dataset:
    name: str
    set: str
    path: str
    intraday: bool

    def params(self, symbol: str, day: date, expiration: str = "*") -> dict[str, Any]:
        d = f"{day:%Y%m%d}"
        p: dict[str, Any] = {"symbol": symbol, "expiration": expiration}
        if self.intraday:
            p.update(date=d, interval="1m")
            if expiration == "*":
                p["max_dte"] = MAX_DTE
        elif self.name == "eod":
            p.update(start_date=d, end_date=d)
        else:
            p["date"] = d
        p["format"] = "ndjson"
        return p


DATASETS = (
    Dataset("quote", "A", "/option/history/quote", True),
    Dataset("greeks", "B", "/option/history/greeks/first_order", True),
    Dataset("eod", "C", "/option/history/eod", False),
    Dataset("open_interest", "C", "/option/history/open_interest", False),
)
EXPIRATIONS = "/option/list/expirations"


def parse_day(v: Any) -> Optional[date]:
    s = str(v or "").strip()[:10]
    try:
        return date.fromisoformat(s) if "-" in s else datetime.strptime(s[:8], "%Y%m%d").date()
    except ValueError:
        return None


# ------------------------------------------------------------------ HTTP client
class Client:
    """Reads ndjson rows from the local Terminal. Never prints a row."""

    def __init__(self, base: str = BASE_URL, timeout: float = 120.0, sleep: Callable[[float], None] = _time.sleep,
                 monotonic: Callable[[], float] = _time.monotonic) -> None:
        self.base, self.timeout, self.sleep, self.monotonic = base.rstrip("/"), timeout, sleep, monotonic
        self._open = build_opener(ProxyHandler({})).open  # localhost only: never through a proxy

    def rows(self, path: str, params: dict[str, Any], deadline: float) -> Iterator[dict[str, Any]]:
        """All rows of one request, following ``Next-Page``. Transient codes wait and retry until ``deadline``."""
        url: Optional[str] = f"{self.base}{path}?{urlencode(params)}"
        while url:
            resp = self._get(url, deadline)
            nxt = resp.headers.get("Next-Page")
            with resp:
                for raw in resp:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        raise Failed("partial") from None  # a cut-off answer: the day is retried later
                    if isinstance(row, dict):
                        yield row
            url = nxt if nxt and nxt.lower() != "null" else None

    def _get(self, url: str, deadline: float) -> Any:
        tries = 0
        while True:
            try:
                return self._open(url, timeout=self.timeout)
            except HTTPError as e:
                code = e.code
                e.close()
                if code == PERMISSION:
                    raise Stop("permission", "ThetaData answered 471 (no permission)") from None
                if code not in TRANSIENT:
                    raise Failed(str(code)) from None
            except (URLError, ConnectionError, TimeoutError) as e:
                raise Stop("terminal_down", type(e).__name__) from None
            tries += 1
            pause = min(60.0, 2.0 ** tries) * (0.5 + random.random())
            if self.monotonic() + pause > deadline:
                raise Failed("busy")  # still busy at the end of the batch: no try counted, next run asks again
            self.sleep(pause)


# ------------------------------------------------------------------ files
def file_path(root: Path, ds: Dataset, symbol: str, day: date) -> Path:
    return root / "thetadata" / ds.name / symbol / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}.csv.gz"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class DayStats:
    """Aggregates for the quality report (no raw rows)."""

    def __init__(self, day: date, expected: int, intraday: bool) -> None:
        self.day, self.expected, self.intraday = day, expected, intraday
        self.rows = self.crossed = self.locked = self.zero = self.unparsed = 0
        self.contracts: set[tuple] = set()
        self.minutes: set[str] = set()
        self.spreads = array("f")
        self.close = "13:00" if expected == SHORT else "16:00"

    def add(self, row: dict[str, Any]) -> None:
        self.rows += 1
        self.contracts.add((str(row.get("expiration")), str(row.get("strike")), str(row.get("right"))))
        if not self.intraday:
            return
        ts = str(row.get("timestamp") or "")
        hhmm = ts[11:16]
        if ts[:10] == self.day.isoformat() and "09:30" <= hhmm < self.close:
            self.minutes.add(hhmm)
        try:
            bid, ask = float(row["bid"]), float(row["ask"])
        except (KeyError, TypeError, ValueError):
            return
        if bid <= 0 or ask <= 0:
            self.zero += 1
        elif bid > ask:
            self.crossed += 1
        elif bid == ask:
            self.locked += 1
        else:
            self.spreads.append((ask - bid) / ((ask + bid) / 2) * 100)

    def report(self) -> dict[str, Any]:
        out: dict[str, Any] = {"day": self.day.isoformat(), "rows": self.rows, "contracts": len(self.contracts),
                               "unparsed": self.unparsed}
        if self.intraday:
            s = sorted(self.spreads)
            pct = (lambda q: round(s[min(len(s) - 1, int(q * len(s)))], 3) if s else None)
            out.update(minutes_expected=self.expected, minutes_present=len(self.minutes),
                       missing_minutes=max(0, self.expected - len(self.minutes)), crossed=self.crossed,
                       locked=self.locked, zero=self.zero, spread_pct_p50=pct(0.5), spread_pct_p90=pct(0.9),
                       spread_pct_p99=pct(0.99))
        return out


def keep(row: dict[str, Any], day: date, open_px: Optional[float], stats: DayStats) -> bool:
    """Sets A/B: 0-14 days to expiry and a strike within 5% of the open. A row that cannot be read is kept and
    counted (never silently dropped)."""
    if open_px is None:
        return True
    exp = parse_day(row.get("expiration"))
    try:
        strike = float(row.get("strike"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        strike = None
    if exp is None or strike is None:
        stats.unparsed += 1
        return True
    return 0 <= (exp - day).days <= MAX_DTE and abs(strike / open_px - 1) <= BAND


def day_rows(client: Client, ds: Dataset, sym: str, day: date, deadline: float) -> Iterator[dict[str, Any]]:
    """One day of one dataset. A 570 (too large) answer is asked again per expiration."""
    try:
        first = client.rows(ds.path, ds.params(sym, day), deadline)
        row = next(first, None)
    except Failed as f:
        if f.code != str(LARGE):
            raise
        yield from _split(client, ds, sym, day, deadline)
        return
    if row is not None:
        yield row
        yield from first


def _split(client: Client, ds: Dataset, sym: str, day: date, deadline: float) -> Iterator[dict[str, Any]]:
    exps = sorted({e for e in (parse_day(r.get("expiration")) for r in
                               client.rows(EXPIRATIONS, {"symbol": sym, "format": "ndjson"}, deadline)) if e})
    for exp in exps:
        if exp < day or (ds.intraday and (exp - day).days > MAX_DTE):
            continue
        try:
            yield from client.rows(ds.path, ds.params(sym, day, f"{exp:%Y%m%d}"), deadline)
        except Failed as f:
            if f.code != str(NO_DATA):  # one expiration with no quotes that day is fine
                raise


# ------------------------------------------------------------------ the job
class Job:
    def __init__(self, root: Path, history_root: Path, client: Client, *,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 monotonic: Callable[[], float] = _time.monotonic,
                 free_bytes: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free,
                 notify: Callable[[str], None] = lambda m: None,
                 spawn: Callable[[list[str]], Any] = lambda cmd: None,
                 symbols: tuple[str, ...] = SYMBOLS, datasets: tuple[Dataset, ...] = DATASETS,
                 start: date = START, batch_s: float = BATCH_S, concurrency: int = CONCURRENCY) -> None:
        self.root, self.history, self.client = Path(root), Path(history_root), client
        self.clock, self.monotonic, self.free_bytes, self.notify, self.spawn = clock, monotonic, free_bytes, notify, spawn
        self.symbols, self.datasets, self.start, self.batch_s, self.concurrency = symbols, datasets, start, batch_s, concurrency
        self.base = self.root / "thetadata"
        self._stop: Optional[Stop] = None
        self._q: Optional[dict[str, Any]] = None
        self._lock = threading.Lock()

    # ---- manifest
    def _db(self) -> sqlite3.Connection:
        self.base.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.base / "manifest.db")
        db.execute("CREATE TABLE IF NOT EXISTS files (dataset TEXT, symbol TEXT, day TEXT, path TEXT, rows INTEGER,"
                   " minutes INTEGER, sha256 TEXT, size INTEGER, mtime_ns INTEGER, fetched_at TEXT,"
                   " terminal_version TEXT, quality TEXT, PRIMARY KEY (dataset, symbol, day))")
        db.execute("CREATE TABLE IF NOT EXISTS attempts (dataset TEXT, symbol TEXT, day TEXT, tries INTEGER,"
                   " last_at TEXT, last_code TEXT, PRIMARY KEY (dataset, symbol, day))")
        return db

    def verify(self, db: sqlite3.Connection) -> int:
        """Drop manifest rows whose file is gone or changed (re-hashed only when size or mtime moved). Returns how
        many will be fetched again."""
        bad = 0
        for ds, sym, day, path, digest, size, mtime in db.execute(
                "SELECT dataset, symbol, day, path, sha256, size, mtime_ns FROM files").fetchall():
            p = Path(path)
            try:
                st = p.stat()
            except OSError:
                st = None
            if st is not None and (st.st_size, st.st_mtime_ns) == (size, mtime):
                continue
            if st is not None and sha256(p) == digest:
                db.execute("UPDATE files SET size=?, mtime_ns=? WHERE dataset=? AND symbol=? AND day=?",
                           (st.st_size, st.st_mtime_ns, ds, sym, day))
                continue
            if st is not None:
                p.unlink(missing_ok=True)
                p.with_name(p.name.replace(".csv.gz", ".quality.json")).unlink(missing_ok=True)
            db.execute("DELETE FROM files WHERE dataset=? AND symbol=? AND day=?", (ds, sym, day))
            bad += 1
        db.commit()
        return bad

    # ---- calendar (set D)
    def _setd(self, fresh: bool = False) -> dict[str, Any]:
        if self._q is None or fresh:
            try:
                self._q = json.loads((self.history / "quality.json").read_text())
            except (OSError, ValueError):
                self._q = {}
        return self._q

    def latest(self) -> date:
        now = self.clock().astimezone(NY)
        return now.date() if now.time() >= NEW_DAY_AFTER else now.date() - timedelta(days=1)

    def plan(self, db: sqlite3.Connection) -> tuple[list[tuple[Dataset, str, date]], dict[str, int]]:
        q = self._setd(fresh=True)
        cal, days_d = q.get("calendar") or {}, q.get("days") or {}
        done = {(r[0], r[1], r[2]) for r in db.execute("SELECT dataset, symbol, day FROM files")}
        att = {(r[0], r[1], r[2]): (r[3], r[4]) for r in db.execute(
            "SELECT dataset, symbol, day, tries, last_at FROM attempts")}
        now, last = self.clock(), self.latest()
        todo: list[tuple[Dataset, str, date]] = []
        counts = {"stored_total": len(done), "failed": 0, "waiting_retry": 0, "waiting_for_set_d": 0, "todo": 0}
        days: set[tuple[str, date]] = set()
        for sym in self.symbols:
            for year in (cal.get(sym) or {}).values():
                for d in year.get("days", []):
                    day = parse_day(d)
                    if day and self.start <= day <= last:
                        days.add((sym, day))
        for sym, day in sorted(days, key=lambda x: (x[1], x[0]), reverse=True):
            for ds in self.datasets:
                key = (ds.name, sym, day.isoformat())
                if key in done:
                    continue
                tries, last_at = att.get(key, (0, None))
                if tries >= MAX_TRIES:
                    counts["failed"] += 1
                elif last_at and now - datetime.fromisoformat(last_at) < RETRY_AFTER:
                    counts["waiting_retry"] += 1
                elif ds.intraday and day.isoformat() not in (days_d.get(sym) or {}):
                    counts["waiting_for_set_d"] += 1
                else:
                    todo.append((ds, sym, day))
        counts["todo"] = len(todo)
        return todo, counts

    def _day_info(self, sym: str, day: date) -> tuple[int, Optional[float]]:
        info = ((self._setd().get("days") or {}).get(sym) or {}).get(day.isoformat()) or {}
        expected = SHORT if info.get("kind") == "short" else FULL
        try:
            bars = sorted(read_day(day_path(self.history, sym, day)), key=lambda b: b["ts"])
            return expected, float(bars[0]["open"]) if bars else None
        except (OSError, ValueError, KeyError):
            return expected, None

    # ---- one dataset-day (worker thread: HTTP and its own file only)
    def fetch(self, ds: Dataset, sym: str, day: date, deadline: float) -> dict[str, Any]:
        expected, open_px = self._day_info(sym, day) if ds.intraday else (FULL, None)
        if ds.intraday and open_px is None:
            raise Failed("no_open")
        stats = DayStats(day, expected, ds.intraday)
        final = file_path(self.root, ds, sym, day)
        final.parent.mkdir(parents=True, exist_ok=True)
        for old in final.parent.glob(final.name + ".*.tmp"):  # left by a run that was killed while writing this day
            old.unlink(missing_ok=True)
        tmp = final.with_name(final.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "wb") as raw:
                with gzip.GzipFile(fileobj=raw, mode="wb") as gz:
                    text = io.TextIOWrapper(gz, encoding="utf-8", newline="")
                    writer: Optional[csv.DictWriter] = None
                    for row in day_rows(self.client, ds, sym, day, deadline):
                        if self._stop is not None:
                            raise Failed("stopped")
                        if ds.intraday and not keep(row, day, open_px, stats):
                            continue
                        if writer is None:
                            writer = csv.DictWriter(text, fieldnames=sorted(row), extrasaction="ignore")
                            writer.writeheader()
                        writer.writerow(row)
                        stats.add(row)
                    text.flush()
                    text.detach()
                raw.flush()
                os.fsync(raw.fileno())
            if stats.rows == 0:
                raise Failed(str(NO_DATA))  # an empty answer on a trading day is a fault, never a holiday
            os.replace(tmp, final)
            _fsync_dir(final.parent)
        finally:
            tmp.unlink(missing_ok=True)
        report = stats.report()
        qpath = final.with_name(final.name.replace(".csv.gz", ".quality.json"))
        qtmp = qpath.with_name(qpath.name + ".tmp")
        qtmp.write_text(json.dumps(report, sort_keys=True))
        os.replace(qtmp, qpath)
        st = final.stat()
        return {"path": str(final), "rows": stats.rows, "minutes": report.get("minutes_present"),
                "sha256": sha256(final), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "quality": report}

    # ---- the batch
    def run(self) -> dict[str, Any]:
        self.base.mkdir(parents=True, exist_ok=True)
        lock = self.base / ".lock"
        try:
            lock.mkdir()
        except FileExistsError:
            try:
                age = _time.time() - lock.stat().st_mtime
            except OSError:
                age = 0
            if age < LOCK_STALE_S:
                return {"state": "locked"}
            lock.rmdir()  # a run that died more than 30 minutes ago
            lock.mkdir()
        try:
            return self._run()
        finally:
            try:
                lock.rmdir()
            except OSError:
                pass

    def _run(self) -> dict[str, Any]:
        out: dict[str, Any] = {"state": "ok", "stored": 0, "failed_now": 0, "busy": 0, "refetch": 0}
        db = self._db()
        try:
            out["refetch"] = self.verify(db)
            todo, counts = self.plan(db)
            deadline = self.monotonic() + self.batch_s
            pending: dict[Future, tuple[Dataset, str, date]] = {}
            with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
                queue = iter(todo)
                while True:
                    while self._stop is None and len(pending) < self.concurrency and self.monotonic() < deadline:
                        if self.free_bytes(self.root) < MIN_FREE_BYTES:
                            self._stop = Stop("disk", "under 50 GB free")
                            break
                        task = next(queue, None)
                        if task is None:
                            break
                        pending[pool.submit(self.fetch, *task, deadline)] = task
                    if not pending:
                        break
                    finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for fut in finished:
                        self._record(db, pending.pop(fut), fut, out)
            todo, counts = self.plan(db)
            out.update(counts)
        finally:
            db.close()
        if self._stop is not None:
            out["state"] = self._stop.reason
            if self._stop.reason in ("permission", "disk"):
                self._alert(self._stop.reason)
        if out.get("todo", 0) > 0 and out["state"] in ("ok", "terminal_down") and sys.platform == "darwin":
            self.spawn(["/usr/bin/caffeinate", "-i", "-s", "-t", str(HOLD_S)])  # ends by itself
        self._status(out)
        return out

    def _record(self, db: sqlite3.Connection, task: tuple[Dataset, str, date], fut: Future,
                out: dict[str, Any]) -> None:
        ds, sym, day = task
        key = (ds.name, sym, day.isoformat())
        now = self.clock().isoformat()
        try:
            res = fut.result()
        except Stop as s:
            with self._lock:
                self._stop = self._stop or s
            return
        except Failed as f:
            if f.code in ("busy", "stopped"):
                out["busy"] += 1
                return
            row = db.execute("SELECT tries FROM attempts WHERE dataset=? AND symbol=? AND day=?", key).fetchone()
            db.execute("INSERT OR REPLACE INTO attempts VALUES (?,?,?,?,?,?)",
                       (*key, (row[0] if row else 0) + 1, now, f.code))
            db.commit()
            out["failed_now"] += 1
            return
        db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (*key, res["path"], res["rows"], res["minutes"], res["sha256"], res["size"], res["mtime_ns"],
                    now, None, json.dumps(res["quality"], sort_keys=True)))
        db.execute("DELETE FROM attempts WHERE dataset=? AND symbol=? AND day=?", key)
        db.commit()
        out["stored"] += 1

    # ---- alerts and status (aggregates only)
    def _alert(self, kind: str) -> None:
        path = self.base / "alerts.json"
        try:
            sent = json.loads(path.read_text())
        except (OSError, ValueError):
            sent = {}
        now = self.clock()
        last = sent.get(kind)
        if last and now - datetime.fromisoformat(last) < ALERT_EVERY:
            return
        msg = {"permission": "NEEDS YOU: ThetaData refused the options download (471, no permission). Check the "
                             "Options Standard subscription is active on thetadata.net.",
               "disk": "NEEDS YOU: the Mac has under 50 GB free, so the options download stopped. Free some disk "
                       "space; it resumes by itself."}[kind]
        self.notify(msg)
        sent[kind] = now.isoformat()
        path.write_text(json.dumps(sent))

    def _status(self, out: dict[str, Any]) -> None:
        path = self.root / "_status.json"
        try:
            status = json.loads(path.read_text())
        except (OSError, ValueError):
            status = {}
        status["thetadata"] = {**out, "at": self.clock().isoformat()}
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(status, sort_keys=True))
        os.replace(tmp, path)


def check_day(client: Client, symbol: str, day: date, deadline: float) -> dict[str, Any]:
    """Setup test: count expirations, then one day of set A (whole 0-14 DTE chain, nothing filtered or written)."""
    exps = sum(1 for _ in client.rows(EXPIRATIONS, {"symbol": symbol, "format": "ndjson"}, deadline))
    stats = DayStats(day, FULL, True)
    for row in day_rows(client, DATASETS[0], symbol, day, deadline):
        stats.add(row)
    rep = stats.report()
    rep["expirations_listed"] = exps
    rep["result"] = "PASS" if exps > 0 and rep["rows"] > 0 and rep["minutes_present"] >= FULL - 10 else "FAIL"
    return rep


def keep_awake_spawn(cmd: list[str]) -> Any:
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
