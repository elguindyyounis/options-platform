"""SPY/QQQ 1-minute history backfill (v2 phase 2a). The feed here is a test fixture; no real data."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from optplat import minute_history as mh
from optplat.ibkr_feed import OwnIBKRFeed
from optplat.market_clock import NY

SAT = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)          # Saturday: market closed
WED_OPEN = datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc)     # Wednesday 11:00 New York: open


def session(day, n=390, skip=()):
    start = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY)
    return [{"ts": (start + timedelta(minutes=k)).astimezone(timezone.utc).isoformat(), "open": 1.0, "high": 1.1,
             "low": 0.9, "close": 1.0, "volume": 100.0} for k in range(n) if k not in skip]


class Feed:
    def __init__(self, holidays=(), fail_after=None):
        self.calls, self.holidays, self.fail_after = [], set(holidays), fail_after

    def minute_bars(self, symbol, day):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise RuntimeError("IBKR historical pacing: 10-minute budget used")
        self.calls.append((symbol, day))
        return [] if day in self.holidays else session(day)


def job(tmp_path, feed, start=date(2026, 11, 23), clock=SAT):
    return mh.MinuteBackfill(feed, tmp_path, start=start, clock=lambda: clock)


def test_newest_days_first_alternating_symbols_and_stored_on_disk(tmp_path):
    feed = Feed()
    out = job(tmp_path, feed).step(max_requests=4)
    assert out["stored"] == 4 and feed.calls == [("SPY", date(2026, 12, 4)), ("QQQ", date(2026, 12, 4)),
                                                 ("SPY", date(2026, 12, 3)), ("QQQ", date(2026, 12, 3))]
    p = mh.day_path(tmp_path, "SPY", date(2026, 12, 4))
    assert p.exists() and len(mh.read_day(p)) == 390


def test_it_resumes_and_never_asks_for_a_stored_day_or_a_holiday_again(tmp_path):
    feed = Feed(holidays={date(2026, 11, 26)})        # Thanksgiving: IBKR returns no bars
    j = job(tmp_path, feed)
    while j.step(max_requests=50)["fetched"]:
        pass
    asked = len(feed.calls)
    assert asked == 2 * len(mh.weekdays_newest_first(date(2026, 11, 23), date(2026, 12, 4)))
    j2 = job(tmp_path, feed)                            # a restart reads quality.json and the files
    assert j2.step(max_requests=50)["fetched"] == 0 and len(feed.calls) == asked
    assert "2026-11-26" in j2.quality["no_session"]["SPY"]


def test_nothing_is_asked_while_the_market_is_open(tmp_path):
    feed = Feed()
    out = job(tmp_path, feed, clock=WED_OPEN).step()
    assert feed.calls == [] and "market open" in out["skipped"]


def test_a_feed_error_stops_the_step_and_is_reported(tmp_path):
    feed = Feed(fail_after=3)
    j = job(tmp_path, feed)
    out = j.step(max_requests=8)
    assert out["stored"] == 3 and "pacing" in out["error"] and "pacing" in j.report()["last_error"]


def test_quality_counts_missing_minutes_and_short_days():
    d = date(2026, 11, 20)
    full = mh.check_day(d, session(d))
    gappy = mh.check_day(d, session(d, skip={100, 101, 102}))
    late = mh.check_day(d, session(d, skip={0, 1}))
    short = mh.check_day(date(2026, 11, 27), session(date(2026, 11, 27), n=210))
    assert full == {"bars": 390, "missing_minutes": 0, "kind": "full", "first": "09:30:00", "last": "15:59:00"}
    assert gappy["missing_minutes"] == 3 and late["missing_minutes"] == 2 and short["kind"] == "short"


def test_report_shows_progress_and_gap_days(tmp_path):
    feed = Feed()
    j = job(tmp_path, feed)
    j.step(max_requests=6)
    r = j.report()["symbols"]["SPY"]
    assert r["days_stored"] == 3 and r["newest"] == "2026-12-04" and r["days_with_missing_minutes"] == 0


def test_find_feed_reaches_the_own_ibkr_feed_behind_the_wrappers():
    feed = SimpleNamespace(minute_bars=lambda s, d: [])
    wrapped = SimpleNamespace(primary=SimpleNamespace(_request=feed))
    assert mh.find_feed(wrapped) is feed and mh.find_feed(SimpleNamespace()) is None


def test_the_feed_asks_ibkr_for_one_regular_session_of_1_minute_bars():
    day = date(2026, 12, 4)
    start = datetime(2026, 12, 4, 9, 30, tzinfo=NY)
    sent = {}

    class IB:
        def reqHistoricalDataAsync(self, *a, **kw):
            sent["args"] = a
            # IBKR may include the previous session's last bar; it must be dropped
            prev = SimpleNamespace(date=start - timedelta(hours=18), open=1, high=1, low=1, close=1, volume=1)
            return [prev] + [SimpleNamespace(date=start + timedelta(minutes=k), open=1, high=2, low=0.5, close=1.5,
                                             volume=10) for k in range(390)]

    f = OwnIBKRFeed(ib=IB(), api=SimpleNamespace(), runner=lambda fn, *a, **kw: fn(*a, **{k: v for k, v in kw.items() if k != "_timeout"}))
    f._session = lambda: f._ib
    f._stock = lambda s: "STK:" + s
    rows = f.minute_bars("SPY", day)
    assert len(rows) == 390 and sent["args"][1:6] == ("20261204 16:00:00 US/Eastern", "1 D", "1 min", "TRADES", True)


def test_set_d_starts_in_2016_and_is_stored_outside_the_repo(tmp_path):
    assert mh.START == date(2016, 1, 4)
    assert mh.default_root({"HOME": str(tmp_path)}) == tmp_path / "OptionsData" / "ibkr" / "underlying_1min"
    assert mh.default_root({"HOME": "/x", "OPTPLAT_HISTORY_DIR": "/data/h"}) == mh.Path("/data/h")
