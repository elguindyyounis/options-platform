"""The platform's own IBKR data connection, against a fake IB session (synthetic fixtures only)."""
import asyncio
import inspect
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from optplat import ibkr_feed
from optplat.ibkr_data import VERIFIED_SOURCE, IBKRDataProvider
from optplat.ibkr_feed import FeedError, OwnIBKRFeed
from optplat.models import OptionContract, Right

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def run_inline(fn, *args, _timeout=None, **kwargs):
    out = fn(*args, **kwargs)
    return asyncio.run(out) if inspect.isawaitable(out) else out


class Api:
    @staticmethod
    def Stock(symbol, exchange, currency):
        return SimpleNamespace(secType="STK", symbol=symbol, conId=1)

    @staticmethod
    def Option(symbol, expiry, strike=0.0, right="", exchange="", multiplier="100", currency="USD", tradingClass=""):
        return SimpleNamespace(secType="OPT", symbol=symbol, lastTradeDateOrContractMonth=expiry, strike=strike,
                               right=right, multiplier=multiplier)


def exp(days):
    return (TODAY + timedelta(days=days)).strftime("%Y%m%d")


EXPIRIES = {exp(d): strikes for d, strikes in [(9, [99, 100, 101, 102]), (37, [95, 100, 105]), (72, [90, 100, 110]),
                                                 (185, [80, 100, 120]), (400, [100])]}


