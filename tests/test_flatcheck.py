"""Day-only trades held past their flat time raise an owner alert (board B-20261201-3). Synthetic data only."""
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from optplat import flatcheck as fc
from optplat import optionlanes as ol
from optplat.lab_lanes import REGISTRY_KEY
from optplat.market_clock import NY
from optplat.store import Store
from test_lane_verified_quotes import IBKRLike, verified
from test_optionlanes import opened, short_up


def ny(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=NY).astimezone(timezone.utc)


def put(store, lane, opened_at, fictional=False, contract="SPY   261210C00735000"):
    return store.lane_open(lane, "SPY", opened_at, 1.0, 1, fictional, {"contract": contract, "expiry": "2026-12-10", "right": "C", "strike": 735.0})


def test_a_short_term_trade_is_flagged_five_minutes_after_the_flat_time_and_while_carried():
    store = Store(":memory:")
    lane = ol.SHORT_BASE.lane
    tid = put(store, lane, ny(2026, 12, 1, 11, 0))
    assert fc.not_flat(store, False, ny(2026, 12, 1, 15, 49)) == []         # the lane still has its tries
    rows = fc.not_flat(store, False, ny(2026, 12, 1, 15, 50))
    assert [(r["lane"], r["id"]) for r in rows] == [(lane, tid)]
    assert fc.not_flat(store, False, ny(2026, 12, 2, 9, 31))[0]["id"] == tid  # carried overnight: still flagged
    assert fc.not_flat(store, True, ny(2026, 12, 1, 16, 0)) == []            # demo trades and real-data trades stay apart
    store.lane_close(tid, ny(2026, 12, 2, 9, 35), 0.8, "carried_over", {})
    assert fc.not_flat(store, False, ny(2026, 12, 2, 9, 40)) == []


def test_an_early_close_day_flags_at_the_close_not_at_the_usual_flat_time():
    store = Store(":memory:")
    put(store, ol.SHORT_BASE.lane, ny(2026, 12, 24, 10, 30))                 # NYSE closes at 13:00 on Dec 24 2026
    assert fc.not_flat(store, False, ny(2026, 12, 24, 13, 4)) == []
    assert len(fc.not_flat(store, False, ny(2026, 12, 24, 13, 5))) == 1


def test_lab_lanes_use_their_own_flat_time_and_swing_lanes_are_never_flagged():
    store = Store(":memory:")
    store.set_state(REGISTRY_KEY, json.dumps({"lab-orb5-qqq": {"fictional": False}}))
    put(store, "lab-orb5-qqq", ny(2026, 12, 1, 10, 0))
    put(store, ol.SWING_AGGR.lane, ny(2026, 12, 1, 10, 0))
    assert fc.not_flat(store, False, ny(2026, 12, 1, 15, 54)) == []
    assert [r["lane"] for r in fc.not_flat(store, False, ny(2026, 12, 1, 15, 55))] == ["lab-orb5-qqq"]


def test_error_items_are_p1_owner_alerts_naming_the_contract():
    store = Store(":memory:")
    put(store, ol.SHORT_BASE.lane, ny(2026, 12, 1, 11, 0))
    item = fc.error_items(fc.not_flat(store, False, ny(2026, 12, 1, 16, 10)))[0]
    assert item["kind"] == "NOT_FLAT_AT_CLOSE" and item["priority"] == "P1" and item["alert"] and item["who"] == "you"
    assert "SPY   261210C00735000" in item["error"] and "15:45 New York" in item["error"]


def test_when_ibkr_cannot_verify_a_bid_at_the_flat_time_the_trade_stays_open_and_an_alert_is_raised():
    """The 2026-12-01 failure: short-term SPY stayed open overnight with only an ordinary lane error."""
    bars, now = short_up()
    box = [now]
    clock = lambda: box[0]                                    # noqa: E731
    answers = ["ok"]
    prov = IBKRLike(clock, None, None)
    prov.intraday_bars = lambda s: bars
    prov.verify = lambda c: verified(4.00, 4.20, clock)(c) if (answers.pop(0) if answers else None) else None
    store = Store(":memory:")
    lane = ol.OptionLane(prov, store, replace(ol.SHORT_BASE, symbols=("SPY",), budget_usd=5000.0), ol.Feed(prov, clock), clock=clock)
    lane.step(force=True)
    assert len(opened(lane, prov, store)) == 1                # bought on a verified quote
    day = now.astimezone(NY).date()
    box[0] = datetime(day.year, day.month, day.day, 15, 46, tzinfo=NY).astimezone(timezone.utc)
    out = lane.step(force=True)                               # flat time: IBKR verify fails, nothing closes
    assert any("could not verify a bid" in e for e in out["errors"])
    assert opened(lane, prov, store)[0]["closed_at"] is None
    rows = fc.not_flat(store, True, box[0] + timedelta(minutes=4))
    assert len(rows) == 1 and fc.error_items(rows)[0]["priority"] == "P1"


def test_the_errors_api_raises_it_as_an_alert():
    from fastapi.testclient import TestClient

    from optplat.api import create_app
    from optplat.engine import Runner
    from test_dataquality import build

    engine, manager, broker, provider, clock = build(auto_entries=True)
    put(engine.store, ol.SHORT_BASE.lane, engine.clock() - timedelta(days=2), fictional=provider.fictional)
    token = "t" * 24
    runner = Runner(engine)
    with TestClient(create_app(manager, token, engine, runner)) as c:
        e = c.get("/api/errors", headers={"X-API-Token": token}).json()
    runner.stop()
    item = next(i for i in e["other"] if i["kind"] == "NOT_FLAT_AT_CLOSE")
    assert item["alert"] and item["priority"] == "P1" and e["alerts"] >= 1
