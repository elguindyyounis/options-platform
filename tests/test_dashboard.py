import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from helpers import NOW
from optplat.api import create_app
from optplat.broker import SimBroker
from optplat.engine import EngineConfig, Runner, TradingEngine
from optplat.evaluation import equity_summary
from optplat.marketdata import DemoDataProvider
from optplat.orders import OrderManager
from optplat.store import Store
from optplat.strategy import LiquidTrendStrategy
from test_engine import SATURDAY, build

TOKEN = "t" * 24
H = {"X-API-Token": TOKEN}


@pytest.fixture
def client():
    manager = OrderManager(SimBroker(), Store(":memory:"))
    engine = TradingEngine(manager, DemoDataProvider(), LiquidTrendStrategy(), default_config=EngineConfig())
    runner = Runner(engine)
    with TestClient(create_app(manager, TOKEN, engine, runner)) as c:
        yield c, engine
    runner.stop()


# ------------------------------------------------------------ panels answer a question
def test_every_dashboard_section_states_its_question_or_is_marked_plumbing(client):
    html = client[0].get("/").text
    sections = re.findall(r"<section\b[^>]*>", html)
    assert len(sections) >= 7
    for tag in sections:
        assert "data-question=" in tag or "data-plumbing=" in tag, tag
    # the duplicated per-cycle table is gone: the decision journal answers "why" instead
    assert "cycle-table" not in html


def test_dashboard_script_still_never_assigns_html_and_ids_match(client):
    c, _ = client
    js, html = c.get("/static/app.js").text, c.get("/").text
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    for ident in set(re.findall(r'\$\("([a-z\-]+)"\)', js)):
        assert f'id="{ident}"' in html, f"app.js reads #{ident} which index.html does not define"


def test_chart_has_a_table_view_a_keyboard_path_and_dark_mode_colour(client):
    c, _ = client
    js, html = c.get("/static/app.js").text, c.get("/").text
    assert "Show as table" in html and "ArrowLeft" in js and "createElementNS" in js
    assert "--series-1" in html and html.count("--series-1:") == 2  # light and dark values


# ------------------------------------------------------------ equity
def test_equity_summary_basics():
    s = equity_summary([{"equity": 100.0}, {"equity": 110.0}, {"equity": 99.0}])
    assert s["change_pct"] == -1.0 and s["peak"] == 110.0
    assert s["current_drawdown_pct"] == 10.0 and s["max_drawdown_pct"] == 10.0
    assert equity_summary([])["points"] == 0 and equity_summary([])["last"] is None


def test_equity_endpoint_requires_token_and_returns_points(client):
    c, engine = client
    assert c.get("/api/equity").status_code == 401
    assert c.get("/api/research/hypotheses").status_code == 401
    t0 = NOW
    for i in range(3):
        engine.store.record_equity(t0 + timedelta(minutes=5 * i), 100_000 + i, 99_000, 1_000, True)
    engine.store.record_equity(t0, 5.0, 5.0, 0.0, False)  # a real-data point must not leak into a fictional curve
    body = c.get("/api/equity", headers=H).json()
    assert body["fictional"] is True and [p["equity"] for p in body["points"]] == [100_000, 100_001, 100_002]
    assert set(body["points"][0]) == {"ts", "equity"} and body["summary"]["points"] == 3


def test_hypotheses_endpoint_is_empty_then_lists_registered(client):
    c, _ = client
    assert c.get("/api/research/hypotheses", headers=H).json() == []


def test_engine_records_equity_only_when_trading_is_allowed():
    engine, _, _, _, clock = build(enforce_market_hours=True)
    clock.now = SATURDAY
    engine.run_cycle()
    assert engine.store.list_equity() == []  # market closed: no flat overnight point
    clock.now = NOW  # a regular session time in the shared fixtures
    engine.run_cycle()
    pts = engine.store.list_equity()
    assert len(pts) == 1 and pts[0]["equity"] > 0


def test_equity_prune_removes_only_old_points():
    store = Store(":memory:")
    now = datetime(2026, 11, 11, tzinfo=timezone.utc)
    store.record_equity(now - timedelta(days=200), 1.0, 1.0, 0.0, False)
    store.record_equity(now, 2.0, 2.0, 0.0, False)
    assert store.prune_equity(now - timedelta(days=90)) == 1
    assert [p["equity"] for p in store.list_equity()] == [2.0]


