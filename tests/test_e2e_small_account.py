"""End to end: the $1,000 account opens a trade and closes it through the same path the server loop uses.

Critical path item (owner 2026-11-30): the go-live goal is 30+ closed trades in this lane, so CI must prove the whole
chain still works: engine switch and market hours -> all lanes step -> $1,000 lane entry -> exit -> account report and
no-trade alarm. Each part has unit tests; this catches wiring breaks between them, which fail silently in production
(every lane step swallows exceptions). Demo data: fictional, proves nothing about an edge.
"""
import json
from datetime import timedelta

from fastapi.testclient import TestClient

from optplat import small_account as sa
from optplat.api import create_app
from optplat.broker import SimBroker
from optplat.engine import EngineConfig, TradingEngine
from optplat.market_clock import NY
from optplat.optionlanes import RUN_EVERY
from optplat.orders import OrderManager
from optplat.quietday import quiet_report
from optplat.store import Store
from optplat.strategy import LiquidTrendStrategy
from test_optionlanes import H, TOKEN, OptFeed, short_up


def test_the_thousand_dollar_account_opens_and_closes_a_trade_through_the_engine():
    bars, now = short_up()
    box = [now]
    prov = OptFeed(lambda: box[0], bars)
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, prov, LiquidTrendStrategy(), clock=lambda: box[0], default_config=EngineConfig())
    engine.set_config({"option_lanes_enabled": True})   # market hours stay enforced: `now` is inside the session
    store = engine.store

    def last_check():
        return json.loads(store.get_state(f"optlane_last_result:{sa.LANE}", "{}"))

    # 1. the loop's call (not forced) opens at least one contract of $1.00 or less
    assert engine.maybe_option_lanes() is not None
    opened = store.lane_trades(sa.LANE, True, 50)
    assert opened, last_check()
    assert last_check()["errors"] == [] and all(t["entry_price"] <= sa.MAX_ASK for t in opened)

    # 2. the bid rises past the lane's target; after the lane's own throttle, the next loop call closes everything
    up = 1 + sa.SMALL.target_pct / 100 + 0.05
    for t in opened:
        prov.override[t["open_payload"]["contract"]] = (t["entry_price"] * up, t["entry_price"] * (up + 0.05))
    box[0] = now + RUN_EVERY["short"] + timedelta(seconds=1)
    engine.maybe_option_lanes()
    ids = {t["id"] for t in opened}
    done = [t for t in store.lane_trades(sa.LANE, True, 50) if t["id"] in ids]
    assert all(t["close_reason"] == "target" for t in done), last_check()
    assert last_check()["errors"] == []

    # 3. the account shows the result after both fees, and the no-trade alarm sees this lane's entry
    pnl = sum(t["exit_price"] * t["quantity"] * 100 - t["close_payload"]["fees_close"]
              - t["entry_price"] * t["quantity"] * 100 - t["open_payload"]["fees_open"] for t in done)
    assert pnl > 0
    with TestClient(create_app(manager, TOKEN, engine, None)) as c:
        acct = c.get("/api/small-account", headers=H).json()["account"]
    assert acct["realized_pnl"] == round(pnl, 2) or abs(acct["realized_pnl"] - pnl) < 0.02
    assert acct["equity"] > sa.START_EQUITY and acct["start_equity"] == sa.START_EQUITY
    row = next(r for r in quiet_report(store, engine.config(), True, box[0])["traders"] if r["id"] == sa.LANE)
    assert row["enabled"] and row["last_entry_day"] == now.astimezone(NY).date().isoformat(), row
