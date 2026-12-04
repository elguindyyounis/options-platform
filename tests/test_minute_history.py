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
    """IBKR stand-in: ``holidays`` have no daily bar; ``empty`` trading days answer with no minute bars (an IBKR error)."""

    def __init__(self, holidays=(), fail_after=None, empty=()):
        self.calls, self.cal_calls, self.holidays, self.fail_after, self.empty = [], [], set(holidays), fail_after, set(empty)

    def session_days(self, symbol, year):
        self.cal_calls.append((symbol, year))
        d, out = date(year, 1, 1), []
        while d.year == year:
            if d.weekday() < 5 and d not in self.holidays:
                out.append(d)
            d += timedelta(days=1)
        return out

    def minute_bars(self, symbol, day):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise RuntimeError("IBKR historical pacing: 10-minute budget used")
        self.calls.append((symbol, day))
        return [] if day in self.empty else session(day)


def job(tmp_path, feed, start=date(2026, 11, 23), clock=SAT):
    return mh.MinuteBackfill(feed, tmp_path, start=start, clock=lambda: clock)


def test_newest_days_first_alternating_symbols_and_stored_on_disk(tmp_path):
    feed = Feed()
    out = job(tmp_path, feed).step(max_requests=6)       # 2 calendar requests + 4 days
    assert out["stored"] == 4 and feed.cal_calls == [("SPY", 2026), ("QQQ", 2026)]
    assert feed.calls == [("SPY", date(2026, 12, 4)), ("QQQ", date(2026, 12, 4)),
                          ("SPY", date(2026, 12, 3)), ("QQQ", date(2026, 12, 3))]
    p = mh.day_path(tmp_path, "SPY", date(2026, 12, 4))
    assert p.exists() and len(mh.read_day(p)) == 390


def test_holidays_come_from_ibkr_daily_bars_and_it_resumes_without_asking_again(tmp_path):
    feed = Feed(holidays={date(2026, 11, 26)})        # Thanksgiving: no daily bar
    j = job(tmp_path, feed)
    while j.step(max_requests=50)["fetched"]:
        pass
    weekdays = len(mh.weekdays_newest_first(date(2026, 11, 23), date(2026, 12, 4)))
    assert len(feed.calls) == 2 * (weekdays - 1) and ("SPY", date(2026, 11, 26)) not in feed.calls
    assert not j.has_work() and j.remaining == 0
    asked, cal = len(feed.calls), len(feed.cal_calls)
    j2 = job(tmp_path, feed)                            # a restart reads quality.json and the files
    assert j2.step(max_requests=50)["fetched"] == 0 and (len(feed.calls), len(feed.cal_calls)) == (asked, cal)
    assert "2026-11-26" in j2.quality["holidays"]["SPY"]


def test_an_empty_answer_on_a_trading_day_is_retried_later_and_never_taken_as_a_holiday(tmp_path):
    bad = date(2026, 12, 3)
    feed = Feed(empty={bad})
    now = [SAT]
    j = mh.MinuteBackfill(feed, tmp_path, symbols=("SPY",), start=date(2026, 12, 1), clock=lambda: now[0])
    j.step(max_requests=10)
    assert "2026-12-03" not in j.quality["holidays"]["SPY"] and j.quality["empty"]["SPY"]["2026-12-03"]["n"] == 1
    j.step(max_requests=10)                             # too soon: not asked again
    assert feed.calls.count(("SPY", bad)) == 1 and j.has_work()
    for k in (1, 2):
        now[0] = SAT + timedelta(hours=7 * k)
        j.step(max_requests=10)
    assert feed.calls.count(("SPY", bad)) == 3 and j.quality["failed"]["SPY"] == ["2026-12-03"]
    assert not j.has_work() and j.report()["symbols"]["SPY"]["failed_days"] == 1
    feed.empty.clear()                                  # a failed day stays listed, not silently retried forever
    now[0] += timedelta(hours=7)
    assert j.step()["fetched"] == 0


def test_old_no_session_entries_are_dropped_so_those_days_are_checked_again(tmp_path):
    (tmp_path / "quality.json").write_text('{"no_session": {"SPY": ["2026-12-03"]}}')
    feed = Feed()
    j = mh.MinuteBackfill(feed, tmp_path, symbols=("SPY",), start=date(2026, 12, 3), clock=lambda: SAT)
    j.step()
    assert ("SPY", date(2026, 12, 3)) in feed.calls and "no_session" not in j.quality


def test_several_empty_answers_in_a_row_pause_the_step(tmp_path):
    feed = Feed(empty={date(2026, 12, d) for d in (1, 2, 3, 4)})
    j = mh.MinuteBackfill(feed, tmp_path, symbols=("SPY",), start=date(2026, 11, 23), clock=lambda: SAT)
    out = j.step(max_requests=25)
    assert out["empty"] == 3 and "empty IBKR answers" in out["error"] and len(feed.calls) == 3


@pytest.mark.parametrize("when,ok", [
    (datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc), False),   # Wed 11:00 NY: open
    (datetime(2026, 12, 2, 14, 15, tzinfo=timezone.utc), False),  # 09:15 NY: within 30 min of the open
    (datetime(2026, 12, 2, 13, 55, tzinfo=timezone.utc), True),   # 08:55 NY
    (datetime(2026, 12, 2, 21, 20, tzinfo=timezone.utc), False),  # 16:20 NY: within 30 min after the close
    (datetime(2026, 12, 2, 21, 35, tzinfo=timezone.utc), True),   # 16:35 NY
    (SAT, True),
])
def test_nothing_is_asked_near_or_in_market_hours(tmp_path, when, ok):
    feed = Feed()
    out = job(tmp_path, feed, clock=when).step()
    assert mh.allowed(when) is ok and (feed.calls != []) is ok
    if not ok:
        assert "market open" in out["skipped"]


def test_a_feed_error_stops_the_step_and_is_reported(tmp_path):
    feed = Feed(fail_after=3)
    j = job(tmp_path, feed)
    out = j.step(max_requests=10)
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
    j.step(max_requests=8)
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


def test_the_feed_takes_trading_days_from_one_daily_bar_request_and_refuses_an_empty_answer():
    sent = {}

    class IB:
        def __init__(self, bars):
            self.bars = bars

        def reqHistoricalDataAsync(self, *a, **kw):
            sent["args"] = a
            return self.bars

    def feed(bars):
        f = OwnIBKRFeed(ib=IB(bars), api=SimpleNamespace(),
                        runner=lambda fn, *a, **kw: fn(*a, **{k: v for k, v in kw.items() if k != "_timeout"}))
        f._session = lambda: f._ib
        f._stock = lambda s: "STK:" + s
        return f

    bars = [SimpleNamespace(date=d) for d in (date(2018, 12, 31), date(2019, 1, 2), date(2019, 1, 3))]
    assert feed(bars).session_days("SPY", 2019) == [date(2019, 1, 2), date(2019, 1, 3)]
    assert sent["args"][1:6] == ("20191231 23:59:59 US/Eastern", "1 Y", "1 day", "TRADES", True)
    with pytest.raises(Exception, match="no daily bars"):
        feed([]).session_days("SPY", 2019)
