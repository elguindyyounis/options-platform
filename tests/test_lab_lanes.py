"""Lab lanes (owner 2026-12-02): the platform promotes and pauses its own paper lanes. Synthetic fixtures only."""
from datetime import date, datetime, timedelta, timezone

from optplat import lab_lanes as ll
from optplat import optionlanes as ol
from optplat.market_clock import NY
from optplat.marketdata import IntradayBar
from optplat.store import Store
from test_optionlanes import OptFeed

T0 = datetime(2026, 12, 3, 9, 30, tzinfo=NY).astimezone(timezone.utc)  # a Thursday open


def result(setup="orb5-qqq", direction="long and short (as published)", verdict="CANDIDATE", option="7-14 DTE"):
    return {"setup": setup, "direction": direction, "verdict": verdict, "symbols": ["SPY"], "option": option,
            "holdout": {"trades": 30, "mean_pct": 0.2}, "reasons": [] if verdict == "CANDIDATE" else ["holdout mean too low"]}


def run(store, *results, fictional=True):
    return ll.update(store, {"fictional": fictional, "generated_at": "t", "results": list(results)}, T0)


def test_a_candidate_is_promoted_by_itself_and_a_rejected_setup_is_not():
    store = Store(":memory:")
    reg = run(store, result(), result(setup="gap-go", direction="long (calls)", verdict="REJECTED"))
    assert list(reg) == ["lab-orb5-qqq"] and reg["lab-orb5-qqq"]["status"] == "active"


def test_two_rejections_in_a_row_pause_it_and_a_later_pass_does_not_bring_it_back():
    store = Store(":memory:")
    run(store, result())
    assert run(store, result(verdict="REJECTED"))["lab-orb5-qqq"]["status"] == "active"   # one bad run: kept
    run(store, result())                                                                   # passes again: count resets
    run(store, result(verdict="REJECTED"))
    reg = run(store, result(verdict="REJECTED"))
    assert reg["lab-orb5-qqq"]["status"] == "paused" and "lab runs in a row" in reg["lab-orb5-qqq"]["paused_reason"]
    assert run(store, result())["lab-orb5-qqq"]["status"] == "paused"                      # never re-promoted


def test_twenty_losing_paper_trades_pause_it():
    store = Store(":memory:")
    run(store, result())
    for k in range(ll.DEMOTE_AFTER_TRADES):
        tid = store.lane_open("lab-orb5-qqq", "SPY", T0, 2.0, 1, True, {"multiplier": 100, "fees_open": 1.0})
        store.lane_close(tid, T0, 1.9, "setup_stop", {"fees_close": 1.0})
    reg = run(store, result())
    assert reg["lab-orb5-qqq"]["status"] == "paused" and reg["lab-orb5-qqq"]["closed"] == 20
    assert reg["lab-orb5-qqq"]["net_after_fees"] == round(20 * (-10.0 - 2.0), 2)


def bars_for(closes, first=(100.0, 100.6, 99.9, 100.5)):
    out = [IntradayBar(T0, *first, 1000.0)]
    for k, c in enumerate(closes, start=1):
        out.append(IntradayBar(T0 + timedelta(minutes=5 * k), c, c + 0.05, c - 0.05, c, 1000.0))
    return out


def lane_and_feed(bars, now_box):
    store = Store(":memory:")
    run(store, result())
    prov = OptFeed(lambda: now_box[0], bars)
    lanes = ll.LabLanes(prov, store, ol.Feed(prov, lambda: now_box[0]), clock=lambda: now_box[0])
    return lanes, prov, store


def test_a_promoted_lane_buys_on_the_setups_own_signal_and_exits_on_its_own_stop():
    box = [T0 + timedelta(minutes=5, seconds=30)]           # the first 5-minute bar (up) has just completed
    bars = bars_for([])
    lanes, prov, store = lane_and_feed(bars, box)
    out = lanes.step()
    held = store.lane_trades("lab-orb5-qqq", True, 10)
    assert len(held) == 1 and held[0]["open_payload"]["right"] == "C", out
    assert lanes.step()[0]["opened"] == []                   # the same bar never buys twice
    prov.bars = bars_for([100.4, 99.7])                      # the underlying breaks the first bar's low
    box[0] = T0 + timedelta(minutes=15, seconds=30)
    out = lanes.step()
    done = store.lane_trades("lab-orb5-qqq", True, 10)[0]
    assert done["closed_at"] and done["close_reason"] == "setup_stop", out


def test_a_paused_lab_lane_buys_nothing_but_still_closes_by_the_close():
    box = [T0 + timedelta(minutes=5, seconds=30)]
    lanes, prov, store = lane_and_feed(bars_for([]), box)
    lanes.step()
    reg = ll.registry(store)
    reg["lab-orb5-qqq"].update(status="paused", paused_reason="test")
    store.set_state(ll.REGISTRY_KEY, __import__("json").dumps(reg))
    prov.bars = bars_for([100.6 + 0.01 * k for k in range(75)])
    box[0] = datetime(2026, 12, 3, 15, 51, tzinfo=NY).astimezone(timezone.utc)
    out = lanes.step()
    trades = store.lane_trades("lab-orb5-qqq", True, 10)
    assert len(trades) == 1 and trades[0]["close_reason"] == "flat_by_close" and out[0]["opened"] == []


