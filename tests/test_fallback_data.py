"""IBKR first, Yahoo only for research data IBKR lacks; never for order quotes (synthetic fixtures only)."""
from dataclasses import replace
from datetime import timedelta

import pytest

from helpers import NOW, make_quote
from optplat import optionlanes as ol
from optplat.fallback_data import FALLBACK_SOURCE, IBKRWithYahooFallback
from optplat.marketdata import ChainRow, MarketDataProvider, MarketSnapshot
from optplat.models import OptionContract, Right


def _row(strike=102.0):
    return ChainRow(OptionContract("AAA", NOW.date() + timedelta(days=40), Right.CALL, strike), 4.9, 5.1, 100, 500, 0.3)


def _snap(source, rows=(None,), verified=False):
    rows = tuple(_row() for _ in rows) if rows else ()
    return MarketSnapshot("AAA", 100.0, (100.0,) * 5, rows, NOW, source, verified)


class FakeIBKR(MarketDataProvider):
    name = "ibkr-shared-research-only"
    execution_veto = True

    def __init__(self, snap=None, fail=False, bars=None):
        self.snap, self.fail, self.bars, self.calls = snap, fail, bars or {}, []

    def snapshot(self, symbol):
        self.calls.append("snapshot")
        if self.fail:
            raise ConnectionError("service down")
        return self.snap

    def snapshot_window(self, symbol, min_dte, max_dte, max_expiries=4):
        return self.snapshot(symbol)

    def quotes_for(self, contracts):
        return []

    def execution_quote(self, contract):
        self.calls.append("execution_quote")
        return None

    def decision_quotes_for(self, contracts):
        self.calls.append("decision_quotes_for")
        return []

    def daily_bars(self, symbols, months=2):
        return {s: self.bars[s] for s in symbols if s in self.bars}

    def intraday_bars(self, symbol):
        if self.fail:
            raise ConnectionError("service down")
        return []

    def health(self):
        return {"state": "OK"}


class FakeYahoo(MarketDataProvider):
    name = "yahoo-unofficial"

    def __init__(self):
        self.calls = []

    def snapshot(self, symbol):
        self.calls.append("snapshot")
        return _snap(self.name)

    def snapshot_window(self, symbol, min_dte, max_dte, max_expiries=4):
        return self.snapshot(symbol)

    def quotes_for(self, contracts):
        self.calls.append("quotes_for")
        return [make_quote(verified=False)]

    def execution_quote(self, contract):
        raise AssertionError("Yahoo must never be asked for an order quote")

    def daily_bars(self, symbols, months=2):
        self.calls.append(("daily_bars", tuple(symbols)))
        return {s: ["yahoo-bar"] for s in symbols}

    def intraday_bars(self, symbol):
        self.calls.append("intraday_bars")
        return ["yahoo-bar"]


def _wrap(ibkr, yahoo=None):
    y = yahoo or FakeYahoo()
    return IBKRWithYahooFallback(ibkr, lambda: y, clock=lambda: NOW), y


def test_ibkr_chain_with_quotes_is_used_and_yahoo_is_not_touched():
    ib_snap = _snap("ibkr-shared-research-only")
    p, y = _wrap(FakeIBKR(ib_snap))
    assert p.snapshot("AAA") is ib_snap and y.calls == []
    assert p.health()["yahoo_fallback"]["counts"]["snapshot"] == 0


@pytest.mark.parametrize("ibkr", [FakeIBKR(fail=True), FakeIBKR(_snap("ibkr-shared-research-only", rows=()))])
def test_yahoo_fills_in_a_chain_only_when_ibkr_fails_or_is_empty_and_is_labelled(ibkr):
    p, y = _wrap(ibkr)
    got = p.snapshot_window("AAA", 7, 60)
    assert got.source == FALLBACK_SOURCE and got.timestamp_verified is False and got.rows
    assert p.fallback_counts["snapshot"] == 1 and p.last_fallback["symbol"] == "AAA"


def test_order_quotes_never_come_from_yahoo():
    ib = FakeIBKR(fail=True)
    p, y = _wrap(ib)
    c = _row().contract
    assert p.quotes_for([c]) == [] and p.execution_quote(c) is None and p.decision_quotes_for([c]) == []
    assert p.execution_veto is True
    assert "quotes_for" not in y.calls and ib.calls == ["execution_quote", "decision_quotes_for"]


def test_daily_bars_fall_back_per_symbol_only_for_names_ibkr_left_out():
    p, y = _wrap(FakeIBKR(bars={"AAA": ["ibkr-bar"]}))
    out = p.daily_bars(["AAA", "^VIX"])
    assert out == {"AAA": ["ibkr-bar"], "^VIX": ["yahoo-bar"]}
    assert y.calls == [("daily_bars", ("^VIX",))] and p.fallback_counts["daily_bars"] == 1


