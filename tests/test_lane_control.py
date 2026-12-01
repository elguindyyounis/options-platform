"""Owner pauses (2026-12-02): paused lanes open nothing; their open trades still exit; kept lanes are untouched."""
from dataclasses import replace

import pytest

from optplat import lane_control as lc
from optplat import optionlanes as ol
from test_optionlanes import make, opened, uptrend

pytestmark = pytest.mark.owner_pauses


def test_the_losing_lanes_are_paused_and_the_almost_there_lanes_are_not():
    for lane in ("swing-options-aggr", "swing-options-base", "swing-pullback", "shortterm-ema9-vwap"):
        assert lc.paused(lane, {}), lane
    for lane in ("shortterm-options-aggr", "shortterm-options-base", "frozen-baseline-options", "flow-options",
                 "challenge-10x", "small-account-1k"):
        assert lc.paused(lane, {}) is None, lane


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
