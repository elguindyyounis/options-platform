"""Alarm when a whole US session passes without a trade (owner request, 2026-11-30: "when a whole day goes without a
trade, I think that's actually really critical").

Bugs that stopped every entry (#84, #98, #110) were found by looking at the live dashboard, not by tests. This module
counts, for the main account and every research lane that is switched on, how many completed sessions in a row had no
new entry, and turns a quiet streak into an alert on /api/errors (and so on the Desk and in the scheduled error check).

Display and triage only: nothing here opens a trade, loosens a filter or changes a setting.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

from .market_clock import CLOSE, EARLY_CLOSE, EARLY_CLOSES, HOLIDAYS, NY, OPEN
from .models import OrderState, Side

LOOKBACK = 10            # sessions looked at; a longer streak reads as "10+"
DAILY_SIGNAL_QUIET = 3   # swing and flow lanes act on daily bars: a quiet day or two is normal for them


def completed_sessions(now: datetime, n: int = LOOKBACK) -> list[date]:
    """The newest ``n`` US sessions that have closed by ``now``, newest first. Stops at a year with no holiday table
    (the clock fails closed there, so a session cannot be claimed)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(NY)
    day, out = local.date(), []
    for _ in range(n * 3 + 10):
        if len(out) >= n or day.year not in HOLIDAYS:
            break
        if day.weekday() < 5 and day not in HOLIDAYS[day.year]:
            close = EARLY_CLOSE if day in EARLY_CLOSES.get(day.year, frozenset()) else CLOSE
            if day < local.date() or local.time() >= close:
                out.append(day)
        day -= timedelta(days=1)
    return out


def _ny_day(ts: Any) -> Optional[date]:
    try:
        dt = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return dt.astimezone(NY).date() if dt.tzinfo else None


def quiet_streak(entry_days: Iterable[Optional[date]], sessions: list[date]) -> int:
    """Completed sessions in a row, newest first, with no entry since. An entry on or after a session ends the streak
    there, so a trade in today's session (still open, so not in ``sessions``) clears the alarm at once (2026-11-30:
    lanes that had traded that morning still read "10+ sessions without a trade")."""
    newest = max((d for d in entry_days if d is not None), default=None)
    streak = 0
    for s in sessions:
        if newest is not None and newest >= s:
            break
        streak += 1
    return streak


def _started_by_open(since: Optional[datetime], session: date) -> bool:
    """Whether a trader already existed when ``session`` opened. Sessions before it existed cannot be quiet sessions
    (2026-11-30: a $1,000 account added on a Saturday and a main account restarted after Friday's close both read "10+")."""
    return since is None or since <= datetime.combine(session, OPEN, tzinfo=NY)


def _since(tid: str, store: Any) -> Optional[datetime]:
    """When a trader started, where that is known: the main account's current epoch, the $1,000 account's first session."""
    from . import small_account

    if tid == "main":
        raw = getattr(store, "account_since", None)
        try:
            dt = datetime.fromisoformat(raw) if raw else None
        except (TypeError, ValueError):
            return None  # unreadable: count every session, as before (never hides a quiet streak)
        return dt if dt is not None and dt.tzinfo is not None else None
    if tid == small_account.LANE:
        return datetime.combine(small_account.FIRST_SESSION, OPEN, tzinfo=NY)
    return None


def _traders(cfg: Any) -> list[tuple[str, str, str, bool]]:
    """(id, label, kind, switched on) for everything that is meant to trade."""
    from . import shortterm, small_account, swing
    from .challenge import CHALLENGE
    from .optionlanes import ALL_PARAMS

    lanes_on = bool(getattr(cfg, "option_lanes_enabled", False))
    out = [("main", "Main account", "short", bool(getattr(cfg, "auto_entries", False)))]
    out += [(p.lane, p.label, p.kind, lanes_on) for p in ALL_PARAMS]
    out += [(CHALLENGE.lane, CHALLENGE.label, "short", lanes_on), (small_account.LANE, "$1,000 account", "short", lanes_on)]
    out += [(shortterm.LANE, "Short-term shares", "short", bool(getattr(cfg, "shortterm_enabled", False))),
            (swing.LANE, "Swing shares", "swing", bool(getattr(cfg, "swing_enabled", False)))]
    from .lane_control import paused
    return [(tid, label, kind, on and not paused(tid)) for tid, label, kind, on in out]  # a paused lane is not quiet