class FakeIB:
    def __init__(self, accounts=("DUH123456",)):
        self.accounts, self.connected, self.calls = list(accounts), False, []
        self.bid, self.ask, self.mdt = 1.00, 1.10, 1
        self.tick = SimpleNamespace(time=NOW - timedelta(seconds=2), priceBid=1.00, priceAsk=1.10)

    def isConnected(self):
        return self.connected

    async def connectAsync(self, host, port, **kw):
        self.calls.append(("connect", kw["clientId"], kw["readonly"]))
        self.connected = True

    def disconnect(self):
        self.connected = False

    def managedAccounts(self):
        return self.accounts

    def reqMarketDataType(self, t):
        self.calls.append(("mdt", t))

    async def qualifyContractsAsync(self, c):
        if c.secType == "OPT" and c.strike not in EXPIRIES.get(c.lastTradeDateOrContractMonth, []):
            return [None]
        return [c]

    async def reqHistoricalDataAsync(self, contract, end, duration, size, what, rth, formatDate=1):
        self.calls.append(("hist", size))
        if size == "5 mins":
            return [SimpleNamespace(date=NOW - timedelta(minutes=5 * i), open=1, high=2, low=0.5, close=1.5, volume=10)
                    for i in range(3, 0, -1)]
        return [SimpleNamespace(date=TODAY - timedelta(days=i), close=100.0 + i % 3, volume=1000) for i in range(30, 0, -1)]

    async def reqTickersAsync(self, *contracts):
        out = []
        for c in contracts:
            if c.secType == "STK":
                out.append(SimpleNamespace(marketPrice=lambda: 100.4, bid=100.3, ask=100.5, marketDataType=1))
            else:
                out.append(SimpleNamespace(bid=self.bid, ask=self.ask, last=1.05, volume=50, marketDataType=self.mdt,
                                           modelGreeks=SimpleNamespace(impliedVol=0.3)))
        return out

    async def reqSecDefOptParamsAsync(self, symbol, fut, sectype, conid):
        return [SimpleNamespace(exchange="SMART", tradingClass=symbol, multiplier="100", expirations=set(EXPIRIES),
                                strikes={float(k) for ks in EXPIRIES.values() for k in ks})]

    async def reqContractDetailsAsync(self, want):
        return [SimpleNamespace(contract=SimpleNamespace(secType="OPT", multiplier="100", right=r, strike=float(k)))
                for k in EXPIRIES.get(want.lastTradeDateOrContractMonth, []) for r in "CP"]

    async def reqHistoricalTicksAsync(self, contract, start, end, n, what, rth):
        self.calls.append(("ticks", what))
        return [self.tick]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for k in ("IBKR_HOST", "IBKR_PAPER_PORT", "IBKR_DATA_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(ibkr_feed, "HIST_MIN_GAP_S", 0.0)


def make(ib=None):
    return OwnIBKRFeed(ib=ib or FakeIB(), api=Api, runner=run_inline, clock=lambda: NOW)


@pytest.mark.parametrize("env_name,value", [("IBKR_DATA_CLIENT_ID", "94"), ("IBKR_DATA_CLIENT_ID", "95"),
                                            ("IBKR_DATA_CLIENT_ID", "71"), ("IBKR_PAPER_PORT", "7496"),
                                            ("IBKR_HOST", "10.0.0.2")])
def test_refuses_alerter_ids_the_order_client_live_ports_and_remote_hosts(monkeypatch, env_name, value):
    monkeypatch.setenv(env_name, value)
    with pytest.raises(ValueError):
        make()


def test_connects_read_only_as_its_own_client_and_asks_for_live_data():
    ib = FakeIB()
    make(ib).history("SPY")
    assert ("connect", 72, True) in ib.calls and ("mdt", 1) in ib.calls


def test_refuses_a_session_with_a_live_account():
    ib = FakeIB(accounts=("DUH123456", "U7654321"))
    feed = make(ib)
    with pytest.raises(FeedError):
        feed("history", {"symbol": "SPY"})
    assert feed.state == "REFUSED" and not ib.connected


def test_health_never_connects():
    ib = FakeIB()
    h = make(ib).health()
    assert h["connected"] is False and h["source"] == "platform-own" and ib.calls == []


def test_daily_and_intraday_history_shapes_and_cache():
    ib = FakeIB()
    feed = make(ib)
    daily = feed("history", {"symbol": "SPY"})
    feed("history", {"symbol": "SPY"})
    assert len(daily["bars"]) == 30 and daily["bars"][-1]["timestamp"] == (TODAY - timedelta(days=1)).isoformat()
    assert sum(1 for c in ib.calls if c == ("hist", "1 day")) == 1
    five = feed("history", {"symbol": "SPY", "interval": "5 mins"})
    assert set(five["bars"][0]) == {"timestamp", "open", "high", "low", "close", "volume"}


def test_historical_pacing_refuses_past_ibkrs_limit(monkeypatch):
    monkeypatch.setattr(ibkr_feed, "HIST_PER_10_MIN", 2)
    feed = make()
    feed.history("AAA")
    feed.history("BBB")
    with pytest.raises(FeedError):
        feed.history("CCC")


def test_snapshot_through_the_unchanged_consumer():
    provider = IBKRDataProvider(transport=make(), clock=lambda: NOW)
    snap = provider.snapshot_window("SPY", 7, 730, 4)
    expiries = sorted({r.contract.expiry for r in snap.rows})
    assert [(e - TODAY).days for e in expiries] == [9, 37, 72, 185]     # nearest to 14, 35, 70, 180 days
    by_exp = {e: sorted({r.contract.strike for r in snap.rows if r.contract.expiry == e}) for e in expiries}
    assert by_exp[expiries[0]] == [99.0, 100.0, 101.0] and by_exp[expiries[1]] == [95.0, 100.0, 105.0]
    assert len(snap.rows) == 24 and snap.underlying == 100.4 and len(snap.closes) == 30


def test_snapshot_respects_the_dte_window():
    snap = IBKRDataProvider(transport=make(), clock=lambda: NOW).snapshot_window("SPY", 30, 120, 4)
    assert sorted({(r.contract.expiry - TODAY).days for r in snap.rows}) == [37, 72]


def test_delayed_quotes_never_count_as_live():
    ib = FakeIB()
    ib.mdt = 3
    snap = IBKRDataProvider(transport=make(ib), clock=lambda: NOW).snapshot_window("SPY", 7, 730, 4)
    assert snap.rows == ()


C = OptionContract("SPY", TODAY + timedelta(days=37), Right.CALL, 100.0)


def test_quotes_skip_unlisted_contracts():
    rows = make()("quotes", {"contracts": '[{"symbol":"SPY","expiry":"%s","right":"C","strike":100.0},'
                                         '{"symbol":"SPY","expiry":"%s","right":"C","strike":101.0}]'
                                         % (C.expiry.isoformat(), C.expiry.isoformat())})["rows"]
    assert [r["strike"] for r in rows] == [100.0] and rows[0]["status"] == "LIVE_UNVERIFIED"


def test_execution_quote_verifies_only_a_matching_fresh_ibkr_tick():
    ib = FakeIB()
    q = IBKRDataProvider(transport=make(ib), clock=lambda: NOW).execution_quote(C)
    assert q is not None and q.timestamp_verified and q.source == VERIFIED_SOURCE and q.as_of == ib.tick.time
    assert ("ticks", "BID_ASK") in ib.calls


@pytest.mark.parametrize("change", [dict(priceBid=0.95), dict(priceAsk=1.20), dict(time=NOW - timedelta(seconds=9))])
def test_execution_quote_refuses_a_mismatch_or_stale_tick(change):
    ib = FakeIB()
    ib.tick = SimpleNamespace(**{**vars(ib.tick), **change})
    assert IBKRDataProvider(transport=make(ib), clock=lambda: NOW).execution_quote(C) is None


def test_execution_quote_refuses_delayed_live_data():
    ib = FakeIB()
    ib.mdt = 3
    assert IBKRDataProvider(transport=make(ib), clock=lambda: NOW).execution_quote(C) is None
    assert ("ticks", "BID_ASK") not in ib.calls


def test_main_uses_the_platforms_own_feed():
    from optplat import __main__ as entry
    src = inspect.getsource(entry)
    assert "IBKRDataProvider(transport=OwnIBKRFeed(cache_dir=cache_dir))" in src and "ibkr-platform-research-only" in src


def test_snapshot_checks_a_few_strikes_near_spot_not_every_contract_of_an_expiry():
    ib = FakeIB()
    asked = []
    real = ib.qualifyContractsAsync

    async def counting(c):
        asked.append(c)
        return await real(c)
    ib.qualifyContractsAsync = counting

    async def no_bulk(_want):
        raise AssertionError("downloading every contract of an expiry is too slow for SPY")
    ib.reqContractDetailsAsync = no_bulk
    feed = make(ib)
    feed.snapshot("SPY", 7, 730, 4)
    first = len(asked)
    feed.snapshot("SPY", 7, 730, 4)
    assert first <= 1 + 4 * 2 * ibkr_feed.STRIKE_CANDIDATES and len(asked) == first   # second time all cached


def test_a_failed_snapshot_names_the_step():
    ib = FakeIB()

    async def slow(*_a):
        raise TimeoutError()
    ib.reqTickersAsync = slow
    feed = make(ib)
    with pytest.raises(FeedError):
        feed("snapshot", {"symbol": "SPY"})
    assert feed.last_error == "snapshot (spot): TimeoutError"



# ---- 2026-12-01: count what IBKR really receives; daily bars once per session, kept on disk ----------------------------

def clocked(ib, now, **kw):
    return OwnIBKRFeed(ib=ib, api=Api, runner=run_inline, clock=lambda: now[0], **kw)


def daily_fetches(ib):
    return sum(1 for c in ib.calls if c == ("hist", "1 day"))


def test_daily_bars_are_kept_through_the_session_and_fetched_again_only_when_a_close_adds_a_bar():
    ib, now = FakeIB(), [NOW]                       # Tuesday 10:00 New York, market open
    feed = clocked(ib, now)
    feed.history("SPY")
    now[0] = NOW + timedelta(minutes=110)
    feed.history("SPY")
    assert daily_fetches(ib) == 1                   # was every 15 minutes
    now[0] = NOW + timedelta(minutes=125)
    feed.history("SPY")
    assert daily_fetches(ib) == 2                   # today's bar is still forming: refreshed every 2 hours in session
    now[0] = datetime(2026, 12, 1, 21, 5, tzinfo=timezone.utc)    # 16:05, the final bar may not be settled yet
    feed.history("SPY")
    assert daily_fetches(ib) == 2
    now[0] = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)   # 16:20: a completed bar exists
    feed.history("SPY")
    assert daily_fetches(ib) == 3
    now[0] = datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)    # next morning, before the open: nothing new
    feed.history("SPY")
    assert daily_fetches(ib) == 3