def test_intraday_bars_fall_back_when_ibkr_fails():
    p, _ = _wrap(FakeIBKR(fail=True))
    assert p.intraday_bars("AAA") == ["yahoo-bar"] and p.fallback_counts["intraday_bars"] == 1


def test_no_yahoo_installed_means_no_fallback_not_a_crash():
    def broken():
        raise ImportError("yfinance")
    p = IBKRWithYahooFallback(FakeIBKR(_snap("ibkr-shared-research-only", rows=())), broken)
    assert p.snapshot("AAA").source == "ibkr-shared-research-only"  # IBKR's empty answer, unchanged
    assert p.daily_bars(["^VIX"]) == {} and p.intraday_bars("AAA") == []
    assert p.health()["yahoo_fallback"]["available"] is False
    with pytest.raises(RuntimeError, match="fallback unavailable"):
        IBKRWithYahooFallback(FakeIBKR(fail=True), broken).snapshot("AAA")


def test_option_lanes_never_pick_a_contract_from_a_yahoo_fallback_chain():
    p = replace(ol.SWING_BASE, otm_pct=2.0)
    assert ol.pick_contract(_snap("yahoo-unofficial", verified=True), Right.CALL, NOW, p) is not None
    assert ol.pick_contract(_snap(FALLBACK_SOURCE), Right.CALL, NOW, p) is None


# ---- end to end: a Yahoo fallback chain can suggest a trade, but only a verified IBKR quote can fill it
from test_ibkr_verified_fills import C, UP  # noqa: E402
from optplat.broker import SimBroker  # noqa: E402
from optplat.engine import TradingEngine  # noqa: E402
from optplat.ibkr_data import VERIFIED_SOURCE  # noqa: E402
from optplat.marketdata import StaticDataProvider  # noqa: E402
from optplat.models import Quote  # noqa: E402
from optplat.orders import OrderManager  # noqa: E402
from optplat.store import Store  # noqa: E402
from optplat.strategy import LiquidTrendStrategy  # noqa: E402


class DownIBKR(MarketDataProvider):
    name = "ibkr-shared-research-only"
    execution_veto = True

    def __init__(self, verified):
        self.verified, self.asked = verified, []

    def snapshot(self, symbol):
        raise ConnectionError("service down")

    def quotes_for(self, contracts):
        return []

    def execution_quote(self, contract):
        self.asked.append(contract)
        return self.verified(contract)


def _engine(verified):
    yahoo = StaticDataProvider(lambda: NOW)
    yahoo.set_snapshot(MarketSnapshot("AAA", UP[-1], UP, (ChainRow(C, 4.90, 5.10, 200, 2000, 0.3),), NOW,
                                      "yahoo-unofficial", False))
    ibkr = DownIBKR(verified)
    broker = SimBroker()
    engine = TradingEngine(OrderManager(broker, Store(":memory:"), clock=lambda: NOW),
                           IBKRWithYahooFallback(ibkr, lambda: yahoo, clock=lambda: NOW), LiquidTrendStrategy(),
                           clock=lambda: NOW)
    engine.set_config({"watchlist": ["AAA"], "auto_entries": True})
    return engine, broker, ibkr


def test_ibkr_down_and_no_verified_quote_means_no_fill_on_yahoo_data():
    engine, broker, ibkr = _engine(lambda c: None)
    report = engine.run_cycle()
    assert report["entries"][0]["result"] == "RISK_REJECTED" and broker.get_positions() == []
    assert ibkr.asked == [C]


def test_a_yahoo_suggested_entry_fills_only_on_ibkrs_verified_quote():
    engine, broker, ibkr = _engine(lambda c: Quote(c, 4.90, 5.10, NOW, VERIFIED_SOURCE, timestamp_verified=True))
    report = engine.run_cycle()
    assert report["entries"][0]["result"] == "FILLED" and len(broker.get_positions()) == 1
    assert ibkr.asked == [C]


def test_earnings_dates_come_from_yahoo_on_ibkr_data_unless_the_fallback_is_off():
    from optplat.events import earnings_source_for, yahoo_earnings_dates
    assert earnings_source_for("ibkr") is yahoo_earnings_dates
    assert earnings_source_for("ibkr", "none") is None
    assert earnings_source_for("yahoo") is yahoo_earnings_dates
    assert earnings_source_for("demo") is None


