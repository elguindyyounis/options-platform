"""v2 phase 1, slice 3: the v1 committee (committee, debate, decider, journal outcomes) is archived.

What must hold without it: entries go strategy -> size cap -> risk as before, nothing pretends the committee still votes,
and a setting that relied on the committee's veto ("active") is refused, so it can never silently turn into "no veto".
"""
import json

import pytest

import optplat.__main__ as entry
from optplat.engine import EngineConfig
from test_dashboard import H, client  # noqa: F401 - pytest fixture
from test_engine import build

ARCHIVED_MODULES = ("committee", "debate", "decider", "journal")
ARCHIVED_ROUTES = ("/api/committee", "/api/decider/compare", "/api/journal/summary")


def test_the_committee_setting_defaults_off_accepts_old_shadow_and_refuses_active():
    assert EngineConfig().committee_mode == "off"
    assert EngineConfig.from_dict({"committee_mode": "shadow"}).committee_mode == "shadow"  # saved v1 settings still load
    with pytest.raises(ValueError, match="archived"):
        EngineConfig.from_dict({"committee_mode": "active"})


def test_saved_settings_that_relied_on_the_committee_veto_fall_back_to_safe_defaults():
    engine, manager, broker, *_ = build(auto_entries=True)
    saved = {**engine.config().to_dict(), "committee_mode": "active"}
    engine.store.set_state("engine_config", json.dumps(saved))
    assert engine.config().auto_entries is False  # fail closed: entries off, never "entries without the veto"
    engine.run_cycle()
    assert broker.get_positions() == []


def test_entries_still_go_through_the_size_cap_and_risk_and_no_committee_line_is_written():
    engine, manager, broker, *_ = build(auto_entries=True, committee_mode="shadow")
    report = engine.run_cycle()
    entry_item = report["entries"][0]
    assert entry_item["result"] == "FILLED" and "committee" not in entry_item
    kinds = {d["kind"] for d in manager.store.list_decisions()}
    assert "ENTRY" in kinds and not kinds & {"COMMITTEE", "DECIDER"}
    placed = [d for d in manager.store.list_decisions(kind="ENTRY") if d["disposition"] == "FILLED"]
    assert placed and "committee" not in placed[0]["payload"]


def test_the_environment_cannot_start_the_platform_with_an_active_committee(monkeypatch):
    monkeypatch.setenv("OPTPLAT_DB", ":memory:")
    monkeypatch.setenv("OPTPLAT_BROKER", "sim")
    monkeypatch.setenv("OPTPLAT_DATA", "demo")
    monkeypatch.setenv("OPTPLAT_API_TOKEN", "x" * 24)
    monkeypatch.setenv("OPTPLAT_COMMITTEE", "active")
    monkeypatch.setattr(entry, "create_app", lambda *a, **k: None)
    monkeypatch.setattr(entry.uvicorn, "run", lambda *a, **k: None)
    with pytest.raises(SystemExit) as stop:
        entry.main()
    assert "archived" in str(stop.value)


def test_archived_routes_are_gone_and_the_agents_page_still_loads(client):  # noqa: F811
    c, _ = client
    for path in ARCHIVED_ROUTES:
        assert c.get(path, headers=H).status_code == 404, path
    assert c.get("/api/journal?limit=5", headers=H).status_code == 200  # the decision journal itself stays
    js = c.get("/static/app.js").text
    assert 'api("/api/committee").catch(() => null)' in js and "The v1 committee was archived" in js
    html = c.get("/").text
    assert 'value="active"' not in html.split('id="cfg-committee"')[1].split("</select>")[0]
    for module in ARCHIVED_MODULES:
        with pytest.raises(ModuleNotFoundError):
            __import__(f"optplat.{module}")