def test_a_weekend_and_a_holiday_add_no_bar():
    from optplat.ibkr_feed import last_settled_close
    sat = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
    assert last_settled_close(sat) == datetime(2026, 12, 4, 21, 15, tzinfo=timezone.utc)    # Friday 16:15 New York
    christmas = datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc)
    assert last_settled_close(christmas) == datetime(2026, 12, 24, 18, 15, tzinfo=timezone.utc)  # early close 13:00


def test_daily_bars_survive_a_restart_on_disk(tmp_path):
    ib, now = FakeIB(), [NOW]
    clocked(ib, now, cache_dir=str(tmp_path)).history("SPY")
    again = FakeIB()
    fresh = clocked(again, now, cache_dir=str(tmp_path))
    assert fresh.would_spend("history", {"symbol": "SPY"}) is False
    assert len(fresh.history("SPY")["bars"]) == 30 and daily_fetches(again) == 0
    (tmp_path / "QQQ.json").write_text("not json")
    assert fresh.would_spend("history", {"symbol": "QQQ"}) is True          # a broken file is a miss, never an error
    assert fresh._daily_path("../etc") is None                               # odd symbols are never used as file names


def test_would_spend_and_historical_used_report_ibkrs_real_cost():
    ib, now = FakeIB(), [NOW]
    feed = clocked(ib, now)
    assert feed.would_spend("snapshot", {"symbol": "SPY"}) is True
    feed.snapshot("SPY", 7, 730, 4)
    assert feed.historical_used() == 1
    assert feed.would_spend("snapshot", {"symbol": "SPY"}) is False         # bars cached: a chain costs IBKR nothing
    assert feed.would_spend("quotes", {}) is False and feed.would_spend("execution-quote", {}) is True
    feed.history("SPY", "5 mins")
    assert feed.would_spend("history", {"symbol": "SPY", "interval": "5 mins"}) is False and feed.historical_used() == 2