def _main_entry_days(store: Any) -> list[Optional[date]]:
    days = []
    for o in store.list_orders(limit=2000):
        if o.intent.side == Side.BUY_TO_OPEN and o.state in (OrderState.FILLED, OrderState.PARTIALLY_FILLED) and o.filled_qty > 0:
            days.append(_ny_day(o.created_at))
    return days


def quiet_report(store: Any, cfg: Any, fictional: bool, now: datetime) -> dict[str, Any]:
    sessions = completed_sessions(now)
    rows, entries_on = [], []
    for tid, label, kind, on in _traders(cfg):
        if tid == "main":
            days = _main_entry_days(store)
        else:
            days = [_ny_day(t.get("opened_at")) for t in store.lane_trades(tid, fictional, 2000)]
        since = _since(tid, store)
        mine = [s for s in sessions if _started_by_open(since, s)]
        streak = quiet_streak(days, mine)
        limit = 1 if kind == "short" else DAILY_SIGNAL_QUIET
        last = max((d for d in days if d is not None), default=None)
        full = streak >= LOOKBACK
        rows.append({"id": tid, "label": label, "kind": kind, "enabled": on, "quiet_sessions": streak,
                     "quiet_display": f"{LOOKBACK}+" if full else str(streak), "alert_after": limit,
                     "counted_from": since.isoformat() if since else None,
                     "last_entry_day": last.isoformat() if last else None, "alert": on and bool(mine) and streak >= limit})
        if on:
            entries_on += days
    on_rows = [r for r in rows if r["enabled"]]
    everywhere = quiet_streak(entries_on, sessions)  # sessions in a row with no entry by anything switched on
    return {"last_session": sessions[0].isoformat() if sessions else None, "traders": rows,
            "platform_quiet_sessions": everywhere if on_rows else None,
            "items": _items(rows, everywhere if on_rows and sessions else 0, sessions[0] if sessions else None),
            "note": "Counts new entries per completed US session. Display only: nothing here opens a trade or loosens a filter."}


def _items(rows: list[dict[str, Any]], everywhere: int, last: Optional[date]) -> list[dict[str, Any]]:
    from .errorhelp import AGENT

    items = []
    why = ("Usual causes: the loop was not running (Mac asleep or the server down), data was refused or rejected, a "
           "bug blocks entries (as in #84, #98 and #110), or the filters let nothing through.")
    if everywhere >= 1:
        items.append({"error": f"No trade anywhere for {everywhere} session(s) in a row (last session {last})",
                      "kind": "NO_TRADES_ANYWHERE", "symbol": None, "who": AGENT, "repeats": everywhere, "alert": True, "code": None,
                      "cause": "Nothing that is switched on opened a single trade. " + why,
                      "fix": "Check the loop is running (System), then the lanes' last checks and the Not taken reasons on Trades. "
                             "A code cause gets a fix; a filter that blocks everything is your decision."})
    for r in rows:
        if r["alert"] and everywhere < 1:
            items.append({"error": f"{r['label']}: no trade for {r['quiet_display']} session(s) in a row",
                          "kind": "NO_TRADES", "symbol": None, "who": AGENT, "repeats": r["quiet_sessions"], "alert": True,
                          "code": None, "lane": r["id"],
                          "cause": f"{r['label']} is switched on but opened nothing (alerts after {r['alert_after']} quiet "
                                   f"session(s)). " + why,
                          "fix": "Look at this lane's last check and its Not taken reasons. A code cause gets a fix; "
                                 "a filter that blocks everything is your decision."})
    return items
