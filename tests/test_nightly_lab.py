"""The intraday lab runs after each New York close by itself (regression: 2026-12-01 the first nightly run never happened)."""
import json
from datetime import datetime, timedelta, timezone

from optplat import intraday_lab
from optplat.broker import SimBroker
from optplat.engine import LAB_RETRY_MIN, EngineConfig, TradingEngine
from optplat.market_clock import NY
from optplat.marketdata import DemoDataProvider
from optplat.orders import OrderManager
from optplat.store import Store
from optplat.strategy import LiquidTrendStrategy


def engine_at(box):
    eng = TradingEngine(OrderManager(SimBroker(), Store(":memory:")), DemoDataProvider(), LiquidTrendStrategy(),
                        default_config=EngineConfig(), clock=lambda: box[0])
    return eng


def fake_runs(monkeypatch, box, fail=False):
    calls = []

    def run(store, symbols, fictional, **kw):
        calls.append(box[0])
        if fail:
            raise RuntimeError("download blocked")
        store.set_state("intraday_lab_latest", json.dumps({"generated_at": box[0].isoformat(), "results": []}))
        return {}

    monkeypatch.setattr(intraday_lab, "run_and_store", run)
    return calls


def ny(h, m, day=1):
    return datetime(2026, 12, day, h, m, tzinfo=NY).astimezone(timezone.utc)


def tick(eng):
    eng.maybe_intraday_lab()
    if getattr(eng, "_lab_thread", None) is not None:
        eng._lab_thread.join(5)


def test_a_midday_first_run_does_not_use_up_the_after_close_run(monkeypatch):
    box = [ny(12, 57)]
    eng = engine_at(box)
    calls = fake_runs(monkeypatch, box)
    tick(eng)                      # never ran: runs at once
    box[0] = ny(14, 0)
    tick(eng)                      # same afternoon, before 16:15: nothing
    box[0] = ny(16, 16)
    tick(eng)                      # after the close: runs again (this is what failed on 2026-12-01)
    box[0] = ny(16, 50)
    tick(eng)                      # once per close
    assert calls == [ny(12, 57), ny(16, 16)]


def test_a_failed_run_is_retried_and_its_error_is_kept(monkeypatch):
    box = [ny(16, 20)]
    eng = engine_at(box)
    calls = fake_runs(monkeypatch, box, fail=True)
    tick(eng)
    assert "download blocked" in eng.store.get_state("intraday_lab_error", "")
    box[0] = ny(16, 20) + timedelta(minutes=LAB_RETRY_MIN - 1)
    tick(eng)
    box[0] = ny(16, 20) + timedelta(minutes=LAB_RETRY_MIN + 1)
    tick(eng)
    assert len(calls) == 2