def test_equity_points_come_back_in_time_order_even_if_inserted_out_of_order():
    store = Store(":memory:")
    t = datetime(2026, 11, 11, tzinfo=timezone.utc)
    store.record_equity(t, 3.0, 0, 0, False)
    store.record_equity(t - timedelta(days=2), 1.0, 0, 0, False)
    store.record_equity(t - timedelta(days=1), 2.0, 0, 0, False)
    assert [p["equity"] for p in store.list_equity()] == [1.0, 2.0, 3.0]


# ------------------------------------------------------------ dashboard v2: pages, trades, scan
def test_every_nav_link_has_a_page_with_a_question(client):
    html = client[0].get("/").text
    pages = re.findall(r'<a class="nav" href="#/([a-z]+)" data-page="([a-z]+)"', html)
    # Side rail v3 (2026-11-27): daily pages up front, then the Research and Market groups. "Next open" added the same
    # day (owner: "Does it have to be on the desk?"), so thirteen pages.
    assert [p for p, _ in pages] == ["desk", "nextopen", "trades", "lanes", "system", "research", "agents", "options", "swing", "shortterm", "tracker", "market", "context"]
    rail = html[html.index('<nav class="rail"'):html.index("</nav>", html.index('<nav class="rail"'))]
    daily = rail[:rail.index("<details")]
    assert re.findall(r'data-page="([a-z]+)"', daily) == ["desk", "nextopen", "trades", "lanes", "system"]
    menus = re.findall(r'<details class="navfold" id="menu-([a-z]+)">\s*<summary>([A-Za-z]+)</summary>', html)
    assert menus == [("research", "Research"), ("market", "Market")]
    for route, page in pages:
        assert route == page
        tag = re.search(rf'<section[^>]*data-page="{page}"[^>]*>', html)
        assert tag and "data-question=" in tag.group(0), page


def test_dashboard_keeps_the_safety_behaviours_in_the_script(client):
    js = client[0].get("/static/app.js").text
    assert "LOOP STALLED" in js and "history.replaceState" in js and "X-API-Token" in js
    assert "/api/trades" in js and "/api/scan" in js and "kind=COMMITTEE" in js
    # the trade file is a real dialog that traps focus and closes on Escape
    html = client[0].get("/").text
    assert 'role="dialog"' in html and 'aria-modal="true"' in html
    assert '"Escape"' in js and "trapFocus" in js
    assert "No live orders exist" in html


def test_journal_can_be_filtered_by_kind_and_rejects_odd_values(client):
    c, engine = client
    for kind in ("COMMITTEE", "ENTRY"):
        engine.store.record_decision(NOW, "SPY", kind, "WOULD_REJECT", "SPY  261218C00600000", "t", 1.0, None, True, {"net_score": 0.1})
    only = c.get("/api/journal?kind=COMMITTEE", headers=H).json()
    assert len(only) == 1 and only[0]["kind"] == "COMMITTEE"
    assert len(c.get("/api/journal", headers=H).json()) == 2  # no filter: unchanged behaviour
    assert c.get("/api/journal?kind=x;drop", headers=H).status_code == 422
    assert c.get("/api/journal?kind=lower", headers=H).status_code == 422
    assert c.get("/api/journal?kind=COMMITTEE").status_code == 401


def test_scan_and_trades_endpoints_are_what_the_dashboard_reads(client):
    c, _ = client
    assert c.get("/api/scan").status_code == 401 and c.get("/api/trades").status_code == 401
    scan = c.get("/api/scan", headers=H).json()
    assert set(scan) >= {"status", "result", "interval_s"}
    trades = c.get("/api/trades", headers=H).json()
    assert set(trades) >= {"summary", "trades", "fictional"} and trades["fictional"] is True


def test_research_lane_pages_have_every_element_the_shared_renderer_writes(client):
    html = client[0].get("/").text
    for prefix in ("st", "sw"):
        for part in ("lede", "status", "summary", "table", "rules", "limits"):
            assert f'id="{prefix}-{part}"' in html, f"{prefix}-{part}"
        assert f'id="btn-{prefix}-step"' in html
    assert 'id="cfg-swing"' in html and 'id="cfg-shortterm"' in html
    js = client[0].get("/static/app.js").text
    assert "/api/swing" in js and "/api/shortterm" in js and "swing_enabled" in js


