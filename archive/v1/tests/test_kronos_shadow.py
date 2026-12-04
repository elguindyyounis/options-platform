"""Kronos shadow forecaster and K1. The model and bars here are synthetic test fixtures; nothing is a real result."""
import math
import sys
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from optplat import kronos_shadow as ks
from optplat.marketdata import IntradayBar
from optplat.store import Store

# 2026-12-02 is a Wednesday; 15:00 UTC is 10:00 New York (EST).
DAY = datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)


def bars_until(end_utc, n=60, start_px=100.0, step=0.01):
    """n completed 5-minute bars, the last one ENDING at end_utc."""
    first = end_utc - ks.BAR * n
    return [IntradayBar(first + ks.BAR * i, start_px + step * i, start_px + step * i + 0.05, start_px + step * i - 0.05,
                        start_px + step * i, 1000.0) for i in range(n)]


class Provider:
    fictional = False

    def __init__(self, bars_by_symbol):
        self.bars = bars_by_symbol

    def intraday_bars(self, symbol):
        if symbol not in self.bars:
            raise RuntimeError("no bars")
        return self.bars[symbol]


class Model:
    def __init__(self, delta=0.5, fail=False):
        self.delta, self.fail, self.calls = delta, fail, 0

    def predict_close(self, bars, future):
        self.calls += 1
        assert len(future) == ks.HORIZON_BARS and future[0] == datetime.fromisoformat(bars[-1]["ts"]) + ks.BAR
        if self.fail:
            raise RuntimeError("model unavailable")
        return float(bars[-1]["close"]) + self.delta


def make(now, symbols=("SPY",), model=None, n=60):
    store = Store(":memory:")
    prov = Provider({s: bars_until(now, n) for s in symbols})
    return store, prov, ks.KronosShadow(prov, store, model or Model(), clock=lambda: now, symbols=symbols)


def test_importing_the_module_does_not_pull_in_torch():
    assert "torch" not in sys.modules  # PyTorch stays an optional add-on, never a platform dependency


def test_records_bars_then_one_forecast_per_name_per_bar():
    now = DAY + timedelta(hours=3)  # 11:00 New York
    store, prov, shadow = make(now, ("SPY", "QQQ"))
    assert shadow.record_bars() == 120
    assert shadow.forecast() == 2
    assert shadow.forecast() == 0 and shadow.model.calls == 2  # the same bar is never forecast twice
    rows = store.kronos_forecasts(False)
    assert {r["symbol"] for r in rows} == {"SPY", "QQQ"} and all(r["horizon_bars"] == 6 for r in rows)


def test_no_forecast_outside_the_window_with_short_context_or_from_a_stale_bar():
    early = DAY + timedelta(hours=1, minutes=55)  # 09:55 New York
    store, _, shadow = make(early)
    shadow.record_bars()
    assert shadow.forecast() == 0
    late = DAY + timedelta(hours=7, minutes=5)  # 15:05 New York: the target would end after 15:30
    store, _, shadow = make(late)
    shadow.record_bars()
    assert shadow.forecast() == 0
    store, _, shadow = make(DAY + timedelta(hours=3), n=ks.MIN_CONTEXT - 1)
    shadow.record_bars()
    assert shadow.forecast() == 0
    now = DAY + timedelta(hours=3)
    store, _, shadow = make(now)
    shadow.record_bars()
    shadow.clock = lambda: now + timedelta(seconds=ks.MAX_BAR_AGE_S + 60)  # newest stored bar has gone stale
    assert shadow.forecast() == 0


def test_a_failed_or_unusable_model_records_nothing_and_says_why():
    now = DAY + timedelta(hours=3)
    store, _, shadow = make(now, model=Model(fail=True))
    shadow.record_bars()
    assert shadow.forecast() == 0 and "model unavailable" in shadow.status["errors"][0]
    store, _, shadow = make(now, model=Model(delta=math.nan))
    shadow.record_bars()
    assert shadow.forecast() == 0 and "unusable" in shadow.status["errors"][0]
    assert store.kronos_forecasts(False) == []


def test_missing_bars_for_one_name_do_not_stop_the_others():
    now = DAY + timedelta(hours=3)
    store = Store(":memory:")
    shadow = ks.KronosShadow(Provider({"SPY": bars_until(now)}), store, Model(), clock=lambda: now, symbols=("SPY", "QQQ"))
    shadow.record_bars()
    assert any("QQQ" in e for e in shadow.status["bar_errors"]) and shadow.forecast() == 1