def test_the_lab_run_promotes_lanes_by_itself():
    from optplat import intraday_lab as il

    store = Store(":memory:")
    rep = il.run_and_store(store, ["SPY"], True, downloader=lambda s: [])
    assert "lab_lanes" in rep and ll.registry(store) == rep["lab_lanes"]


def test_a_signal_on_an_older_bar_than_the_newest_is_still_taken():
    """Regression 2026-12-02: the lanes looked only at the newest bar. ORB-30 short fires once, on the FIRST close below
    the 09:30-10:00 low; when that bar and the next arrived together, the signal was skipped and nothing traded."""
    store = Store(":memory:")
    run(store, result(setup="orb-30", direction="short (puts)"))
    rng = [IntradayBar(T0 + timedelta(minutes=5 * k), 100.0, 100.2, 99.9, 100.0 + (0.05 if k % 2 else -0.05), 1000.0)
           for k in range(6)]                                   # 09:30-10:00 range, low 99.9
    brk = IntradayBar(T0 + timedelta(minutes=30), 99.95, 99.96, 99.4, 99.5, 1000.0)   # 10:00 bar closes below: signal
    nxt = IntradayBar(T0 + timedelta(minutes=35), 99.5, 99.6, 99.3, 99.4, 1000.0)     # 10:05 bar: already below, no signal
    box = [T0 + timedelta(minutes=40, seconds=30)]              # both completed before this lane's check
    prov = OptFeed(lambda: box[0], rng + [brk, nxt])
    lanes = ll.LabLanes(prov, store, ol.Feed(prov, lambda: box[0]), clock=lambda: box[0])
    out = lanes.step()
    trades = store.lane_trades("lab-orb-30-short", True, 10)
    assert len(trades) == 1 and trades[0]["open_payload"]["right"] == "P", out
    assert trades[0]["open_payload"]["signal"]["bar"] == brk.ts.isoformat()
    assert lanes.step()[0]["opened"] == []                      # never twice for the same signal


def test_the_report_shows_each_lab_lanes_last_check():
    box = [T0 + timedelta(minutes=5, seconds=30)]
    lanes, prov, store = lane_and_feed(bars_for([]), box)
    lanes.step()
    row = lanes.report(box[0])["lanes"][0]
    assert row["last_check"] is not None and row["last_check"]["opened"] == 1 and row["last_tried"] is not None


def test_a_skipped_entry_says_which_limit_removed_each_contract():
    """2026-12-02: every first lab-lane signal was skipped as 'no put met the limits' with no reason. Now it says."""
    from optplat.marketdata import ChainRow, MarketSnapshot
    from optplat.models import OptionContract, Right

    now = T0
    exp = (now + timedelta(days=9)).date()
    rows = (ChainRow(OptionContract("NVDA", exp, Right.PUT, 150.0), 4.0, 4.1, None, 500, 0.4),     # volume unknown
            ChainRow(OptionContract("NVDA", exp, Right.PUT, 152.5), 5.0, 5.1, 300, None, 0.4),     # OI unknown
            ChainRow(OptionContract("NVDA", exp, Right.PUT, 147.5), 3.0, 4.0, 300, 500, 0.4))      # spread 25%
    snap = MarketSnapshot("NVDA", 150.0, (150.0,), rows, now, "ibkr-own", False)
    p = ll.params_for("lab-x", {"setup": "orb-30", "direction": "short (puts)", "option": "7-14 DTE",
                                "promoted_at": now.isoformat(), "symbols": ["NVDA"]})
    assert ol.pick_contract(snap, Right.PUT, now, p, verify_later=True) is None
    why = ol.why_no_pick(snap, Right.PUT, now, p)
    assert "3 puts in 7-14 DTE" in why and "volume unknown 1" in why and "open interest unknown 1" in why and "spread 1" in why


def test_a_lab_trade_held_past_expiry_settles_at_intrinsic():
    """Board B-20261204-1: a carried lab trade whose contract expired had no quote and stayed open for ever."""
    from optplat.marketdata import Bar
    box = [T0 + timedelta(minutes=5, seconds=30)]
    lanes, prov, store = lane_and_feed(bars_for([]), box)
    lanes.step()
    t = store.lane_trades("lab-orb5-qqq", True, 10)[0]
    o = t["open_payload"]
    expiry = date.fromisoformat(o["expiry"])
    prov.quotes_for = lambda contracts: []
    prov.daily = {t["symbol"]: [Bar(expiry, o["strike"] - 1.0, 1e6)]}     # a call $1 out of the money: worth 0
    box[0] = datetime.combine(expiry + timedelta(days=1), datetime.min.time(), NY).replace(hour=10).astimezone(timezone.utc)
    out = lanes.step()
    done = store.lane_trades("lab-orb5-qqq", True, 10)[0]
    assert done["closed_at"] and done["close_reason"] == "expired_unmarked" and done["exit_price"] == 0.0, out
