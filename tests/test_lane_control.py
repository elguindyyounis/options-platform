"""Owner pauses (2026-12-02): paused lanes open nothing; their open trades still exit; kept lanes are untouched."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from optplat import lane_control as lc
from optplat import optionlanes as ol
from test_optionlanes import make, opened, uptrend

pytestmark = pytest.mark.owner_pauses


BEFORE_FREEZE = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)  # the 72-hour test's last session


def test_the_losing_lanes_are_paused_and_the_almost_there_lanes_are_not():
    for lane in ("swing-options-aggr", "swing-options-base", "swing-pullback", "shortterm-ema9-vwap"):
        assert lc.paused(lane, {}, now=BEFORE_FREEZE), lane
    for lane in ("shortterm-options-aggr", "shortterm-options-base", "frozen-baseline-options", "flow-options",
                 "challenge-10x", "small-account-1k"):
        assert lc.paused(lane, {}, now=BEFORE_FREEZE) is None, lane


def test_v2_freezes_every_v1_lane_the_main_account_and_lab_lanes_after_the_72h_verdict():
    after = lc.V1_FREEZE_AT
    assert after == datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)  # Sat 16:00 Bangkok, after the 14:40 verdict
    for lane in ("shortterm-options-aggr", "shortterm-options-base", "frozen-baseline-options", "flow-options",
                 "challenge-10x", "small-account-1k", "swing-pullback", "main", "lab-orb-30-short", "lab-gap-go-short"):
        assert lc.paused(lane, {}, now=after) == lc.V1_FROZEN, lane
        assert lc.paused(lane, {}, now=after - timedelta(seconds=1)) != lc.V1_FROZEN, lane
    assert lc.paused("small-account-1k", {"OPTPLAT_PAUSED_LANES": ""}, now=after)  # config cannot unfreeze


def test_frozen_main_account_opens_nothing_and_says_why(monkeypatch):
    from test_engine import build

    engine, manager, broker, *_ = build(auto_entries=True)
    monkeypatch.setattr(lc, "V1_FREEZE_AT", datetime(2020, 1, 1, tzinfo=timezone.utc))
    report = engine.run_cycle()
    assert lc.V1_FROZEN in report["entries_note"] and broker.get_positions() == []
    monkeypatch.setattr(lc, "V1_FREEZE_AT", None)
    assert engine.run_cycle()["entries"][0]["result"] == "FILLED"  # the same engine, not frozen: it trades


def test_frozen_or_paused_lanes_do_not_raise_the_quiet_day_alarm(monkeypatch):
    from test_quietday import AFTER_TUE_CLOSE, Cfg
    from optplat.quietday import quiet_report
    from optplat.store import Store

    monkeypatch.setattr(lc, "V1_FREEZE_AT", None)
    rows = {r["id"]: r for r in quiet_report(Store(), Cfg(auto_entries=True), False, AFTER_TUE_CLOSE)["traders"]}
    assert rows["swing-options-aggr"]["enabled"] is False  # owner-paused 2026-12-02: not "switched on"
    assert rows["shortterm-options-aggr"]["enabled"] is True
    monkeypatch.setattr(lc, "V1_FREEZE_AT", datetime(2020, 1, 1, tzinfo=timezone.utc))
    rep = quiet_report(Store(), Cfg(auto_entries=True), False, AFTER_TUE_CLOSE)
    assert all(r["enabled"] is False for r in rep["traders"]) and rep["items"] == []


def test_config_can_pause_more_lanes_but_never_unpause_the_owners():
    env = {"OPTPLAT_PAUSED_LANES": "flow-options, shortterm-options-aggr"}
    assert lc.paused("flow-options", env) and lc.paused("shortterm-options-aggr", env)
    assert lc.paused("swing-pullback", {"OPTPLAT_PAUSED_LANES": ""})


def test_a_paused_option_lane_opens_nothing_where_the_same_setup_unpaused_would():
    data, now = uptrend()
    lane, prov, store, _ = make(replace(ol.SWING_AGGR, symbols=("AAPL",), budget_usd=20000.0), daily=data, now=now)
    lane.step(force=True)
    assert opened(lane, prov, store) == []
    data, now = uptrend()
    kept, prov2, store2, _ = make(replace(ol.SWING_AGGR, lane="swing-options-test", symbols=("AAPL",), budget_usd=20000.0),
                                  daily=data, now=now)
    kept.step(force=True)
    assert len(opened(kept, prov2, store2)) == 1  # the same rule and data, not paused: it trades


def test_a_paused_lane_still_closes_what_it_holds():
    """Open a short-lane trade, pause the lane, then hit its premium stop: the stop still closes it."""
    from datetime import timedelta

    from test_optionlanes import open_one

    lane, prov, store, box, t, now = open_one()
    lc.PAUSED_BY_OWNER[lane.p.lane] = "test pause"
    try:
        assert lane._may_open("SPY", [], {}) is False
        prov.override[t["open_payload"]["contract"]] = (t["entry_price"] * 0.5, t["entry_price"] * 0.55)
        box[0] = now + timedelta(minutes=10)
        out = lane.step(force=True)
        assert out["closed"] == [{"symbol": "SPY", "reason": "stop"}] and out["opened"] == []
    finally:
        lc.PAUSED_BY_OWNER.pop(lane.p.lane, None)
