"""Intraday lab: the declared setups and pass rules behave as written. All bars here are synthetic test fixtures."""
import math
import random
from datetime import date, datetime, time, timedelta, timezone

from fastapi.testclient import TestClient

from optplat import intraday_lab as il
from optplat.marketdata import IntradayBar
from optplat.market_clock import NY
from optplat.store import Store


def session_bars(day, closes, vol=1000.0, spread=0.05):
    """One New York regular session of 5-minute bars from 09:30 with the given closes (open = previous close)."""
    start = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY).astimezone(timezone.utc)
    out, prev = [], closes[0]
    for k, c in enumerate(closes):
        o = prev
        out.append(IntradayBar(start + timedelta(minutes=5 * k), o, max(o, c) + spread, min(o, c) - spread, c, vol))
        prev = c
    return out


def weekdays(start, n):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def random_walk_days(n=30, seed=1, start=date(2026, 9, 1)):
    rng, px, bars = random.Random(seed), 100.0, []
    for d in weekdays(start, n):
        closes = []
        for _ in range(78):
            px *= 1 + rng.gauss(0, 0.001)
            closes.append(px)
        bars += session_bars(d, closes)
    return bars


def test_sessions_compute_vwap_atr_and_drop_out_of_hours_bars():
    d = date(2026, 9, 1)
    bars = session_bars(d, [100 + 0.1 * k for k in range(78)])
    pre = IntradayBar(bars[0].ts - timedelta(minutes=30), 99, 99, 99, 99, 1)
    days = il.sessions([pre] + bars)
    assert len(days) == 1 and len(days[0].bars) == 78 and days[0].t[0] == time(9, 30)
    assert days[0].atr[il.ATR_BARS - 2] is None and days[0].atr[il.ATR_BARS - 1] is not None
    assert days[0].vwap[0] < days[0].vwap[-1] < days[0].bars[-1].close  # rising day: VWAP lags price


def test_stop_is_checked_before_target_on_the_same_bar():
    d = date(2026, 9, 1)
    closes = [100.0] * 30
    bars = session_bars(d, closes, spread=0.0)
    day = il.sessions(bars)[0]
    i = 20
    a = day.atr[i] or 0.0
    # next bar spans both the stop and the target: the pessimistic order takes the stop
    wide = IntradayBar(bars[i + 1].ts, 100, 100 + 10 * a + 5, 100 - 10 * a - 5, 100, 1000)
    day.bars[i + 1] = wide
    day.atr[i] = 1.0
    tr = il.simulate(day, i, 1, il.SETUPS[0])
    assert tr["reason"] == "stop" and tr["ret_pct"] < 0


def test_everything_is_flat_by_15_50_and_slippage_costs_both_ways():
    d = date(2026, 9, 1)
    day = il.sessions(session_bars(d, [100.0] * 78, spread=0.0001))[0]
    day.atr = [1.0] * 78
    i = day.t.index(time(15, 0))
    tr = il.simulate(day, i, 1, il.SETUPS[-1])
    assert tr["reason"] in ("flat", "time") and day.t[tr["exit_index"]] <= time(15, 50)
    assert abs(tr["ret_pct"] - ((1 - il.SLIPPAGE_PCT / 100) / (1 + il.SLIPPAGE_PCT / 100) - 1) * 100) < 1e-9


def test_opening_range_breakout_fires_once_on_the_first_close_above_the_range():
    d = date(2026, 9, 1)
    closes = [100.0] * 6 + [100.0] * 4 + [101.0] + [101.5] * 67
    day = il.sessions(session_bars(d, closes))[0]
    fired = [i for i in range(len(closes)) if il.orb30(day, i) == 1]
    assert fired == [10]


def test_gap_go_and_gap_fade_read_the_first_half_hour():
    prev, d = date(2026, 9, 1), date(2026, 9, 2)
    bars = session_bars(prev, [100.0] * 78) + session_bars(d, [101.0] + [101.5] * 77)  # +1% gap that held
    days = il.sessions(bars)
    i = days[1].t.index(time(9, 55))
    assert il.gap_go(days[1], i) == 1 and il.gap_fade(days[1], i) == 0


def test_a_random_walk_produces_no_candidate():
    bars = {s: random_walk_days(seed=k) for k, s in enumerate(["AAA", "BBB", "CCC"])}
    rep = il.evaluate(bars, fictional=True)
    assert rep["fictional"] and rep["candidates"] == 0 and rep["tried"] == 2 * len(il.SETUPS)
    assert "FICTIONAL" in rep["note"] and rep["holdout_from"] is not None