# ---- the data feed record (owner, 2026-11-30)
def test_feed_record_says_ibkr_or_yahoo_per_kind_and_symbol_with_the_reason():
    p, _ = _wrap(FakeIBKR(_snap("ibkr-platform-research-only"), bars={"AAA": ["b1", "b2"]}))
    p.snapshot("AAA")
    p.daily_bars(["AAA", "^VIX"])
    rows = {(r["kind"], r["symbol"]): r for r in p.feed_record()}
    assert rows[("chain", "AAA")]["source"] == "ibkr" and rows[("chain", "AAA")]["why"] is None
    assert rows[("daily_bars", "AAA")] | {"at": None} == {"kind": "daily_bars", "symbol": "AAA", "source": "ibkr",
                                                           "items": 2, "why": None, "at": None}
    assert rows[("daily_bars", "^VIX")]["source"] == "yahoo" and rows[("daily_bars", "^VIX")]["why"]


def test_feed_record_keeps_the_ibkr_failure_reason_for_a_fallback_chain():
    p, _ = _wrap(FakeIBKR(fail=True))
    p.snapshot("AAA")
    p.intraday_bars("AAA")
    rows = {(r["kind"], r["symbol"]): r for r in p.feed_record()}
    assert rows[("chain", "AAA")]["source"] == "yahoo" and "service down" in rows[("chain", "AAA")]["why"]
    assert rows[("intraday_bars", "AAA")]["source"] == "yahoo"


def test_data_feed_endpoint_and_panel():
    from fastapi.testclient import TestClient
    from optplat.api import create_app
    from optplat.broker import SimBroker
    from optplat.engine import EngineConfig, TradingEngine
    from optplat.orders import OrderManager
    from optplat.store import Store
    from optplat.strategy import LiquidTrendStrategy
    p, _ = _wrap(FakeIBKR(fail=True))
    p.snapshot("AAA")
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, p, LiquidTrendStrategy(), default_config=EngineConfig())
    token = "t" * 32
    with TestClient(create_app(manager, token, engine)) as c:
        assert c.get("/api/data-feed").status_code in (401, 403)
        body = c.get("/api/data-feed", headers={"X-API-Token": token}).json()
        assert body["by_source"] == {"yahoo": 1} and body["rows"][0]["symbol"] == "AAA" and body["connection"]
        html, js = c.get("/").text, c.get("/static/app.js").text
    assert 'id="feed-panel"' in html and "/api/data-feed" in js and "renderFeed" in js


# ---- open interest the IBKR feed does not send (2026-11-30) -----------------------------------------------------

class OIYahoo(FakeYahoo):
    def __init__(self, oi=None, fail=False):
        super().__init__()
        self.oi, self.fail = oi or {}, fail

    def open_interest(self, symbol, expiries):
        self.calls.append(("open_interest", symbol, tuple(expiries)))
        if self.fail:
            raise ConnectionError("yahoo down")
        return {k: v for k, v in self.oi.items() if k[0] in expiries}


def _ibkr_rows_without_oi(*strikes):
    rows = tuple(replace(_row(k), open_interest=None) for k in strikes)
    return MarketSnapshot("AAA", 100.0, (100.0,) * 5, rows, NOW, "ibkr-shared-research-only", False)


def test_missing_ibkr_open_interest_is_filled_from_yahoo_for_those_contracts_only():
    exp = _row().contract.expiry
    y = OIYahoo({(exp, "C", 102.0): 750})
    p, _ = _wrap(FakeIBKR(_ibkr_rows_without_oi(102.0, 104.0)), y)
    got = p.snapshot_window("AAA", 7, 60)
    assert [r.open_interest for r in got.rows] == [750, None]       # a contract Yahoo lacks stays unknown
    assert got.source == "ibkr-shared-research-only"                 # prices and label stay IBKR's
    assert [(r.bid, r.ask, r.volume) for r in got.rows] == [(4.9, 5.1, 100)] * 2
    assert p.fallback_counts["snapshot"] == 0 and "snapshot" not in y.calls
    assert p.health()["yahoo_fallback"]["open_interest_filled"]["AAA"]["rows"] == 1


def test_open_interest_is_fetched_once_per_symbol_expiry_and_day():
    exp = _row().contract.expiry
    y = OIYahoo({(exp, "C", 102.0): 750})
    p, _ = _wrap(FakeIBKR(_ibkr_rows_without_oi(102.0)), y)
    p.snapshot("AAA")
    p.snapshot("AAA")
    assert [c for c in y.calls if c[0] == "open_interest"] == [("open_interest", "AAA", (exp,))]


def test_yahoo_open_interest_failure_leaves_rows_unknown_and_never_raises():
    snap = _ibkr_rows_without_oi(102.0)
    p, _ = _wrap(FakeIBKR(snap), OIYahoo(fail=True))
    assert p.snapshot("AAA") is snap


