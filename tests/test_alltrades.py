from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from optplat import shortterm as st_mod
from optplat import swing as sw_mod
from optplat.alltrades import build_all
from optplat.api import create_app
from optplat.broker import SimBroker
from optplat.contracts import contract_label, parse_occ
from optplat.engine import EngineConfig, TradingEngine
from optplat.marketdata import DemoDataProvider
from optplat.orders import OrderManager
from optplat.store import Store
from optplat.strategy import LiquidTrendStrategy

TOKEN = "t" * 24
H = {"X-API-Token": TOKEN}
T0 = datetime(2026, 11, 12, 15, 0, tzinfo=timezone.utc)
OCC = "SPY   261211P00751000"


@pytest.fixture
def parts():
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, DemoDataProvider(), LiquidTrendStrategy(), default_config=EngineConfig())
    return manager, engine


def opt_payload(**kw):
    return {"contract": OCC, "right": "P", "strike": 751.0, "expiry": "2026-12-11", "multiplier": 100, "fees_open": 0.65, **kw}


def seed(store):
    a = store.lane_open("swing-options-base", "SPY", T0, 2.0, 2, True, opt_payload())
    store.lane_close(a, T0 + timedelta(hours=5), 3.0, "target", {"fees_close": 0.65})
    store.lane_open("flow-options", "NVDA", T0, 1.0, 1, True, opt_payload(contract="NVDA  261218C00200000", right="C", strike=200.0, expiry="2026-12-18"))
    s = store.lane_open(sw_mod.LANE, "AAPL", T0, 100.0, 5, True, {"rsi": 30})
    store.lane_close(s, T0 + timedelta(days=2), 90.0, "stop", {})
    store.lane_open(st_mod.LANE, "QQQ", T0 + timedelta(minutes=1), 400.0, 1, True, {})


def test_the_occ_symbol_is_read_into_name_side_strike_and_expiry():
    p = parse_occ(OCC)
    assert p == {"symbol": "SPY", "expiry": "2026-12-11", "right": "P", "strike": 751.0}
    assert contract_label(p["symbol"], p["right"], p["strike"], p["expiry"]) == "SPY put 751 · Dec 11 2026"
    assert parse_occ("SPY261218C00600500")["strike"] == 600.5
    assert parse_occ("garbage") is None and parse_occ(None) is None and parse_occ("SPY   261399C00100000") is None


def test_every_lane_appears_once_with_instrument_label_and_the_right_profit(parts):
    manager, engine = parts
    seed(engine.store)
    out = build_all(manager, engine.store, True, T0 + timedelta(days=3), engine.option_lanes)
    rows = {r["key"]: r for r in out["trades"]}
    assert len(rows) == len(out["trades"]) == 4
    opt = next(r for r in out["trades"] if r["source"] == "swing-options-base")
    assert opt["instrument"] == "options" and opt["label"] == "SPY put 751 · Dec 11 2026" and opt["right"] == "P"
    assert opt["pnl"] == round((3.0 - 2.0) * 2 * 100 - 0.65 - 0.65, 2) and opt["status"] == "CLOSED" and opt["held_seconds"] == 5 * 3600
    sh = next(r for r in out["trades"] if r["source"] == sw_mod.LANE)
    assert sh["instrument"] == "shares" and sh["label"] == "AAPL" and sh["pnl"] == -50.0 and sh["right"] is None
    o, s = out["summary"]["options"], out["summary"]["shares"]
    assert (o["total"], s["total"], out["summary"]["all"]["total"]) == (2, 2, 4)
    assert o["closed"] == 1 and o["wins"] == 1 and s["closed"] == 1 and s["wins"] == 0
    assert {x["source"] for x in out["sources"]} >= {"swing-options-base", "flow-options", sw_mod.LANE, st_mod.LANE}
    assert [r["opened_at"] for r in out["trades"]] == sorted((r["opened_at"] for r in out["trades"]), reverse=True)


def test_an_open_trade_without_a_mark_has_no_profit_rather_than_a_guess(parts):
    manager, engine = parts
    seed(engine.store)
    out = build_all(manager, engine.store, True, T0, engine.option_lanes)
    flow = next(r for r in out["trades"] if r["source"] == "flow-options")
    assert flow["status"] == "OPEN" and flow["pnl"] is None and flow["mark"] is None
    assert out["summary"]["options"]["open"] == 1


def test_real_and_fictional_ledgers_are_kept_apart(parts):
    manager, engine = parts
    engine.store.lane_open(st_mod.LANE, "SPY", T0, 100.0, 1, False, {})
    out = build_all(manager, engine.store, True, T0, engine.option_lanes)
    assert out["trades"] == []


def test_the_endpoint_needs_the_token_and_returns_the_same_list(parts):
    manager, engine = parts
    seed(engine.store)
    with TestClient(create_app(manager, TOKEN, engine, None)) as c:
        assert c.get("/api/alltrades").status_code == 401
        body = c.get("/api/alltrades", headers=H).json()
    assert body["fictional"] is True and len(body["trades"]) == 4 and body["caveat"]