def test_score_signs_the_real_move_by_the_call_and_waits_for_the_target_bar():
    now = DAY + timedelta(hours=3)
    store, prov, shadow = make(now, model=Model(delta=+0.5))
    shadow.record_bars()
    shadow.forecast()
    assert ks.score(store, False)[0]["signed_bp"] is None  # target bar not stored yet
    origin = datetime.fromisoformat(store.kronos_forecasts(False)[0]["origin_ts"])
    last = store.intraday_bar_at("SPY", origin, False)["close"]
    target = IntradayBar(origin + ks.BAR * ks.HORIZON_BARS, last, last, last, last * 0.99, 10.0)
    store.record_intraday_bars("SPY", [target], False, now)
    r = ks.score(store, False)[0]
    assert r["call"] == 1 and abs(r["signed_bp"] - (-100.0)) < 1e-6  # called up, fell 1%: -100 bp


def test_bars_older_than_the_retention_are_dropped_relative_to_the_given_clock():
    store = Store(":memory:")
    old = IntradayBar(DAY - timedelta(days=401), 1, 1, 1, 1, 1)
    new = IntradayBar(DAY, 1, 1, 1, 1, 1)
    store.record_intraday_bars("SPY", [old, new], False, DAY)  # default keeps 400 days (the intraday lab needs history)
    assert [b["ts"] for b in store.intraday_history("SPY", False)] == [DAY.isoformat()]


def test_a_flat_call_is_not_scored():
    store = Store(":memory:")
    origin = DAY + timedelta(hours=3)
    store.record_intraday_bars("SPY", [IntradayBar(origin + ks.BAR * 6, 1, 1, 1, 101.0, 1)], False, origin)
    store.record_kronos_forecast("SPY", origin, origin, 100.0, 100.0, 6, 60, ks.MODEL_ID, False)
    assert ks.score(store, False)[0]["signed_bp"] is None


SYMS = ["SPY", "QQQ", "IWM", "AAPL", "NVDA", "TSLA"]


def sessions(start, n):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def scored_rows(value_for, days=20, start=date(2026, 12, 2)):
    rows = []
    for i, d in enumerate(sessions(start, days)):
        end = datetime(d.year, d.month, d.day, 16, 0, tzinfo=timezone.utc)  # 11:00 New York
        for j, s in enumerate(SYMS):
            rows.append({"symbol": s, "origin_end": end.isoformat(), "day": d.isoformat(), "call": 1,
                         "signed_bp": value_for(i, j)})
    return rows


def test_k1_is_collecting_until_the_fixed_sample_exists():
    assert ks.k1_evaluate(scored_rows(lambda i, j: 5.0, days=19))["verdict"] == "COLLECTING"


def test_k1_ignores_forecasts_before_its_first_day_and_outside_the_window():
    early = scored_rows(lambda i, j: 50.0, days=3, start=date(2026, 11, 25))
    outside = [{**r, "origin_end": r["origin_end"].replace("T16:00", "T20:30")} for r in scored_rows(lambda i, j: 50.0, days=3)]
    assert ks.k1_observations(early + outside) == []


def test_k1_consistent_skill_passes_and_no_skill_fails():
    good = ks.k1_evaluate(scored_rows(lambda i, j: 4.0 + ((i * 7 + j * 3) % 5)))
    assert good["verdict"] == "PASSED_CRITERIA" and good["observations"] == 120 and good["ci_level"] == 0.95
    noise = ks.k1_evaluate(scored_rows(lambda i, j: (-1) ** (i + j) * 10.0))
    assert noise["verdict"] == "FAILED_CRITERIA"


def test_k1_a_few_big_winners_cannot_carry_it():
    r = ks.k1_evaluate(scored_rows(lambda i, j: 2000.0 if (i, j) in ((15, 0), (16, 1), (17, 2)) else -2.0))
    assert r["verdict"] == "FAILED_CRITERIA"


def test_engine_hook_is_a_no_op_when_off_and_never_raises():
    from optplat.broker import SimBroker
    from optplat.engine import EngineConfig, TradingEngine
    from optplat.marketdata import DemoDataProvider
    from optplat.orders import OrderManager
    from optplat.strategy import LiquidTrendStrategy

    engine = TradingEngine(OrderManager(SimBroker(), Store(":memory:")), DemoDataProvider(), LiquidTrendStrategy(),
                           default_config=EngineConfig())
    assert engine.kronos is None and engine.maybe_kronos() is None

    class Boom:
        def maybe_run(self):
            raise RuntimeError("boom")

    engine.kronos = Boom()
    engine.set_config({"enforce_market_hours": False})
    assert engine.maybe_kronos() is None


def test_api_reports_off_and_needs_the_token():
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
        assert c.get("/api/kronos").status_code == 401
        body = c.get("/api/kronos", headers={"X-API-Token": token}).json()
    runner.stop()
    assert body["enabled"] is False and body["k1"]["verdict"] == "COLLECTING" and body["forecasts"] == 0
