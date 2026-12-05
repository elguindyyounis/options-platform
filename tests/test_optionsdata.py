"""ThetaData sets A-C downloader (DATA-PLAN-2026-12-05 build spec item 6), against a fake Terminal on localhost."""
import gzip
import json
import os
import subprocess
import threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from optplat.minute_history import day_path, write_day
from optplat.optionsdata import job as J
from optplat.optionsdata.__main__ import main as cli

NOW = datetime(2024, 12, 2, 23, 30, tzinfo=timezone.utc)  # Monday 18:30 New York: Monday counts as finished
DAY = date(2024, 11, 27)
OPEN = 600.0


class Fake:
    """A fake ThetaData Terminal. ``handler(path, params)`` returns (status, rows, headers)."""

    def __init__(self, handler):
        self.handler, self.calls = handler, []
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                params = {k: v[0] for k, v in parse_qs(u.query).items()}
                fake.calls.append((u.path, params))
                status, rows, headers = fake.handler(u.path, params)
                body = rows if isinstance(rows, bytes) else "".join(json.dumps(r) + "\n" for r in rows).encode()
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v3"

    def close(self):
        self.server.shutdown()


def minute_rows(day, exp, strike, right="call", minutes=390, bid=1.0, ask=1.1, start="09:30"):
    t0 = datetime.combine(day, datetime.strptime(start, "%H:%M").time())
    return [{"symbol": "SPY", "expiration": exp.isoformat(), "strike": strike, "right": right,
             "timestamp": (t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S.000"), "bid": bid, "ask": ask,
             "bid_size": 5, "ask_size": 5} for i in range(minutes)]


def chain(day, path):
    """A small, realistic day: rows out of order, one strike outside 5%, one expiry past 14 days."""
    if path.endswith("/option/history/eod") or path.endswith("/open_interest"):
        return [{"expiration": (day + timedelta(days=d)).isoformat(), "strike": s, "right": "put", "open_interest": 10}
                for d in (0, 30) for s in (590.0, 600.0)]
    rows = (minute_rows(day, day, 600.0) + minute_rows(day, day + timedelta(days=2), 610.0, "put")
            + minute_rows(day, day, 700.0) + minute_rows(day, day + timedelta(days=40), 600.0))
    return list(reversed(rows))


def setd(history, days, short=()):
    """Set D files: the calendar, per-day kind and each day's bars (first bar's open = OPEN)."""
    q = {"calendar": {}, "days": {}}
    for sym in ("SPY", "QQQ"):
        q["calendar"][sym] = {"2024": {"fetched": "2024-12-02", "days": [d.isoformat() for d in days]}}
        q["days"][sym] = {d.isoformat(): {"kind": "short" if d in short else "full"} for d in days}
        for d in days:
            write_day(day_path(history, sym, d), [{"ts": f"{d}T14:30:00+00:00", "open": OPEN, "high": OPEN,
                                                    "low": OPEN, "close": OPEN, "volume": 1}])
    history.mkdir(parents=True, exist_ok=True)
    (history / "quality.json").write_text(json.dumps(q))


@pytest.fixture
def env(tmp_path):
    made = []

    def make(handler, days=(DAY,), short=(), free=10 ** 12, symbols=("SPY",), datasets=J.DATASETS, **kw):
        fake = Fake(handler)
        made.append(fake)
        history = tmp_path / "OptionsData" / "ibkr" / "underlying_1min"
        setd(history, list(days), short)
        alerts, spawned = [], []
        client = J.Client(fake.url, timeout=5, sleep=lambda s: None)
        job = J.Job(tmp_path / "OptionsData", history, client, clock=lambda: NOW, free_bytes=lambda p: free,
                    notify=alerts.append, spawn=spawned.append, symbols=symbols, datasets=datasets, **kw)
        return job, fake, alerts, spawned

    yield make
    for f in made:
        f.close()


def ok(path, params):
    day = datetime.strptime(params.get("date") or params["start_date"], "%Y%m%d").date()
    return 200, chain(day, path), {}


def read_csv_rows(path):
    with gzip.open(path, "rt") as fh:
        return fh.read().splitlines()[1:]


def test_a_day_is_stored_filtered_and_checked_with_a_manifest_row(env):
    job, fake, alerts, spawned = env(ok)
    out = job.run()
    assert out["state"] == "ok" and out["stored"] == 4 and out["todo"] == 0 and alerts == []
    quote = J.file_path(job.root, J.DATASETS[0], "SPY", DAY)
    assert len(read_csv_rows(quote)) == 2 * 390  # 700 strike (>5% from 600) and the 40-day expiry are left out
    q = json.loads(quote.with_name("27.quality.json").read_text())
    assert q["minutes_expected"] == 390 and q["minutes_present"] == 390 and q["missing_minutes"] == 0
    assert q["contracts"] == 2 and q["spread_pct_p50"] == pytest.approx(9.524, abs=0.01)
    assert len(read_csv_rows(J.file_path(job.root, J.DATASETS[2], "SPY", DAY))) == 4  # set C keeps the whole chain
    params = [p for path, p in fake.calls if path.endswith("/quote")][0]
    assert params["max_dte"] == "14" and params["interval"] == "1m" and params["date"] == "20241127"
    status = json.loads((job.root / "_status.json").read_text())["thetadata"]
    assert status["stored"] == 4 and "bid" not in json.dumps(status)  # aggregates only
    assert job.run()["stored"] == 0 and len(fake.calls) == 4  # nothing is asked twice


def test_quality_counts_missing_minutes_crossed_locked_and_zero_quotes(env):
    def h(path, params):
        rows = minute_rows(DAY, DAY, 600.0, minutes=380)
        rows[0]["bid"], rows[1]["bid"], rows[2]["bid"] = 1.2, 1.1, 0.0
        return 200, rows, {}

    job, *_ = env(h, datasets=(J.DATASETS[0],))
    job.run()
    q = json.loads(J.file_path(job.root, J.DATASETS[0], "SPY", DAY).with_name("27.quality.json").read_text())
    assert (q["missing_minutes"], q["crossed"], q["locked"], q["zero"]) == (10, 1, 1, 1)


@pytest.mark.parametrize("day, short, expected", [(date(2024, 3, 11), False, 390), (date(2024, 11, 4), False, 390),
                                                  (date(2024, 11, 29), True, 210)])
def test_dst_days_count_a_full_session_and_an_early_close_expects_210_minutes(env, day, short, expected):
    def h(path, params):
        return 200, minute_rows(day, day, 600.0, minutes=expected), {}

    job, *_ = env(h, days=(day,), short=(day,) if short else (), datasets=(J.DATASETS[0],))
    job.run()
    q = json.loads(J.file_path(job.root, J.DATASETS[0], "SPY", day).with_name(f"{day:%d}.quality.json").read_text())
    assert q["minutes_expected"] == expected and q["missing_minutes"] == 0


def test_newest_day_first_and_today_waits_until_18_new_york(env):
    days = (date(2024, 11, 26), DAY, date(2024, 12, 3))  # Dec 3 is after NOW's finished session
    job, fake, *_ = env(ok, days=days, datasets=(J.DATASETS[0],), concurrency=1)
    job.run()
    assert [p["date"] for _, p in fake.calls] == ["20241127", "20241126"]


def test_570_splits_the_day_by_expiration(env):
    def h(path, params):
        if path.endswith("/option/list/expirations"):
            return 200, [{"expiration": e} for e in ("20241127", "20241129", "20250117", "20241101")], {}
        if params["expiration"] == "*":
            return 570, [], {}
        exp = datetime.strptime(params["expiration"], "%Y%m%d").date()
        if exp == date(2024, 11, 29):
            return 472, [], {}  # no quotes for one expiry that day is fine
        return 200, minute_rows(DAY, exp, 600.0), {}

    job, fake, *_ = env(h, datasets=(J.DATASETS[0],))
    assert job.run()["stored"] == 1
    asked = [p["expiration"] for path, p in fake.calls if path.endswith("/quote")]
    assert asked == ["*", "20241127", "20241129"]  # past and >14-day expiries never asked


def test_471_stops_the_run_and_alerts_once(env):
    job, fake, alerts, spawned = env(lambda p, q: (471, [], {}))
    assert job.run()["state"] == "permission"
    assert job.run()["state"] == "permission"
    assert len(alerts) == 1 and alerts[0].startswith("NEEDS YOU") and "471" in alerts[0]
    assert spawned == []  # no keep-awake while stopped for the owner


def test_472_on_a_trading_day_is_retried_after_6_hours_and_failed_after_3(env):
    clock = {"now": NOW}
    job, fake, alerts, _ = env(lambda p, q: (472, [], {}), datasets=(J.DATASETS[0],))
    job.clock = lambda: clock["now"]
    job.run()
    assert job.run()["waiting_retry"] == 1 and len(fake.calls) == 1  # not asked again within 6 hours
    for _ in range(2):
        clock["now"] += timedelta(hours=7)
        job.run()
    clock["now"] += timedelta(hours=7)
    out = job.run()
    assert len(fake.calls) == 3 and out["failed"] == 1 and out["todo"] == 0 and alerts == []


def test_a_holiday_is_never_asked_for(env):
    job, fake, *_ = env(ok, days=(DAY,), datasets=(J.DATASETS[0],))  # Nov 28 (Thanksgiving) is not in the calendar
    job.run()
    assert {p["date"] for _, p in fake.calls} == {"20241127"}


def test_transient_codes_wait_and_retry(env):
    seen = []

    def h(path, params):
        seen.append(1)
        return (474, [], {}) if len(seen) < 3 else ok(path, params)

    job, *_ = env(h, datasets=(J.DATASETS[0],))
    assert job.run()["stored"] == 1 and len(seen) == 3


def test_a_cut_off_answer_leaves_no_file_and_is_retried_later(env):
    def h(path, params):
        good = "".join(json.dumps(r) + "\n" for r in minute_rows(DAY, DAY, 600.0, minutes=5))
        return 200, (good + '{"symbol": "SPY", "stri').encode(), {}

    job, *_ = env(h, datasets=(J.DATASETS[0],))
    out = job.run()
    final = J.file_path(job.root, J.DATASETS[0], "SPY", DAY)
    assert out["failed_now"] == 1 and not final.exists() and list(final.parent.glob("*.tmp")) == []


def test_resume_after_a_kill_mid_day(env):
    job, fake, *_ = env(ok, datasets=(J.DATASETS[0],))
    final = J.file_path(job.root, J.DATASETS[0], "SPY", DAY)
    final.parent.mkdir(parents=True)
    (final.parent / (final.name + ".999.1.tmp")).write_bytes(b"half a file")  # a run killed while writing
    assert job.run()["stored"] == 1 and len(read_csv_rows(final)) == 780
    assert list(final.parent.glob("*.tmp")) == []


def test_a_changed_file_fails_its_checksum_and_is_fetched_again(env):
    job, fake, *_ = env(ok, datasets=(J.DATASETS[0],))
    job.run()
    final = J.file_path(job.root, J.DATASETS[0], "SPY", DAY)
    final.write_bytes(gzip.compress(b"tampered\n"))
    out = job.run()
    assert out["refetch"] == 1 and out["stored"] == 1 and len(fake.calls) == 2 and len(read_csv_rows(final)) == 780


def test_a_held_lock_skips_the_run_and_a_stale_lock_is_taken(env):
    job, fake, *_ = env(ok, datasets=(J.DATASETS[0],))
    lock = job.base / ".lock"
    lock.mkdir(parents=True)
    assert job.run() == {"state": "locked"} and fake.calls == []
    old = datetime.now().timestamp() - J.LOCK_STALE_S - 60
    os.utime(lock, (old, old))
    assert job.run()["stored"] == 1 and not lock.exists()


def test_the_disk_guard_stops_and_alerts(env):
    job, fake, alerts, _ = env(ok, free=J.MIN_FREE_BYTES - 1)
    assert job.run()["state"] == "disk" and fake.calls == [] and "50 GB" in alerts[0]


def test_a_terminal_that_is_not_running_stops_quietly(env):
    job, fake, alerts, _ = env(ok)
    fake.close()
    job.client.base = "http://127.0.0.1:9/v3"
    assert job.run()["state"] == "terminal_down" and alerts == []


def test_a_day_waits_for_set_d_before_its_strikes_can_be_chosen(env, tmp_path):
    job, fake, *_ = env(ok)
    q = json.loads((job.history / "quality.json").read_text())
    q["days"]["SPY"] = {}
    (job.history / "quality.json").write_text(json.dumps(q))
    out = job.run()
    assert out["waiting_for_set_d"] == 2 and out["stored"] == 2  # set C (whole chain) does not need the open


def test_check_day_counts_and_writes_nothing(env, tmp_path, monkeypatch, capsys):
    def h(path, params):
        if path.endswith("/option/list/expirations"):
            return 200, [{"expiration": "20240315"}], {}
        return 200, minute_rows(date(2024, 3, 15), date(2024, 3, 15), 510.0), {}

    _, fake, *_ = env(h)
    monkeypatch.setenv("OPTPLAT_THETA_URL", fake.url)
    monkeypatch.setenv("OPTPLAT_OPTIONSDATA_DIR", str(tmp_path / "empty"))
    assert cli(["check-day", "SPY", "2024-03-15"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["result"] == "PASS" and rep["rows"] == 390 and not (tmp_path / "empty").exists()


def test_the_trading_path_never_imports_the_options_download():
    root = Path(__file__).resolve().parents[1] / "src" / "optplat"
    users = [p.name for p in root.glob("*.py") if "optionsdata" in p.read_text()]
    assert users == []


def test_no_market_data_or_database_file_is_tracked_in_git():
    repo = Path(__file__).resolve().parents[1]
    try:
        files = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    bad = [f for f in files if f.endswith((".parquet", ".csv.gz", ".db", ".db-wal", ".ndjson"))
           or f.startswith(("OptionsData/", "thetadata/"))]
    assert bad == []


def test_the_watchdog_reloads_an_installed_but_unloaded_terminal_and_never_installs(tmp_path):
    agents, data, bin_ = tmp_path / "agents", tmp_path / "data", tmp_path / "bin"
    for d in (agents, data, bin_):
        d.mkdir()
    (agents / "com.optionsplatform.thetaterminal.plist").write_text("<plist/>")  # installed by setup, not loaded
    calls = tmp_path / "calls"
    fake = bin_ / "launchctl"
    fake.write_text(f'#!/bin/bash\necho "$@" >> "{calls}"\n'
                    'if [ "$1" = print ]; then case "$2" in *server) exit 0;; *) exit 1;; esac; fi\nexit 0\n')
    fake.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / "deploy" / "watchdog.sh"
    env = {**os.environ, "OPTPLAT_DATA_DIR": str(data), "OPTPLAT_AGENTS_DIR": str(agents),
           "OPTPLAT_LAUNCHCTL": str(fake), "OPTPLAT_CURL": "true", "OPTPLAT_PYTHON": str(tmp_path / "none")}
    subprocess.run(["bash", str(script)], env=env, check=True, timeout=30)
    lines = calls.read_text().splitlines()
    assert any(l.startswith("bootstrap") and l.endswith("com.optionsplatform.thetaterminal.plist") for l in lines)
    assert not any("optionsdata.plist" in l for l in lines)  # not installed: left alone
    assert "thetaterminal was not loaded; loaded it again" in (data / "watchdog.log").read_text()