def test_snapshot_uses_the_live_price_for_todays_still_forming_bar():
    class Today(FakeIB):
        async def reqHistoricalDataAsync(self, contract, end, duration, size, what, rth, formatDate=1):
            self.calls.append(("hist", size))
            return [SimpleNamespace(date=TODAY - timedelta(days=i), close=90.0, volume=1000) for i in range(30, -1, -1)]
    snap = make(Today()).snapshot("SPY", 7, 730, 4)
    assert snap["bars"][-1]["close"] == 100.4 and snap["bars"][-2]["close"] == 90.0


def test_cached_chains_are_never_held_or_counted_and_tiers_use_ibkrs_real_count():
    from unittest.mock import patch
    from optplat.ibkr_data import BudgetHeld
    ib, now = FakeIB(), [NOW]
    feed = clocked(ib, now)
    p = IBKRDataProvider(transport=feed, clock=lambda: now[0])
    with patch("optplat.ibkr_data._caller", return_value="scanner"):
        p.snapshot_window("SPY", 7, 730, 4)
        for _ in range(40):                          # far more than research's 24: all answered from the cache
            p.snapshot_window("SPY", 7, 730, 4)
    u = p.usage()
    assert u["counts_real_ibkr_cost"] is True and u["ibkr_historical_used"] == 1 and u["cached"] == 40
    assert u["tiers"]["by_tier"]["research"] == 1
    feed._hist.extend([feed._mono()] * 23)           # IBKR has now received 24 in this window
    with patch("optplat.ibkr_data._caller", return_value="scanner"):
        with pytest.raises(BudgetHeld):
            p.snapshot_window("QQQ", 7, 730, 4)      # a real cost past research's share is held
        p.snapshot_window("SPY", 7, 730, 4)          # a cached one still goes
    with patch("optplat.ibkr_data._caller", return_value="engine"):
        p.snapshot_window("QQQ", 7, 730, 4)          # the main account still has room


