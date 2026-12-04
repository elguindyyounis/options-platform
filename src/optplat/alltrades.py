"""One list of every simulated trade the platform has taken, whichever account or research lane took it.

The long-term options account, the five options lanes, the 10x challenge, the swing share lane and the short-term
share lane each keep their own ledger. This puts them in one shape so the Trades page can filter by lane and by
instrument (options or shares) and sort across all of them. It only reads; nothing here places or changes a trade.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from .contracts import contract_label, parse_occ

MAX_PER_SOURCE = 300


def _seconds(a: Optional[str], b: Optional[str]) -> Optional[int]:
    if not a or not b:
        return None
    try:
        return int((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds())
    except ValueError:
        return None


def _main_rows(manager: Any) -> list[dict[str, Any]]:
    from .trades import build_trades

    rows = []
    for t in build_trades(manager, MAX_PER_SOURCE)["trades"]:
        label = contract_label(t["symbol"], t["right"], t["strike"], t["expiry"])
        rows.append({
            "key": "main:" + t["id"], "id": t["id"], "source": "main", "source_label": "Options account", "horizon": "Long-term",
            "instrument": "options", "symbol": t["symbol"], "label": label, "right": t["right"], "strike": t["strike"], "expiry": t["expiry"],
            "quantity": t["quantity"], "entry_price": t["entry_price"], "exit_price": t["exit_price"], "mark": t["mark"],
            "pnl": t["pnl"], "pnl_pct": t["pnl_pct"], "status": t["status"], "opened_at": t["entry_time"], "closed_at": t["exit_time"],
            "held_seconds": t["held_seconds"], "exit_reason": t["exit_reason"], "has_file": True, "detail": None,
        })
    return rows


def _lane_rows(rep: dict[str, Any], source: str, source_label: str, horizon: str, instrument: str) -> list[dict[str, Any]]:
    rows = []
    for t in rep["trades"][:MAX_PER_SOURCE]:
        closed = t["status"] == "CLOSED"
        info = parse_occ(t.get("contract")) if instrument == "options" else None
        why = t.get("why_entered") or {}
        if instrument == "options":
            right = (info or {}).get("right") or why.get("right")
            strike = (info or {}).get("strike", why.get("strike"))
            expiry = (info or {}).get("expiry") or why.get("expiry")
            label = contract_label(t["symbol"], right, strike, expiry) if right and strike is not None and expiry else (t.get("contract") or t["symbol"])
        else:
            right = strike = expiry = None
            label = t["symbol"]
        rows.append({
            "key": f"{source}:{t['id']}", "id": str(t["id"]), "source": source, "source_label": source_label, "horizon": horizon,
            "instrument": instrument, "symbol": t["symbol"], "label": label, "right": right, "strike": strike, "expiry": expiry,
            "quantity": t["quantity"], "entry_price": t["entry_price"], "exit_price": t["exit_price"],
            "mark": None if closed else t.get("mark_bid"),
            "pnl": t["pnl"] if closed else t.get("unrealized_pnl"),
            "pnl_pct": t["pnl_pct"] if closed else t.get("unrealized_pnl_pct"),
            "status": t["status"], "opened_at": t["opened_at"], "closed_at": t["closed_at"],
            "held_seconds": _seconds(t["opened_at"], t["closed_at"]), "exit_reason": t.get("close_reason"),
            "exit_text": t.get("close_text"), "has_file": False, "detail": t,
        })
    return rows


LAB_EXIT_TEXT = {
    "setup_stop": "The lab setup's own stop on the underlying was hit.",
    "setup_target": "The lab setup's own target on the underlying was hit.",
    "setup_trail": "The lab setup's trailing stop on the underlying was hit.",
    "setup_time": "The lab setup's time limit passed.",
}


def _lab_rows(store: Any, fictional: bool, now: datetime) -> list[dict[str, Any]]:
    """The promoted lab lanes' trades. Found 2026-12-04 (72-hour watchdog): they were left out, so the Trades page, the
    lane totals and the 72-hour window P&L missed the open lab puts. Same ledger shape as the other option lanes."""
    from .lab_lanes import registry
    from .optionlanes import EXIT_TEXT, LIMITATIONS
    from .shortterm import lane_report

    rows: list[dict[str, Any]] = []
    for lid, entry in sorted(registry(store).items()):
        if bool(entry.get("fictional")) != bool(fictional):
            continue
        rep = lane_report(store, lid, fictional, now, rules=(), limitations=LIMITATIONS, symbols=entry.get("symbols") or (),
                          exit_text={**EXIT_TEXT, **LAB_EXIT_TEXT})
        label = f"Lab: {entry.get('setup', lid)} {entry.get('direction', '')}".strip()
        rows += _lane_rows(rep, lid, label, "Intraday lab", "options")
    return rows

def lane_capital(manager: Any, option_lanes: Any) -> dict[str, dict[str, Any]]:
    """The capital each book works with, so a result can be read against it (owner, 2026-11-28: "not being able to see the
    starting capital is kind of weird"). Display only; nothing here sizes a trade.

    Only the options account, the 10x challenge and the $1,000 account have a balance. Every other lane spends a fixed amount per trade with a
    cap on open trades, so the capital it needs is the most it can have at risk at once: per-trade size × most open. Each
    entry says which of the two it is, because they are not the same thing."""
    from . import challenge as ch_mod
    from . import shortterm as st_mod
    from . import small_account as sa_mod
    from . import swing as sw_mod
    from .optionlanes import ALL_PARAMS

    out: dict[str, dict[str, Any]] = {}
    start = getattr(getattr(manager, "broker", None), "starting_cash", None)
    if start:
        out["main"] = {"amount": float(start), "basis": "balance", "text": f"${start:,.0f} paper account balance at its start"}
    out["challenge-10x"] = {"amount": ch_mod.START_EQUITY, "basis": "balance",
                            "text": f"${ch_mod.START_EQUITY:,.0f} per attempt; a new attempt starts after the goal or ruin"}
    out[sa_mod.LANE] = {"amount": sa_mod.START_EQUITY, "basis": "balance",
                        "text": f"${sa_mod.START_EQUITY:,.0f} balance, never restarted: the size the platform would start live with"}
    for p in ALL_PARAMS:
        out[p.lane] = {"amount": float(p.budget_usd * p.max_open), "basis": "most at risk",
                       "text": f"${p.budget_usd:,.0f} per trade × up to {p.max_open} open: the most it can have at risk at once"}
    for mod in (sw_mod, st_mod):
        out[mod.LANE] = {"amount": float(mod.NOTIONAL_USD * mod.MAX_OPEN), "basis": "most at risk",
                         "text": f"${mod.NOTIONAL_USD:,.0f} per trade × up to {mod.MAX_OPEN} open: the most it can have invested at once"}
    if option_lanes is not None and getattr(option_lanes, "challenge", None) is None:
        out.pop("challenge-10x", None)
    if option_lanes is not None and getattr(option_lanes, "small", None) is None:
        out.pop(sa_mod.LANE, None)
    return out


def build_all(manager: Any, store: Any, fictional: bool, now: datetime, option_lanes: Any) -> dict[str, Any]:
    from . import swing as sw_mod
    from . import shortterm as st_mod

    rows = _main_rows(manager)
    ops = option_lanes.reports(now)
    horizon = {"short": "Short-term", "swing": "Swing", "flow": "Flow"}
    for lane in ops["lanes"]:
        rows += _lane_rows(lane, lane["lane"], lane["label"], horizon.get(lane["kind"], "Lane"), "options")
    rows += _lane_rows(option_lanes.challenge.report(now), "challenge-10x", "10x challenge", "Challenge", "options")
    if getattr(option_lanes, "small", None) is not None:
        from .small_account import LANE as SMALL_LANE

        rows += _lane_rows(option_lanes.small.report(now), SMALL_LANE, "$1,000 account", "Short-term", "options")
    rows += _lab_rows(store, fictional, now)
    rows += _lane_rows(sw_mod.build_report(store, fictional, now), sw_mod.LANE, "Swing, shares", "Swing", "shares")
    rows += _lane_rows(st_mod.build_report(store, fictional, now), st_mod.LANE, "Short-term, shares", "Short-term", "shares")
    rows.sort(key=lambda r: r["opened_at"] or "", reverse=True)

    def summarise(sel: list[dict[str, Any]]) -> dict[str, Any]:
        done = [r for r in sel if r["status"] == "CLOSED" and r["pnl"] is not None]
        wins = [r for r in done if r["pnl"] > 0]
        return {"total": len(sel), "open": sum(1 for r in sel if r["status"] != "CLOSED"), "closed": len(done), "wins": len(wins),
                "win_rate_pct": round(len(wins) / len(done) * 100, 1) if done else None,
                "realized_pnl": round(sum(r["pnl"] for r in done), 2),
                "open_pnl": round(sum(r["pnl"] or 0.0 for r in sel if r["status"] != "CLOSED"), 2),
                # An open trade with no usable bid adds 0 to open_pnl; say so instead of letting the sum look complete.
                "open_unmarked": sum(1 for r in sel if r["status"] != "CLOSED" and r["pnl"] is None),
                "open_complete": all(r["pnl"] is not None for r in sel if r["status"] != "CLOSED")}

    sources: dict[str, dict[str, Any]] = {}
    for r in rows:
        sources.setdefault(r["source"], {"source": r["source"], "label": r["source_label"], "instrument": r["instrument"]})
    from .lane_control import paused as lane_paused
    from .lane_hypotheses import ALL_REGISTERED  # display only: which lane has a pre-registered test, and since when
    registered = {h.lane: {"id": h.hid, "first_day": h.first_day.isoformat(), "sample": h.sample} for h in ALL_REGISTERED}
    capital = lane_capital(manager, option_lanes)
    for s in sources.values():
        s.update(summarise([r for r in rows if r["source"] == s["source"]]))
        s["hypothesis"] = registered.get(s["source"])
        s["paused"] = lane_paused(s["source"])  # owner pause: no new trades, open ones keep their exits
        s["capital"] = capital.get(s["source"])
        cap = (s["capital"] or {}).get("amount")
        s["return_pct"] = round(s["realized_pnl"] / cap * 100, 2) if cap else None
    return {
        "fictional": fictional, "as_of": now.isoformat(), "trades": rows,
        "summary": {"all": summarise(rows), "options": summarise([r for r in rows if r["instrument"] == "options"]),
                    "shares": summarise([r for r in rows if r["instrument"] == "shares"])},
        "sources": list(sources.values()),
        "caveat": "Simulated fills. Lane and challenge trades are research experiments kept apart from the options account. "
                  "Small samples, and especially fictional data, prove nothing.",
    }
