"""Day-only simulated trades still open after their flat time (board B-20261201-3, owner conversation 2026-12-02).

The short-term option lanes close by ``shortterm.FLAT_BY`` and the promoted lab lanes by ``lab_lanes.LIVE_FLAT_AT``, but
on IBKR data a close waits for a verified bid. On 2026-12-01 IBKR could not verify one, so short-term SPY 261210C735 and
META were carried overnight with only an ordinary lane error to show for it. This module names every such trade so
/api/errors raises it as an owner alert and the Mac's feed alarm sends it to the phone.

Display and alerting only: it changes no exit rule or flat time, closes nothing and never prices a trade.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from . import shortterm as st_mod
from .market_clock import CLOSE, EARLY_CLOSE, EARLY_CLOSES, NY

GRACE = timedelta(minutes=5)  # the lanes check every 2 minutes; give the flat-time close a few tries before alerting
KIND = "NOT_FLAT_AT_CLOSE"


def deadline(day: date, flat: time) -> datetime:
    """When a trade opened on ``day`` must be closed by, plus GRACE. On early-close days that is the close itself."""
    close = EARLY_CLOSE if day in EARLY_CLOSES.get(day.year, frozenset()) else CLOSE
    return datetime.combine(day, min(flat, close), NY) + GRACE


def _day_lanes(store: Any, fictional: bool) -> list[tuple[str, time]]:
    from .lab_lanes import LIVE_FLAT_AT, registry
    from .optionlanes import ALL_PARAMS

    lanes = [(p.lane, st_mod.FLAT_BY) for p in ALL_PARAMS if p.kind == "short"]
    lanes += [(lid, LIVE_FLAT_AT) for lid, e in sorted(registry(store).items()) if bool(e.get("fictional")) == bool(fictional)]
    return lanes


def not_flat(store: Any, fictional: bool, now: datetime) -> list[dict[str, Any]]:
    """Open trades in day-only lanes whose flat deadline has passed, oldest first."""
    out = []
    for lane, flat in _day_lanes(store, fictional):
        for t in store.lane_trades(lane, fictional, 2000):
            if t["closed_at"] is not None:
                continue
            opened = datetime.fromisoformat(t["opened_at"])
            due = deadline(opened.astimezone(NY).date(), flat)
            if now >= due:
                out.append({"lane": lane, "id": t["id"], "symbol": t["symbol"],
                            "contract": (t.get("open_payload") or {}).get("contract"),
                            "opened_at": t["opened_at"], "due": due.isoformat()})
    return sorted(out, key=lambda r: r["opened_at"])


def error_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The /api/errors items for ``not_flat`` rows: owner alerts, priority P1."""
    items = []
    for r in rows:
        due = datetime.fromisoformat(r["due"]).astimezone(NY)
        items.append({
            "error": f"{r['lane']}: {r['contract'] or r['symbol']} is still open after its flat time "
                     f"({(due - GRACE):%H:%M} New York, {due:%Y-%m-%d})",
            "kind": KIND, "symbol": r["symbol"], "who": "you", "priority": "P1", "alert": True, "repeats": None,
            "code": None, "at": r["opened_at"], "trade_id": r["id"],
            "cause": "A day-only lane should have closed this simulated trade by its flat time, but the close needs a bid "
                     "IBKR has verified and none came (or there was no quote), so it is carried past the close.",
            "fix": "Check that IB Gateway is connected and quotes are flowing. The lane keeps trying and records the close "
                   "as carried_over once IBKR verifies a bid; its result then includes overnight risk the lane's rules exclude.",
        })
    return items