def test_daily_bars_budget_counts_only_names_that_reach_ibkr(tmp_path):
    ib, now = FakeIB(), [NOW]
    names = [f"N{i}" for i in range(30)]
    warm = clocked(FakeIB(), now, cache_dir=str(tmp_path))
    for s in names:
        warm.history(s)
    p = IBKRDataProvider(transport=clocked(ib, now, cache_dir=str(tmp_path)), clock=lambda: now[0])
    assert len(p.daily_bars(names + ["NEW1", "NEW2"])) == 32 and daily_fetches(ib) == 2
    assert p.daily_budget == OwnIBKRFeed.daily_budget and p.intraday_share == OwnIBKRFeed.intraday_share


def test_bars_fetched_before_the_open_are_fetched_again_once_it_opens():
    ib, now = FakeIB(), [datetime(2026, 12, 1, 13, 30, tzinfo=timezone.utc)]   # 08:30 New York
    feed = clocked(ib, now)
    feed.history("SPY")
    now[0] = datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)                  # 09:00: still closed
    feed.history("SPY")
    assert daily_fetches(ib) == 1
    now[0] = datetime(2026, 12, 1, 14, 35, tzinfo=timezone.utc)                 # 09:35: today's bar now exists
    feed.history("SPY")
    assert daily_fetches(ib) == 2


# ---- circuit breaker (2026-12-01: a connected session that stopped answering stretched one cycle past 15 minutes) ----

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def hanging_runner(ib, hang):
    """Like run_inline, but every IBKR request (not isConnected/disconnect) times out while hang["on"] is set."""
    import concurrent.futures

    def run(fn, *args, _timeout=None, **kwargs):
        name = getattr(fn, "__name__", "")
        ib.calls.append(("run", name))
        if hang["on"] and name not in ("isConnected", "disconnect", "connectAsync", "managedAccounts",
                                       "reqMarketDataType"):
            raise concurrent.futures.TimeoutError()
        return run_inline(fn, *args, **kwargs)
    return run


def breaker_feed(hang):
    ib, clock = FakeIB(), Clock()
    feed = OwnIBKRFeed(ib=ib, api=Api, runner=hanging_runner(ib, hang), clock=lambda: NOW, monotonic=clock)
    return feed, ib, clock


def test_two_timeouts_in_a_row_drop_the_session_and_later_calls_fail_fast():
    hang = {"on": True}
    feed, ib, clock = breaker_feed(hang)
    for sym in ("AAA", "BBB"):
        with pytest.raises(FeedError):
            feed("history", {"symbol": sym})
    assert feed.state == "DEGRADED" and not ib.connected and feed.breaker_trips == 1
    sent = len(ib.calls)
    with pytest.raises(FeedError):
        feed("history", {"symbol": "CCC"})
    assert len(ib.calls) == sent                       # refused without touching IBKR
    h = feed.health()
    assert h["connected"] is False and h["breaker_trips"] == 1 and h["breaker_open_s"] > 0


def test_after_the_pause_the_next_request_reconnects_and_works():
    hang = {"on": True}
    feed, ib, clock = breaker_feed(hang)
    for sym in ("AAA", "BBB"):
        with pytest.raises(FeedError):
            feed("history", {"symbol": sym})
    hang["on"] = False
    clock.t += ibkr_feed.BREAKER_OPEN_S + 1
    connects = sum(1 for c in ib.calls if c[0] == "connect")
    assert len(feed("history", {"symbol": "SPY"})["bars"]) == 30
    assert sum(1 for c in ib.calls if c[0] == "connect") == connects + 1
    assert feed.state == "CONNECTED" and feed.health()["breaker_open_s"] == 0


def test_a_single_timeout_between_answers_does_not_trip():
    hang = {"on": False}
    feed, ib, clock = breaker_feed(hang)
    feed("history", {"symbol": "SPY"})
    for ok in ("IWM", "DIA", "XLF"):                    # a fresh symbol each time, so the answer really comes from IBKR
        hang["on"] = True
        with pytest.raises(FeedError):
            feed("history", {"symbol": "QQQ"})
        hang["on"] = False
        feed("history", {"symbol": ok})
    assert feed.breaker_trips == 0 and feed.state == "CONNECTED"


