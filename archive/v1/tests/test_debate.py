import random
from datetime import datetime, timedelta, timezone

from optplat import committee as cmt
from optplat import debate as dbt
from optplat.agents import ABSTAIN, ANALYST, GATE, OPPOSE, SKEPTIC, SUPPORT, Verdict
from optplat.store import Store
from test_committee import ctx


def V(agent, role, stance, conf, ev=None, **kw):
    return Verdict(agent, role, stance, conf, (f"{agent} says so",), ev or {}, **kw)


def panel(tech=0.6, need=6.0, sd=4.0, iv=1.0, flow=ABSTAIN, spread=1.0, evn=ABSTAIN):
    return (V("technical", ANALYST, SUPPORT, tech), V("volatility", ANALYST, ABSTAIN, 0.0, {"iv_to_rv": iv}),
            V("sentiment", ANALYST, ABSTAIN, 0.0), V("flow", ANALYST, flow, 0.4 if flow == OPPOSE else 0.0),
            V("execution", GATE, ABSTAIN, 0.0, {"spread_pct": spread}), V("exposure", GATE, ABSTAIN, 0.0),
            V("events", GATE, evn, 0.5 if evn == OPPOSE else 0.0), V("skeptic", SKEPTIC, ABSTAIN, 0.15, {"breakeven_move_pct": need, "one_sd_move_pct": sd}))


def test_a_weak_supporter_concedes_and_a_strong_one_holds():
    d = dbt.run(panel(tech=0.6), {}, cmt.start_weight)
    (x,) = d.exchanges
    assert (x["challenger"], x["target"], x["rule"], x["answer"]) == ("skeptic", "technical", "move_too_big", "concede")
    assert d.verdicts[0].confidence == 0.3 and d.verdicts[0].stance == SUPPORT
    strong = dbt.run(panel(tech=0.8), {}, cmt.start_weight)
    assert strong.exchanges[0]["answer"] == "hold" and strong.verdicts[0].confidence == 0.8


def test_no_challenge_rule_fires_on_a_clean_case_and_a_second_challenge_does_not_cut_twice():
    assert dbt.run(panel(need=3.0, sd=4.0), {}, cmt.start_weight).exchanges == ()
    d = dbt.run(panel(iv=1.6, flow=OPPOSE, spread=8.0), {}, cmt.start_weight)
    assert [x["challenger"] for x in d.exchanges] == ["skeptic", "volatility", "flow", "execution"]
    assert [x["answer"] for x in d.exchanges] == ["concede", "already_conceded", "already_conceded", "already_conceded"]
    assert d.verdicts[0].confidence == 0.3


def test_the_debate_never_starts_or_grows_a_trade():
    rng = random.Random(7)
    for _ in range(400):
        vs = tuple(V(a, r, rng.choice([SUPPORT, OPPOSE, ABSTAIN]), round(rng.random(), 2),
                     {"breakeven_move_pct": rng.uniform(1, 9), "one_sd_move_pct": rng.uniform(1, 9), "iv_to_rv": rng.uniform(0.7, 2),
                      "spread_pct": rng.uniform(0, 12)})
                   for a, r in [("technical", ANALYST), ("volatility", ANALYST), ("sentiment", ANALYST), ("flow", ANALYST),
                                ("execution", GATE), ("exposure", GATE), ("events", GATE), ("skeptic", SKEPTIC)])
        w = {v.agent: rng.uniform(0.25, 2.0) for v in vs}
        c = ctx()
        before = cmt._rule(c, vs, w, 0.8)
        after = cmt._rule(c, dbt.run(vs, w, cmt.start_weight).verdicts, w, 0.8)
        assert after.net_score <= before.net_score + 1e-9
        assert after.quantity <= before.quantity
        assert not (before.disposition == cmt.REJECT and after.disposition == cmt.ENTER)


def test_shadow_keeps_the_vote_before_the_debate_and_active_uses_the_one_after():
    c = ctx()
    sh = cmt.decide(c, {}, 1.0)
    ac = cmt.decide(c, {}, 1.0, dbt.ACTIVE)
    assert sh.debate["mode"] == dbt.SHADOW and ac.debate["mode"] == dbt.ACTIVE
    assert (sh.disposition, sh.quantity) == (sh.debate["disposition_before"], sh.debate["quantity_before"])
    assert (ac.disposition, ac.quantity) == (ac.debate["disposition_after"], ac.debate["quantity_after"])
    assert "debate" in sh.to_payload({}, 1.0) and sh.verdicts == ac.verdicts  # agents are scored on what they first said


def cases(rets, start=datetime(2026, 12, 1, tzinfo=timezone.utc)):
    return [({"ts": (start - timedelta(days=i)).isoformat(), "payload": {"debate": {"changed": True}}}, r) for i, r in enumerate(rets)]


def test_the_switch_is_pre_registered_and_works_both_ways():
    assert dbt.review([], dbt.SHADOW)["next_mode"] == dbt.SHADOW
    few = dbt.review(cases([-5.0] * 29), dbt.SHADOW)
    assert few["next_mode"] == dbt.SHADOW and "29 of 30" in few["why"]
    lost = [-6.0 + (i % 5) for i in range(30)]          # cut trades lost steadily
    rv = dbt.review(cases(lost), dbt.SHADOW)
    assert rv["next_mode"] == dbt.ACTIVE and rv["t"] <= dbt.PROMOTE_T and rv["halves_agree"]
    mixed = [-9.0] * 15 + [3.0] * 15                      # only the newer half lost: not steady
    assert dbt.review(cases(mixed), dbt.SHADOW)["next_mode"] == dbt.SHADOW
    unchanged = [({"ts": "2026-12-01", "payload": {"debate": {"changed": False}}}, -50.0)] * 40
    assert dbt.review(unchanged, dbt.SHADOW)["changed_scored"] == 0
    assert dbt.review(cases([2.0] * 30), dbt.ACTIVE)["next_mode"] == dbt.SHADOW
    assert dbt.review(cases(lost), dbt.ACTIVE)["next_mode"] == dbt.ACTIVE


def test_the_switch_is_stored_and_read_back_per_data_kind():
    s = Store(":memory:")
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    assert dbt.mode_of(s, False) == dbt.SHADOW
    rv = dbt.switch(s, cases([-6.0 + (i % 5) for i in range(30)]), False, now)
    assert rv["mode"] == dbt.ACTIVE and dbt.mode_of(s, False) == dbt.ACTIVE and dbt.mode_of(s, True) == dbt.SHADOW
    assert rv["changed_at"] == now.isoformat()
