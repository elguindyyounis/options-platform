"""Moved unchanged from tests/test_tracker.py with the rotation module (v2 phase 1, slice 2)."""
from fastapi.testclient import TestClient

from optplat.api import create_app
from optplat.broker import SimBroker
from optplat.engine import EngineConfig, TradingEngine
from optplat.marketdata import DemoDataProvider
from optplat.orders import OrderManager
from optplat.store import Store
from optplat.strategy import LiquidTrendStrategy


def test_the_rotation_endpoint_reads_stored_scans():
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, DemoDataProvider(), LiquidTrendStrategy(), default_config=EngineConfig())
    with TestClient(create_app(manager, "t" * 24, engine, None)) as c:
        assert c.get("/api/rotation").status_code == 401
        body = c.get("/api/rotation", headers={"X-API-Token": "t" * 24}).json()
    assert body["ready"] is False and body["sectors"] == [] and body["caveat"]
