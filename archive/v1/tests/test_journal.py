from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from helpers import NOW
from optplat.dataquality import MAX_SNAPSHOT_AGE_S
from optplat.journal import (MIN_SAMPLE, OK, PENDING, READ_ALLOWANCE_S, UNOBSERVABLE, forward_return, journal_summary,
                             read_moment)
from optplat.marketdata import ChainRow, snapshot_to_dict
from optplat.models import OptionContract, Right
from test_engine import EXPIRY, build, snapshot

ENTRIES = {"auto_entries": True, "reentry_cooldown_s": 0}




# ------------------------------------------------------------ forward outcomes
def decision(ref=5.0, ts=NOW, fictional=False):
    c = OptionContract("AAA", EXPIRY, Right.CALL, 160.0)
    return {"ts": ts.isoformat(), "symbol": "AAA", "ref_price": ref, "fictional": fictional,
            "payload": {"contract": c.to_dict()}}


def record_later(store, hours, bid, ask=None, strike=160.0, fictional=False, download_s=0.0):
    at = NOW + timedelta(hours=hours)
    done = at + timedelta(seconds=download_s)  # the provider stamps the snapshot when its download finishes
    snap = replace(snapshot(), as_of=done,
                   rows=(ChainRow(OptionContract("AAA", EXPIRY, Right.CALL, strike), bid, ask or bid + 0.2, 100, 1000, 0.3),))
    store.record_snapshot("AAA", at, done, "test", fictional, True, snapshot_to_dict(snap))


def test_forward_return_uses_the_bid_from_the_first_snapshot_at_or_after_the_horizon():
    engine, manager, *_ = build()
    store = manager.store
    record_later(store, 4.1, bid=6.0)
    assert forward_return(store, decision(), 4, NOW + timedelta(hours=5)) == (OK, 20.0)
    assert forward_return(store, decision(), 24, NOW + timedelta(hours=5)) == (PENDING, None)  # too early to know


def test_a_gap_or_missing_contract_is_unobservable_never_estimated():
    engine, manager, *_ = build()
    store = manager.store
    record_later(store, 31.0, bid=6.0)  # the only later snapshot is 7 hours past the 24h mark: a gap
    assert forward_return(store, decision(), 24, NOW + timedelta(hours=40)) == (UNOBSERVABLE, None)
    record_later(store, 29.0, bid=6.0)  # 5 hours past the mark is within the 25% tolerance
    assert forward_return(store, decision(), 24, NOW + timedelta(hours=40)) == (OK, 20.0)
    store.prune_snapshots(NOW + timedelta(hours=29.5))  # forget the 29h reading, leaving only the gappy one
    assert forward_return(store, decision(), 24, NOW + timedelta(hours=40)) == (UNOBSERVABLE, None)
    record_later(store, 4.1, bid=6.0, strike=170.0)  # a snapshot exists but without our contract
    assert forward_return(store, decision(), 4, NOW + timedelta(hours=5)) == (UNOBSERVABLE, None)
    assert forward_return(store, decision(ref=0), 4, NOW + timedelta(hours=5)) == (UNOBSERVABLE, None)


def test_a_snapshot_whose_download_finished_after_the_cycle_started_is_still_scored():
    # Live cycles stamp recorded_at at the cycle start; downloads finish seconds later. That used to read as
    # "ahead of the clock" and made the outcome UNOBSERVABLE, so the committee's agents were almost never scored.
    engine, manager, *_ = build()
    record_later(manager.store, 4.1, bid=6.0, download_s=40)
    assert forward_return(manager.store, decision(), 4, NOW + timedelta(hours=5)) == (OK, 20.0)


def test_a_snapshot_stamped_far_ahead_of_its_cycle_is_still_rejected():
    engine, manager, *_ = build()
    record_later(manager.store, 4.1, bid=6.0, download_s=READ_ALLOWANCE_S + 60)  # beyond one cycle: truly ahead
    assert forward_return(manager.store, decision(), 4, NOW + timedelta(hours=5)) == (UNOBSERVABLE, None)