def test_a_planted_pattern_is_found_and_beats_random_entries():
    """Timing matters here: on breakout days the move comes right after the opening range breaks, then gives it all back
    by the close; other days are noise. Random entries through the day earn nothing; the breakout long must pass."""
    bars = {}
    for k, s in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        out, px = [], 100.0 + k
        for n, d in enumerate(weekdays(date(2026, 9, 1), 40)):
            rng = random.Random(1000 * k + n)
            closes = [px + rng.gauss(0, 0.005) for _ in range(6)]
            if n % 2 == 0:  # breakout day: +0.12% a bar for an hour, then a slow fade back to the open
                for _ in range(12):
                    closes.append(closes[-1] * 1.0012)
                top = closes[-1]
                for m in range(60):
                    closes.append(top + (px - top) * (m + 1) / 60)
            else:
                for _ in range(72):
                    closes.append(px + rng.gauss(0, 0.005))
            out += session_bars(d, closes, spread=0.01)
        bars[s] = out
    rep = il.evaluate(bars, fictional=True, setups=[s for s in il.SETUPS if s.name == "orb-30"])
    longs = [r for r in rep["results"] if r["direction"].startswith("long")][0]
    assert longs["verdict"] == "CANDIDATE", longs["reasons"]
    assert longs["random_holdout"]["p_value"] <= rep["alpha_per_setup"]


def test_being_long_on_up_days_is_not_credited_to_the_setup():
    """Every day trends up from 10:00: any long wins, so a setup that is merely long must NOT beat random longs."""
    bars = {}
    for k, s in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        out, px = [], 100.0 + k
        for n, d in enumerate(weekdays(date(2026, 9, 1), 40)):
            rng = random.Random(1000 * k + n)
            closes = [px + rng.gauss(0, 0.01) for _ in range(6)]
            for _ in range(72):
                closes.append(closes[-1] * (1 + 0.00035 + rng.gauss(0, 0.0003)))
            out += session_bars(d, closes, spread=0.01)
            px = closes[-1]
        bars[s] = out
    rep = il.evaluate(bars, fictional=True, setups=[s for s in il.SETUPS if s.name == "orb-30"])
    longs = [r for r in rep["results"] if r["direction"].startswith("long")][0]
    assert longs["verdict"] == "REJECTED" and any("random" in w for w in longs["reasons"])


def test_a_tiny_holdout_is_rejected_not_passed():
    bars = {"AAA": random_walk_days(n=6)}
    rep = il.evaluate(bars, fictional=True)
    assert all(r["verdict"] == "REJECTED" for r in rep["results"])
    assert any("holdout too small" in w for r in rep["results"] for w in r["reasons"])


def test_load_bars_stores_downloads_so_history_grows_and_lists_failures():
    store = Store(":memory:")
    d = date(2026, 9, 1)
    good = session_bars(d, [100.0] * 78)

    def dl(sym):
        if sym == "BAD":
            raise RuntimeError("blocked")
        return good

    bars, errors = il.load_bars(store, ["SPY", "BAD"], False, downloader=dl, now=good[-1].ts)
    assert len(bars["SPY"]) == 78 and bars["BAD"] == [] and errors and "BAD" in errors[0]
    bars2, _ = il.load_bars(store, ["SPY"], False, downloader=lambda s: [], now=good[-1].ts)
    assert len(bars2["SPY"]) == 78  # kept from the first run


def test_report_is_valid_json_without_infinities():
    import json

    rep = il.evaluate({s: random_walk_days(seed=k) for k, s in enumerate(["AAA", "BBB"])}, fictional=True)
    json.loads(json.dumps(rep, default=str), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def test_api_runs_in_the_background_and_needs_the_token():
    from optplat.api import create_app
    from optplat.broker import SimBroker
    from optplat.engine import EngineConfig, Runner, TradingEngine
    from optplat.marketdata import DemoDataProvider
    from optplat.orders import OrderManager
    from optplat.strategy import LiquidTrendStrategy

    token = "t" * 24
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, DemoDataProvider(), LiquidTrendStrategy(), default_config=EngineConfig())
    runner = Runner(engine)
    with TestClient(create_app(manager, token, engine, runner)) as c:
        assert c.post("/api/intraday-lab/run").status_code == 401
        assert c.get("/api/intraday-lab", headers={"X-API-Token": token}).json()["report"] is None
        assert c.post("/api/intraday-lab/run", headers={"X-API-Token": token}).json()["started"] in (True, False)
    runner.stop()