def test_ibkr_rows_that_have_open_interest_never_ask_yahoo():
    y = OIYahoo()
    p, _ = _wrap(FakeIBKR(_snap("ibkr-shared-research-only")), y)
    p.snapshot("AAA")
    assert y.calls == []


def test_filled_open_interest_lets_the_main_strategy_see_a_liquid_contract():
    from optplat.strategy import LiquidTrendStrategy
    closes = tuple(80.0 + i * 0.5 for i in range(60))
    exp = NOW.date() + timedelta(days=30)
    row = ChainRow(OptionContract("AAA", exp, Right.CALL, closes[-1]), 4.9, 5.0, 500, None, 0.3)
    snap = MarketSnapshot("AAA", closes[-1], closes, (row,), NOW, "ibkr-shared-research-only", False)
    s = LiquidTrendStrategy()
    assert s.propose(snap, NOW) == []
    p, _ = _wrap(FakeIBKR(snap), OIYahoo({(exp, "C", float(closes[-1])): 5000}))
    assert len(s.propose(p.snapshot("AAA"), NOW)) == 1


def test_yahoo_open_interest_reads_only_the_listed_expiries_asked_for(monkeypatch):
    import sys
    import types
    from optplat.marketdata import YahooDataProvider

    asked = []

    class Table:
        def __init__(self, recs):
            self.recs = recs

        def to_dict(self, _how):
            return self.recs

    class FakeTicker:
        options = ("2026-12-18", "2027-01-15")

        def __init__(self, symbol):
            pass

        def option_chain(self, e):
            asked.append(e)
            return types.SimpleNamespace(
                calls=Table([{"strike": 100, "bid": 1.0, "ask": 1.1, "openInterest": 900},
                             {"strike": 105, "bid": 0.5, "ask": 0.6, "openInterest": None}]),
                puts=Table([{"strike": 100, "bid": 1.2, "ask": 1.3, "openInterest": 40}]))

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=FakeTicker))
    from datetime import date
    got = YahooDataProvider().open_interest("AAA", [date(2026, 12, 18), date(2026, 12, 24)])
    assert asked == ["2026-12-18"]
    assert got == {(date(2026, 12, 18), "C", 100.0): 900, (date(2026, 12, 18), "P", 100.0): 40}


def test_an_empty_yahoo_open_interest_answer_is_asked_again_after_15_minutes_not_kept_all_day():
    """Live 2026-12-02: AVGO, GOOGL and NVDA got 0 of 6 rows filled and stayed 'not reported' for the day."""
    from datetime import timedelta
    from optplat import fallback_data
    exp = _row().contract.expiry
    y = OIYahoo({})
    now = [NOW]
    p = fallback_data.IBKRWithYahooFallback(FakeIBKR(_ibkr_rows_without_oi(102.0)), lambda: y, clock=lambda: now[0])
    p.snapshot("AAA")
    p.snapshot("AAA")
    assert len([c for c in y.calls if c[0] == "open_interest"]) == 1          # not hammered
    y.oi = {(exp, "C", 102.0): 750}
    now[0] = NOW + timedelta(seconds=fallback_data.OI_EMPTY_RETRY_S + 1)
    assert [r.open_interest for r in p.snapshot("AAA").rows] == [750]


def test_open_interest_survives_a_restart_the_same_day_but_not_the_next(tmp_path):
    from datetime import timedelta
    from optplat import fallback_data
    exp = _row().contract.expiry
    path = str(tmp_path / "oi.json")
    y = OIYahoo({(exp, "C", 102.0): 750})
    fallback_data.IBKRWithYahooFallback(FakeIBKR(_ibkr_rows_without_oi(102.0)), lambda: y, clock=lambda: NOW,
                                        oi_cache_path=path).snapshot("AAA")
    y2 = OIYahoo({})
    again = fallback_data.IBKRWithYahooFallback(FakeIBKR(_ibkr_rows_without_oi(102.0)), lambda: y2, clock=lambda: NOW,
                                                oi_cache_path=path)
    assert [r.open_interest for r in again.snapshot("AAA").rows] == [750] and y2.calls == []
    tomorrow = fallback_data.IBKRWithYahooFallback(FakeIBKR(_ibkr_rows_without_oi(102.0)), lambda: y2,
                                                   clock=lambda: NOW + timedelta(days=1), oi_cache_path=path)
    tomorrow.snapshot("AAA")
    assert any(c[0] == "open_interest" for c in y2.calls)
    (tmp_path / "oi.json").write_text("{broken")
    fallback_data.IBKRWithYahooFallback(FakeIBKR(_ibkr_rows_without_oi(102.0)), lambda: y, clock=lambda: NOW,
                                        oi_cache_path=path)                    # a broken file never raises