def test_a_stale_snapshot_is_still_rejected():
    engine, manager, *_ = build()
    record_later(manager.store, 4.1, bid=6.0, download_s=-(MAX_SNAPSHOT_AGE_S + 60))  # quote far older than the cycle
    assert forward_return(manager.store, decision(), 4, NOW + timedelta(hours=5)) == (UNOBSERVABLE, None)


def test_read_moment_only_moves_forward_within_one_cycle():
    assert read_moment(NOW, NOW + timedelta(seconds=30)) == NOW + timedelta(seconds=30)
    assert read_moment(NOW, NOW - timedelta(seconds=30)) == NOW
    assert read_moment(NOW, NOW + timedelta(seconds=READ_ALLOWANCE_S + 1)) == NOW


def test_a_later_snapshot_that_fails_the_quality_gate_is_not_used():
    engine, manager, *_ = build()
    store = manager.store
    record_later(store, 4.1, bid=7.0, ask=6.0)  # crossed row: dropped by the gate, so no usable row remains
    assert forward_return(store, decision(), 4, NOW + timedelta(hours=5)) == (UNOBSERVABLE, None)


def test_a_zero_bid_later_is_a_total_loss_not_a_skipped_sample():
    engine, manager, *_ = build()
    record_later(manager.store, 4.1, bid=0.0, ask=0.1)
    assert forward_return(manager.store, decision(), 4, NOW + timedelta(hours=5)) == (OK, -100.0)


def test_real_decisions_never_read_fictional_snapshots():
    engine, manager, *_ = build()
    record_later(manager.store, 4.1, bid=6.0, fictional=True)
    assert forward_return(manager.store, decision(), 4, NOW + timedelta(hours=5)) == (PENDING, None)


# ------------------------------------------------------------ summary
def test_summary_groups_by_disposition_and_marks_small_samples_descriptive():
    engine, manager, _, provider, clock = build(auto_entries=True)
    provider.set_snapshot(two_row_snapshot())
    engine.run_cycle()
    record_later(manager.store, 4.2, bid=6.0)
    summary = journal_summary(manager.store, NOW + timedelta(hours=6))
    assert summary["decisions"] >= 2 and "ENTRY:FILLED" in summary["by_disposition"]
    filled = summary["forward_return_by_disposition"]["FILLED"]
    assert filled["candidates"] == 1 and filled["4h"]["descriptive_only"] is True
    assert filled["24h"]["pending"] == 1 and "not independent" in summary["caveat"]
    assert MIN_SAMPLE == 30


def test_summary_excludes_fictional_decisions_by_default():
    engine, manager, _, provider, _ = build(auto_entries=True)
    provider.fictional = True
    engine.run_cycle()
    assert journal_summary(manager.store, NOW)["decisions"] == 0
    assert journal_summary(manager.store, NOW, include_fictional=True)["decisions"] >= 1


# ------------------------------------------------------------ API
def test_journal_endpoints_need_the_token_and_return_records():
    from test_api_engine import H, TOKEN  # noqa: F401
    from optplat.api import create_app
    from optplat.broker import SimBroker
    from optplat.engine import TradingEngine
    from optplat.marketdata import DemoDataProvider
    from optplat.orders import OrderManager
    from optplat.store import Store
    from optplat.strategy import LiquidTrendStrategy

    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, DemoDataProvider(), LiquidTrendStrategy())
    engine.set_config({"auto_entries": True, "enforce_market_hours": False})
    with TestClient(create_app(manager, TOKEN, engine)) as c:
        assert c.get("/api/journal").status_code == 401 and c.get("/api/journal/summary").status_code == 401
        c.post("/api/engine/cycle", headers=H)
        rows = c.get("/api/journal?limit=5", headers=H).json()
        assert isinstance(rows, list) and len(rows) <= 5
        assert all(r["fictional"] is True for r in rows)  # the demo market is fictional and labelled so
        assert "by_disposition" in c.get("/api/journal/summary", headers=H).json()