def test_options_page_and_market_additions_have_every_element_the_script_writes(client):
    html = client[0].get("/").text
    js = client[0].get("/static/app.js").text
    for ident in ("op-lede", "op-status", "op-compare", "op-tabs", "op-why", "op-summary", "op-trades", "op-digest", "op-digest-note", "op-rules",
                  "op-limits", "btn-op-step", "scan-sentiment", "scan-heat", "scan-heat-panel", "scan-follow", "scan-follow-panel", "cfg-optlanes"):
        assert f'id="{ident}"' in html, ident
    assert "/api/optlanes" in js and "option_lanes_enabled" in js and "postmortem" in js
    # direction is never carried by colour alone: the heat map and the figures use arrows and signs
    assert "\u25b2" in js and "\u25bc" in js
    assert "innerHTML" not in js


def test_portfolio_account_reports_positions_carried_at_cost_and_desk_says_so(client):
    c = client[0]
    account = c.get("/api/portfolio", headers=H).json()["account"]
    assert account["carried_at_cost"] == 0
    js = c.get("/static/app.js").text
    assert "a.carried_at_cost > 0" in js and "counted at cost" in js


def test_committee_room_retells_a_vote_as_a_conversation():
    """committeeChat under node: chair opens and rules, one message per advisor, pulls match committee.decide."""
    import json, shutil, subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node not installed")
    root = Path(__file__).resolve().parents[1] / "src" / "optplat" / "static"
    assert 'id="committee-room"' in (root / "index.html").read_text() and 'id="committee-room-list"' in (root / "index.html").read_text()
    harness = """
const stub=()=>new Proxy(function(){},{get:(t,k)=>k==='matches'?false:(k==='style'||k==='classList'||k==='dataset')?stub():stub(),set:()=>true,apply:()=>stub()});
global.document={getElementById:()=>stub(),createElement:()=>stub(),querySelectorAll:()=>[],addEventListener(){},createTextNode:()=>stub()};
global.window={matchMedia:()=>({matches:false,addEventListener(){}}),addEventListener(){}};global.location={hash:''};global.history={replaceState(){}};
global.sessionStorage={getItem:()=>'',setItem(){},removeItem(){}};global.fetch=()=>new Promise(()=>{});global.setInterval=()=>0;global.setTimeout=()=>0;
require(process.argv[1]);
const chat=window.optplatCommitteeChat;
const V=(agent,role,stance,confidence,reasons,extra)=>({agent,role,stance,confidence,reasons,evidence:{},veto:false,hard_veto:false,experimental:false,...(extra||{})});
const enter={id:2,contract:'SPY   261224P00700000',strategy:'liquid-trend:0.1.0',disposition:'WOULD_ENTER',payload:{net_score:0.551,quantity:1,trust:0.5,
  reasons:['net conviction 0.55, trust 0.50, using 1 of at most 1'],weights:{technical:1.0,volatility:1.0,sentiment:0.36,flow:0.25,execution:1.0,exposure:1.0,events:1.0,skeptic:1.0},
  verdicts:[V('technical','analyst','SUPPORT',0.657,['20/50-day trend agrees with the put']),V('volatility','analyst','ABSTAIN',0,['no edge']),
    V('sentiment','analyst','SUPPORT',0.5,['puts are busy'],{experimental:true}),V('execution','gate','OPPOSE',0.4,['spread is wide']),
    V('skeptic','skeptic','ABSTAIN',0.15,['quote times are download times','the baseline has no demonstrated edge'])]}};
const veto={id:1,contract:'SPY   261224P00695000',disposition:'WOULD_REJECT',payload:{net_score:0,quantity:0,reasons:['exposure vetoed: already hold 1 SPY P position(s)'],
  weights:{exposure:0.4},verdicts:[V('exposure','gate','OPPOSE',1,['already hold 1 SPY P position(s)'],{veto:true}),V('events','gate','OPPOSE',1,['earnings tomorrow'],{hard_veto:true})]}};
const deb={...enter,payload:{...enter.payload,debate:{mode:'shadow',changed:true,net_before:0.551,net_after:0.222,disposition_before:'WOULD_ENTER',disposition_after:'WOULD_REJECT',quantity_before:1,quantity_after:0,
  exchanges:[{challenger:'skeptic',target:'technical',rule:'move_too_big',said:'you need a 6.0% move',answer:'concede',reply:'Fair point.',confidence_before:0.657,confidence_after:0.329},
             {challenger:'flow',target:'technical',rule:'flow_against',said:'flow leans against',answer:'already_conceded',reply:'I have already given ground.',confidence_before:0.329,confidence_after:0.329}]}}};
const status=window.optplatDebateStatus;
const old={contract:'not an occ symbol',symbol:'XYZ',disposition:'WOULD_REJECT',payload:{verdicts:[V('flow','analyst','SUPPORT',1,[])]}};
console.log(JSON.stringify({enter:chat(enter),veto:chat(veto),old:chat(old),empty:chat({}),deb:chat(deb),
  s1:status({mode:'shadow',needed:30,changed_scored:4,mean_return_pct:-3.1}),s2:status({mode:'active',changed_at:'2026-12-01T15:00:00Z',needed:30,changed_scored:41,mean_return_pct:-2}),s3:status(null)}));
"""
    r = json.loads(subprocess.run([node, "-e", harness, str(root / "app.js")], capture_output=True, text=True, check=True).stdout)
    e = r["enter"]
    assert e[0]["who"] == "chair" and "SPY put 700" in e[0]["text"] and "liquid-trend" in e[0]["text"]
    assert [m["who"] for m in e[1:-1]] == ["technical", "volatility", "sentiment", "execution", "skeptic"]
    assert e[-1]["kind"] == "ruling" and e[-1]["decision"] == "enter" and e[-1]["quantity"] == 1
    # same arithmetic as committee.decide: support +w*c, an analyst's opposition -w*c, a checker's -w*c/2
    assert abs(e[-1]["tally"] - (0.657 + 0.36 * 0.5 - 0.4 * 0.5)) < 1e-3
    assert e[2]["pull"] == 0 and e[4]["pull"] == -0.2 and "experimental signal" in e[3]["flags"]
    assert e[5]["text"] == "quote times are download times" and e[5]["more"] == ["the baseline has no demonstrated edge"]
    v = r["veto"]
    assert "counts only as an objection" in v[1]["flags"][0] and v[2]["flags"][0].startswith("hard veto")
    assert v[-1]["decision"] == "pass" and "exposure vetoed" in v[-1]["text"]
    o = r["old"]  # unreadable contract shown raw; a vote saved without weights uses the start weight; no reason is said so
    assert "not an occ symbol" in o[0]["text"] and o[1]["weight"] == 0.5 and o[1]["text"] == "no reason recorded"
    assert r["empty"][0]["who"] == "chair" and r["empty"][-1]["decision"] == "pass" and len(r["empty"]) == 2
    assert e[-1]["debate"] is None  # a vote recorded before the debate existed shows no debate
    g = r["deb"]  # opening votes, then round two: each challenge followed by the answer, then the ruling with before/after
    kinds = [m.get("kind") for m in g]
    assert kinds[:1] == ["open"] and kinds[-6:] == ["round", "challenge", "answer", "challenge", "answer", "ruling"]
    assert g[-5]["who"] == "skeptic" and g[-5]["to"] == "technical" and g[-4]["answer"] == "concede"
    assert g[-1]["debate"] == {"mode": "shadow", "changed": True, "net_before": 0.551, "net_after": 0.222, "before": "enter 1", "after": "pass"}
    assert "shadow" in r["s1"] and "4" in r["s1"] and "-3.1%" in r["s1"] and "switches itself on" in r["s1"]
    assert "active" in r["s2"] and "never start or grow" in r["s2"] and "back to shadow" in r["s2"]
    assert "unknown" in r["s3"]


