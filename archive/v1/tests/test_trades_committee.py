"""Moved from tests/test_trades.py on v2 phase 1, slice 3: it needs the archived committee (committee_mode=active)."""
from optplat.events import EventCalendar
from test_committee import calm
from test_engine import build


def test_a_committee_entry_carries_its_reasoning_and_every_agents_vote():
    engine, manager, _, provider, _ = build(auto_entries=True, committee_mode="active")
    provider.set_snapshot(calm())
    engine.calendar = EventCalendar(earnings_source=lambda s: [])
    engine.run_cycle()
    from optplat.trades import build_trades

    out = build_trades(manager)
    assert len(out["trades"]) == 1
    t = out["trades"][0]
    assert t["entry_reason"] and t["entry_reason"]["strategy"].startswith("liquid-trend")
    assert t["committee"] and {v["agent"] for v in t["committee"]["verdicts"]} >= {"technical", "skeptic", "events", "execution"}
    assert 1 <= t["committee"]["quantity"] <= 10 and t["committee"]["reasons"]
