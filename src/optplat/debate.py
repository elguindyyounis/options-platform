"""Committee debate: advisors challenge each other, then the challenged answer (owner, 2026-11-28).

Each advisor still votes once on the same snapshot. Then fixed rules let one advisor's evidence challenge another's case,
and the challenged supporter either HOLDS (its confidence is at or above HOLD_BAR) or CONCEDES (its confidence is cut).
Deterministic: same verdicts in, same debate out. Nothing here is validated.

Authority is one-way: a debate only ever lowers a supporter's confidence, so it can stop or shrink a trade, never start or
grow one. It begins in SHADOW (both answers journalled, orders follow the vote before the debate) and switches itself
between shadow and active by the pre-registered rule in `review`, written 2026-11-28 before any outcome was seen. The owner
asked that the platform, not the owner, make that switch. Do not tune these numbers on outcomes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Optional

from .agents import OPPOSE, SUPPORT, Verdict

HOLD_BAR = 0.75        # a challenged supporter keeps its confidence only at or above this
CONCEDE_CUT = 0.5      # a concession halves the supporter's confidence
IV_RICH = 1.3          # implied vol this many times realized: the options are expensive
SPREAD_COSTLY = 5.0    # a bid/ask spread of this many percent eats much of the move
# Pre-registered switch (2026-11-28). A "changed" vote is one where the debate turned an entry into a rejection or cut its
# size. The debate was right there when the candidate then lost (return <= 0 at the committee's learning horizon).
MIN_CHANGED = 30       # changed votes with a matured outcome before any switch
PROMOTE_T = -2.0       # day-clustered t of the mean return of the trades the debate cut must be at or below this
MODE_KEY = "debate_mode"
SHADOW, ACTIVE = "shadow", "active"


@dataclass(frozen=True)
class Debate:
    verdicts: tuple[Verdict, ...]          # after the debate: same stances, some supporters' confidence cut
    exchanges: tuple[dict[str, Any], ...]


def _num(v: Optional[Verdict], key: str) -> Optional[float]:
    x = v.evidence.get(key) if v else None
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


def run(verdicts: tuple[Verdict, ...], weights: dict[str, float], start_weight: Any) -> Debate:
    by = {v.agent: v for v in verdicts}
    w = lambda v: weights.get(v.agent, start_weight(v.agent))  # noqa: E731
    supporters = sorted((v for v in verdicts if v.stance == SUPPORT), key=lambda v: -w(v) * v.confidence)
    if not supporters:
        return Debate(verdicts, ())
    lead = supporters[0]
    tech = by.get("technical")
    tech = tech if tech is not None and tech.stance == SUPPORT else lead
    challenges: list[tuple[str, Verdict, str, str]] = []  # challenger, target, rule, what it says
    sk = by.get("skeptic")
    need, sd = _num(sk, "breakeven_move_pct"), _num(sk, "one_sd_move_pct")
    if need is not None and sd is not None and need > sd:
        challenges.append(("skeptic", lead, "move_too_big", f"you need a {need:.1f}% move to break even; a typical move over the hold is {sd:.1f}%"))
    vol = by.get("volatility")
    r = _num(vol, "iv_to_rv")
    if r is not None and r >= IV_RICH:
        challenges.append(("volatility", tech, "options_expensive", f"implied vol is {r:.1f}x realized: this buys expensive options"))
    fl = by.get("flow")
    if fl is not None and fl.stance == OPPOSE:
        challenges.append(("flow", tech, "flow_against", fl.reasons[0] if fl.reasons else "flagged option money leans against this"))
    evn = by.get("events")
    if evn is not None and evn.stance == OPPOSE and not evn.hard_veto:
        challenges.append(("events", lead, "event_in_hold", evn.reasons[0] if evn.reasons else "a scheduled event falls inside the hold"))
    ex = by.get("execution")
    sp = _num(ex, "spread_pct")
    if sp is not None and sp >= SPREAD_COSTLY and not (ex and ex.veto):
        challenges.append(("execution", lead, "spread_costly", f"the spread alone costs {sp:.1f}% of the price"))
    now = dict(by)
    exchanges = []
    for who, target, rule, said in challenges:
        t = now[target.agent]
        before = t.confidence
        if before < target.confidence:
            answer, reply = "already_conceded", "I have already given ground on this trade."
        elif before >= HOLD_BAR:
            answer, reply = "hold", f"I hold: my case is strong ({before:.0%})" + (f": {t.reasons[0]}" if t.reasons else "") + "."
        else:
            now[t.agent] = replace(t, confidence=round(before * CONCEDE_CUT, 3))
            answer, reply = "concede", f"Fair point. I lower my confidence from {before:.0%} to {before * CONCEDE_CUT:.0%}."
        exchanges.append({"challenger": who, "target": t.agent, "rule": rule, "said": said, "answer": answer, "reply": reply,
                          "confidence_before": round(before, 3), "confidence_after": round(now[t.agent].confidence, 3)})
    return Debate(tuple(now[v.agent] for v in verdicts), tuple(exchanges))


def changed(d: dict[str, Any]) -> bool:
    deb = (d.get("payload") or {}).get("debate") or {}
    return bool(deb.get("changed"))


def review(matured: list[tuple[dict[str, Any], float]], mode: str) -> dict[str, Any]:
    """The pre-registered switch. `matured` is (decision, return %) newest first, from the committee's learning horizon.

    Promote shadow -> active when, over at least MIN_CHANGED changed votes, the trades the debate cut lost on average with a
    day-clustered t at or below PROMOTE_T, and both the older and the newer half lost on average. Demote active -> shadow
    when the newest MIN_CHANGED changed votes no longer lost on average."""
    cases = [(d, r) for d, r in matured if changed(d)]
    n = len(cases)
    out: dict[str, Any] = {"mode": mode, "changed_scored": n, "needed": MIN_CHANGED, "mean_return_pct": None, "t": None,
                           "halves_agree": None, "next_mode": mode}
    if n == 0:
        out["why"] = "no changed vote has an outcome yet"
        return out
    rets = [r for _, r in cases]
    mean = sum(rets) / n
    days: dict[str, float] = {}
    for d, r in cases:
        days[d["ts"][:10]] = days.get(d["ts"][:10], 0.0) + (r - mean)
    se = math.sqrt(sum(x * x for x in days.values())) / n
    t = mean / se if se > 0 else None
    newer, older = rets[: n // 2], rets[n // 2:]
    halves = bool(newer) and bool(older) and sum(newer) / len(newer) < 0 and sum(older) / len(older) < 0
    out.update(mean_return_pct=round(mean, 2), t=None if t is None else round(t, 2), halves_agree=halves)
    if mode == SHADOW:
        ok = n >= MIN_CHANGED and t is not None and t <= PROMOTE_T and halves
        out["next_mode"] = ACTIVE if ok else SHADOW
        out["why"] = ("the trades the debate cut lost on average, steadily: the debate now acts" if ok else
                      f"{n} of {MIN_CHANGED} changed votes scored" if n < MIN_CHANGED else "the cut trades did not lose clearly enough yet")
    else:
        recent = rets[:MIN_CHANGED]
        bad = len(recent) >= MIN_CHANGED and sum(recent) / len(recent) >= 0
        out["next_mode"] = SHADOW if bad else ACTIVE
        out["why"] = "the newest cut trades no longer lost on average: back to shadow" if bad else "still earning its place"
    return out


def switch(store: Any, matured: list[tuple[dict[str, Any], float]], fictional: bool, now: datetime) -> dict[str, Any]:
    key = MODE_KEY + (":fictional" if fictional else "")
    mode = store.get_state(key, SHADOW) or SHADOW
    rv = review(matured, mode)
    if rv["next_mode"] != mode:
        store.set_state(key, rv["next_mode"])
        store.set_state(key + ":changed_at", now.isoformat())
    rv["mode"] = rv["next_mode"]
    rv["changed_at"] = store.get_state(key + ":changed_at", "") or None
    return rv


def mode_of(store: Any, fictional: bool) -> str:
    return store.get_state(MODE_KEY + (":fictional" if fictional else ""), SHADOW) or SHADOW