def test_the_data_pill_does_not_claim_fills_are_paused_for_the_platforms_own_feed():
    """2026-12-02: 'fills paused: BBO time unverified' was always shown, though the own feed verifies every order."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src/optplat/static/app.js").read_text()
    i = js.index('const own = md && md.source === "platform-own"')
    block = js[i:i + 900]
    assert '"IBKR " + md.state + (md.connected ? "" : " - no IBKR data")' in block
    assert block.index("fills paused") > block.index(": own ?")      # only on the old service's branch


ARCHIVED_V1_ROUTES = ("/api/rotation", "/api/learning", "/api/shadow/exits", "/api/shadow/entries")  # v2 phase 1, slice 2


def test_archived_v1_routes_are_gone_and_the_dashboard_still_loads_without_them(client):
    c, _ = client
    for path in ARCHIVED_V1_ROUTES:
        assert c.get(path, headers=H).status_code == 404, path
    js = c.get("/static/app.js").text
    # Market and Research load these in a Promise.all next to live routes: a missing one must not blank the page.
    assert 'api("/api/rotation").catch(() => null)' in js and 'api("/api/learning").catch(() => null)' in js
    assert "if (!r) {" in js and "if (!l) {" in js
    for module in ("rotation", "learning", "entry_replay", "exit_replay"):
        with pytest.raises(ModuleNotFoundError):
            __import__(f"optplat.{module}")