def test_open_pnl_says_when_an_open_trade_has_no_mark(parts):
    manager, engine = parts
    seed(engine.store)
    out = build_all(manager, engine.store, True, T0 + timedelta(days=3), engine.option_lanes)
    src = {s["source"]: s for s in out["sources"]}
    unmarked = [r for r in out["trades"] if r["status"] != "CLOSED" and r["pnl"] is None]
    assert unmarked, "the seeded open trades have no quotes, so they cannot be marked"
    assert out["summary"]["all"]["open_complete"] is False
    assert out["summary"]["all"]["open_unmarked"] == len(unmarked)
    assert src["flow-options"]["open_complete"] is False and src["flow-options"]["open_unmarked"] == 1
    # a lane with only closed trades has nothing open, so nothing is missing
    assert src["swing-options-base"]["open_complete"] is True and src["swing-options-base"]["open_unmarked"] == 0
    # the number itself is unchanged: unmarked trades still add 0
    assert src["flow-options"]["open_pnl"] == 0.0


def test_each_lane_says_whether_it_has_a_pre_registered_hypothesis(parts):
    # Display only: the Lanes page's decision-readiness check 4 reads this instead of guessing.
    manager, engine = parts
    seed(engine.store)
    out = build_all(manager, engine.store, True, T0 + timedelta(days=3), engine.option_lanes)
    by = {x["source"]: x for x in out["sources"]}
    assert by[sw_mod.LANE]["hypothesis"]["id"] == "SW1" and by[st_mod.LANE]["hypothesis"]["id"] == "ST1"
    assert by[sw_mod.LANE]["hypothesis"]["first_day"] == "2026-11-27"
    assert by["swing-options-base"]["hypothesis"] is None and by["flow-options"]["hypothesis"]["id"] == "FL1"  # FL1 registered 2026-11-30


def test_every_lane_says_what_capital_it_works_with(parts):
    # Owner 2026-11-28: a result means little without the capital behind it. Only the account and the challenge have a
    # balance; the other lanes report the most they can have at risk at once, and say so.
    from optplat import challenge as ch_mod
    from optplat.optionlanes import SWING_BASE as SWING_AGGR

    manager, engine = parts
    seed(engine.store)
    out = build_all(manager, engine.store, True, T0 + timedelta(days=3), engine.option_lanes)
    by = {x["source"]: x for x in out["sources"]}
    assert by[SWING_AGGR.lane]["capital"]["amount"] == SWING_AGGR.budget_usd * SWING_AGGR.max_open
    assert by[SWING_AGGR.lane]["capital"]["basis"] == "most at risk"
    assert by[sw_mod.LANE]["capital"]["amount"] == sw_mod.NOTIONAL_USD * sw_mod.MAX_OPEN
    for x in by.values():
        cap = x["capital"]
        assert cap and cap["amount"] > 0 and cap["text"]
        assert x["return_pct"] == round(x["realized_pnl"] / cap["amount"] * 100, 2)
    if "challenge-10x" in by:
        assert by["challenge-10x"]["capital"]["amount"] == ch_mod.START_EQUITY and by["challenge-10x"]["capital"]["basis"] == "balance"


def test_promoted_lab_lane_trades_are_listed(parts):
    """Board 72h watchdog 2026-12-04: lab-lane trades were missing from /api/alltrades and its window P&L."""
    from optplat import lab_lanes as ll
    manager, engine = parts
    ll._save(engine.store, {"lab-orb-30-short": {"fictional": True, "setup": "orb-30", "direction": "short (puts)", "status": "active"},
                            "lab-real-only": {"fictional": False, "setup": "gap-go", "direction": "short (puts)", "status": "active"}})
    a = engine.store.lane_open("lab-orb-30-short", "SPY", T0, 2.0, 1, True, opt_payload())
    engine.store.lane_close(a, T0 + timedelta(hours=1), 2.5, "setup_target", {"fees_close": 0.65})
    engine.store.lane_open("lab-orb-30-short", "QQQ", T0 + timedelta(minutes=5), 1.0, 1, True,
                           opt_payload(contract="QQQ   261211P00600000", strike=600.0))
    engine.store.lane_open("lab-real-only", "SPY", T0, 1.0, 1, False, opt_payload())
    out = build_all(manager, engine.store, True, T0 + timedelta(hours=2), engine.option_lanes)
    lab = [r for r in out["trades"] if r["source"] == "lab-orb-30-short"]
    assert len(lab) == 2 and all(r["instrument"] == "options" and r["horizon"] == "Intraday lab" for r in lab)
    done = next(r for r in lab if r["status"] == "CLOSED")
    assert done["pnl"] == round((2.5 - 2.0) * 100 - 0.65 - 0.65, 2) and "target" in done["exit_text"]
    assert not any(r["source"] == "lab-real-only" for r in out["trades"])   # real and fictional ledgers stay apart
    src = next(s for s in out["sources"] if s["source"] == "lab-orb-30-short")
    assert (src["total"], src["open"], src["closed"]) == (2, 1, 1) and src["label"] == "Lab: orb-30 short (puts)"
    assert out["summary"]["options"]["closed"] == 1 and out["summary"]["options"]["realized_pnl"] == done["pnl"]