def test_a_silent_session_costs_two_timeouts_per_pause_not_one_per_symbol():
    hang = {"on": False}
    feed, ib, clock = breaker_feed(hang)
    names = ["S%02d" % i for i in range(20)]           # a watchlist-sized pass
    for sym in names:
        feed("history", {"symbol": sym})               # daily bars and listings cached, as during a session
    hang["on"] = True
    start = len(ib.calls)
    for sym in names:
        with pytest.raises(FeedError):
            feed("snapshot", {"symbol": sym})
    asked = [c for c in ib.calls[start:] if c[0] == "run" and c[1] not in ("isConnected", "disconnect")]
    assert len(asked) == ibkr_feed.BREAKER_TIMEOUTS     # before: 20 timeouts of up to 40 s each, about 13 minutes
    assert feed.state == "DEGRADED"


def test_completed_only_reads_keep_daily_bars_all_session_and_still_refresh_after_the_close():
    """2026-12-02: the scanner's ~200 names were refetched every 2 hours in session for bars it drops anyway."""
    ib, now = FakeIB(), [NOW]                                   # Tuesday 10:00 New York, open
    feed = clocked(ib, now)
    feed.history("SPY", completed_only=True)
    now[0] = NOW + timedelta(hours=5)                          # 15:00, still open
    assert feed.would_spend("history", {"symbol": "SPY", "completed_only": True}) is False
    feed.history("SPY", completed_only=True)
    assert daily_fetches(ib) == 1
    assert feed.would_spend("history", {"symbol": "SPY"}) is True        # a partial-bar reader still refreshes
    now[0] = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)          # after the close settles
    feed.history("SPY", completed_only=True)
    assert daily_fetches(ib) == 2


def test_names_left_out_by_the_daily_budget_are_labelled_as_such_not_as_missing_bars():
    from optplat.fallback_data import IBKRWithYahooFallback
    ib, now = FakeIB(), [NOW]
    p = IBKRDataProvider(transport=clocked(ib, now), clock=lambda: now[0])
    names = [f"N{i}" for i in range(OwnIBKRFeed.daily_budget + 3)]
    out = p.daily_bars(names, completed_only=True)
    assert len(out) == OwnIBKRFeed.daily_budget and len(p.last_daily_held) == 3

    class Yahoo:
        fictional = False

        def daily_bars(self, symbols, months=2):
            return {s: [1] for s in symbols}
    fb = IBKRWithYahooFallback.__new__(IBKRWithYahooFallback)
    fb.primary, fb._yahoo, fb._notes, fb._records = p, (lambda: Yahoo()), [], []
    fb._note = lambda kind, s, why: fb._notes.append((s, why))
    fb._record = lambda *a: fb._records.append(a)
    fb.daily_bars([f"M{i}" for i in range(OwnIBKRFeed.daily_budget + 1)], completed_only=True)
    assert {why for _, why in fb._notes} == {"IBKR daily-bar budget used this round"}


# ---- 2026-12-02: quotes are streamed briefly instead of waiting ~11 s for IBKR to close a snapshot -----------------------

class Streaming(FakeIB):
    """Bid/ask arrive at once; IBKR's snapshot path is slow (counted here). ``silent`` strikes never quote."""

    def __init__(self, silent=()):
        super().__init__()
        self.silent, self.subs, self.cancelled, self.snapshot_calls = set(silent), [], [], 0

    def reqMktData(self, c, generic="", snapshot=False, regulatory=False):
        self.subs.append(c)
        if c.secType == "STK":
            return SimpleNamespace(marketPrice=lambda: 100.4, bid=100.3, ask=100.5, marketDataType=1)
        if getattr(c, "strike", None) in self.silent:
            return SimpleNamespace(bid=float("nan"), ask=float("nan"), last=None, volume=None, marketDataType=1,
                                   modelGreeks=None)
        return SimpleNamespace(bid=self.bid, ask=self.ask, last=1.05, volume=50, marketDataType=self.mdt,
                               modelGreeks=SimpleNamespace(impliedVol=0.3))

    def cancelMktData(self, c):
        self.cancelled.append(c)

    async def reqTickersAsync(self, *contracts):
        self.snapshot_calls += 1
        return await super().reqTickersAsync(*contracts)


def test_a_chain_is_streamed_briefly_and_every_line_is_released():
    import time as _t
    ib = Streaming()
    start = _t.monotonic()
    snap = make(ib).snapshot("SPY", 7, 730, 4)
    assert _t.monotonic() - start < 1.0                          # no ~11 s snapshot wait
    assert ib.snapshot_calls == 0 and len(ib.cancelled) == len(ib.subs) > 1
    assert snap["rows"] and all(r["status"] == "LIVE_UNVERIFIED" for r in snap["rows"])


def test_a_contract_that_does_not_quote_in_time_falls_back_to_the_snapshot_request():
    from optplat import ibkr_feed
    ib = Streaming(silent={100.0})
    old = ibkr_feed.STREAM_WAIT_S
    ibkr_feed.STREAM_WAIT_S = 0.3
    try:
        snap = make(ib).snapshot("SPY", 7, 730, 4)
    finally:
        ibkr_feed.STREAM_WAIT_S = old
    assert ib.snapshot_calls == 1                                 # only the silent ones were asked again
    assert all(r["bid"] == ib.bid for r in snap["rows"])          # the fallback filled them
    assert len(ib.cancelled) == len(ib.subs)


def test_an_option_without_its_volume_yet_falls_back_to_the_snapshot_so_the_volume_filter_sees_it():
    """Live 2026-12-02 21:49 Bangkok: streamed rows had bid/ask but no volume, so every contract failed as 'volume not
    reported' and the main account could enter nothing."""
    from optplat import ibkr_feed

    class NoVolume(Streaming):
        def reqMktData(self, c, *a):
            t = super().reqMktData(c, *a)
            if c.secType == "OPT":
                t.volume = float("nan")
            return t
    ib = NoVolume()
    old = ibkr_feed.STREAM_WAIT_S
    ibkr_feed.STREAM_WAIT_S = 0.3
    try:
        snap = make(ib).snapshot("SPY", 7, 730, 4)
    finally:
        ibkr_feed.STREAM_WAIT_S = old
    assert ib.snapshot_calls == 1 and all(r["volume"] == 50 for r in snap["rows"])


# ---- futures data probe (owner 2026-12-05: "I have CME don't I?") -------------------------------------------------
class FutApi(Api):
    @staticmethod
    def ContFuture(symbol, exchange, currency="USD"):
        return SimpleNamespace(secType="CONTFUT", symbol=symbol, lastTradeDateOrContractMonth="20261218")

    @staticmethod
    def Future(symbol, month, exchange, currency="USD"):
        return SimpleNamespace(secType="FUT", symbol=symbol, lastTradeDateOrContractMonth=month)


class Event(list):
    def __iadd__(self, fn):
        self.append(fn)
        return self

    def __isub__(self, fn):
        self.remove(fn)
        return self


class FutIB(FakeIB):
    def __init__(self, subscribed):
        super().__init__()
        self.subscribed, self.errorEvent = subscribed, Event()

    async def reqTickersAsync(self, *contracts):
        if self.subscribed:
            return [SimpleNamespace(bid=6850.25, ask=6850.5, marketDataType=1)]
        for fn in list(self.errorEvent):
            fn(7, 354, "Requested market data is not subscribed.")
        return [SimpleNamespace(bid=float("nan"), ask=float("nan"), marketDataType=1)]


def make_fut(ib):
    return OwnIBKRFeed(ib=ib, api=FutApi, runner=run_inline, clock=lambda: NOW)


def test_futures_probe_says_live_when_ibkr_quotes_the_front_month():
    out = make_fut(FutIB(True))("futures-probe", {"symbol": "mes"})
    assert out["result"] == "LIVE" and out["contract_month"] == "20261218" and out["bid"] == 6850.25


def test_futures_probe_says_not_subscribed_on_error_354_and_cleans_up_its_listener():
    ib = FutIB(False)
    out = make_fut(ib)("futures-probe", {"symbol": "MNQ"})
    assert out["result"] == "NOT_SUBSCRIBED" and out["errors"][0][0] == 354
    assert list(ib.errorEvent) == []


def test_futures_probe_only_asks_about_micro_index_futures():
    with pytest.raises(ValueError):
        make_fut(FutIB(True)).futures_probe("ES")
