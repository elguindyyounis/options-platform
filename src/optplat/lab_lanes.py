"""Lab lanes: paper option lanes the platform opens and pauses by itself from intraday-lab results.

Owner, 2026-12-02: "You should approve on your own to see if it works or not, that's the whole point of it being
automated, if it doesn't work fix it." Paper only: these lanes are simulated like every other research lane, send no
order anywhere and touch no risk limit. A move beyond paper still needs the owner (CLAUDE.md).

Rules, fixed 2026-12-02 before any lab lane exists:

* **Promotion (automatic).** Every setup-direction marked CANDIDATE by an intraday-lab run gets a lane
  ``lab-<setup>[-long|-short]`` at once. A lane is promoted once; it is never re-promoted after a pause (that would be
  picking the lucky run).
* **Trading.** On each completed 5-minute bar of the setup's names, the setup's own signal (the same code the lab ran, on
  stored plus today's bars) buys a call (long) or a put (short); the setup's own exit rule on the underlying closes it,
  flat by 15:50 New York regardless, and a 60% premium stop caps any one trade. The option is the lab's cheaper cost bar:
  0-2 or 7-14 days to expiry, near the money, $1,000 of premium a trade, at most 2 open per lane. Quotes are verified
  like every other lane's.
* **Demotion (automatic).** A lane is paused (open trades keep their exits) when either: 20 or more closed trades and
  their total after fees is not positive; or two lab runs in a row no longer mark its setup-direction CANDIDATE.
"""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from typing import Any, Optional, Sequence

from . import intraday_lab as il
from .market_clock import NY
from .marketdata import IntradayBar
from .optionlanes import Feed, OptionLane, Params
from .shortterm import MAX_BAR_AGE_S, completed
from .store import Store

REGISTRY_KEY = "lab_lanes"
BUDGET_USD = 1000.0
MAX_OPEN = 2
PREMIUM_STOP_PCT = 60.0
DEMOTE_AFTER_TRADES = 20
DEMOTE_AFTER_REJECTIONS = 2
ENTRY_TRIES = 3
DTE = {"0-2 DTE": (0, 2), "7-14 DTE": (7, 14)}
SIDES = {"long (calls)": (1,), "short (puts)": (-1,), "long and short (as published)": (1, -1)}
LIVE_FLAT_AT = time(15, 50)


def setup_by_name(name: str) -> Optional[il.Setup]:
    return next((s for s in il.SETUPS + il.PUBLISHED if s.name == name), None)


def lane_id(setup: str, direction: str) -> str:
    suffix = {"long (calls)": "-long", "short (puts)": "-short"}.get(direction, "")
    return f"lab-{setup}{suffix}"


def registry(store: Store) -> dict[str, dict[str, Any]]:
    raw = store.get_state(REGISTRY_KEY, "")
    return json.loads(raw) if raw else {}


def _save(store: Store, reg: dict[str, dict[str, Any]]) -> None:
    store.set_state(REGISTRY_KEY, json.dumps(reg, sort_keys=True))


def net_after_fees(trades: Sequence[dict[str, Any]]) -> tuple[int, float]:
    closed = [t for t in trades if t.get("closed_at") and t.get("exit_price") is not None]
    total = 0.0
    for t in closed:
        mult = (t.get("open_payload") or {}).get("multiplier", 100)
        fees = float((t.get("open_payload") or {}).get("fees_open") or 0) + float((t.get("close_payload") or {}).get("fees_close") or 0)
        total += (float(t["exit_price"]) - float(t["entry_price"])) * int(t["quantity"]) * mult - fees
    return len(closed), round(total, 2)


def update(store: Store, report: dict[str, Any], now: datetime) -> dict[str, dict[str, Any]]:
    """Apply one lab run: promote new candidates, count rejections, pause what failed. Returns the registry."""
    reg = registry(store)
    seen = set()
    fict = bool(report.get("fictional"))
    for r in report.get("results", []):
        lid = lane_id(r["setup"], r["direction"])
        seen.add(lid)
        entry = reg.get(lid)
        if r["verdict"] == "CANDIDATE":
            if entry is None:
                reg[lid] = {"setup": r["setup"], "direction": r["direction"], "symbols": r.get("symbols") or [],
                            "option": r.get("option") or "7-14 DTE", "status": "active", "promoted_at": now.isoformat(),
                            "lab_run": report.get("generated_at"), "holdout": r.get("holdout"), "rejections": 0,
                            "fictional": fict}
            else:
                entry["rejections"] = 0
        elif entry is not None and entry["status"] == "active":
            entry["rejections"] = entry.get("rejections", 0) + 1
            if entry["rejections"] >= DEMOTE_AFTER_REJECTIONS:
                _pause(entry, now, f"{DEMOTE_AFTER_REJECTIONS} lab runs in a row no longer pass it: {'; '.join(r['reasons'][:2])}")
    _demote_on_results(store, reg, now)
    _save(store, reg)
    return reg


def _pause(entry: dict[str, Any], now: datetime, why: str) -> None:
    entry.update(status="paused", paused_at=now.isoformat(), paused_reason=why)


def _demote_on_results(store: Store, reg: dict[str, dict[str, Any]], now: datetime) -> None:
    for lid, entry in reg.items():
        if entry["status"] != "active":
            continue
        n, total = net_after_fees(store.lane_trades(lid, bool(entry.get("fictional")), 2000))
        entry.update(closed=n, net_after_fees=total)
        if n >= DEMOTE_AFTER_TRADES and total <= 0:
            _pause(entry, now, f"{n} closed paper trades, ${total:,.2f} after fees")


def params_for(lid: str, entry: dict[str, Any]) -> Params:
    lo, hi = DTE.get(entry.get("option") or "", DTE["7-14 DTE"])
    return Params(lid, f"Lab: {entry['setup']} ({entry['direction']})", "short",
                  f"Promoted automatically from the intraday lab on {entry['promoted_at'][:10]}.",
                  BUDGET_USD, MAX_OPEN, MAX_OPEN, lo, hi, 0.0, 12.0, 100, 10, 0.20, PREMIUM_STOP_PCT, 100000.0, 0,
                  False, True, False, tuple(entry.get("symbols") or ()))


class LabLane(OptionLane):
    """One promoted setup, traded as options on paper. Entries and exits come from the lab's own code."""

    def __init__(self, provider: Any, store: Store, lid: str, entry: dict[str, Any], feed: Feed, **kw: Any) -> None:
        super().__init__(provider, store, params_for(lid, entry), feed, **kw)
        self.entry = entry
        self.setup = setup_by_name(entry["setup"])
        self.sides = SIDES.get(entry["direction"], (1, -1))

    def _may_open(self, sym: str, held: list[dict[str, Any]], marks: dict[str, tuple[float, float]]) -> bool:
        if registry(self.store).get(self.p.lane, {}).get("status") != "active":
            return False  # paused by its own demotion rule; open trades keep their exits
        return super()._may_open(sym, held, marks)

    def step(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            now = self.clock()
            out = self._new_out(now)
            if self.setup is None:
                out["errors"].append(f"unknown setup {self.entry['setup']}")
                return out
            try:
                self._step_lab(now, out)
            except Exception as exc:  # noqa: BLE001 - a research lane must never raise into the engine
                out["errors"].append(f"{type(exc).__name__}: {str(exc)[:120]}")
            self._remember(out)
            return out

    def _day(self, sym: str, now: datetime) -> tuple[Optional[il.Day], Any]:
        fict = self.provider.fictional
        today = completed(self.feed.intraday(sym), now)
        if today:
            self.store.record_intraday_bars(sym, today, fict, now)
        rows = self.store.intraday_history(sym, fict, limit=5000)
        days = il.sessions([IntradayBar(datetime.fromisoformat(r["ts"]), r["open"], r["high"], r["low"], r["close"], r["volume"])
                            for r in rows])
        if not days or days[-1].day != now.astimezone(NY).date():
            return None, None
        return days[-1], il.context_for(days, self.setup)

    def _step_lab(self, now: datetime, out: dict[str, Any]) -> None:
        st = self.setup
        held = self._held()
        marks = self._marks(held, now, out)
        for sym in self.p.symbols:
            try:
                d, ctx = self._day(sym, now)
            except Exception as exc:  # noqa: BLE001
                out["errors"].append(f"{sym}: {type(exc).__name__}: {str(exc)[:80]}")
                d, ctx = None, None
            for t in [t for t in held if t["symbol"] == sym]:
                self._lab_exit(t, d, ctx, marks.get(t["open_payload"]["contract"]), now, out, held)
            if d is None:
                continue
            self._entries_for(sym, d, ctx, now, out, held, marks)

    def _entries_for(self, sym: str, d: il.Day, ctx: Any, now: datetime, out: dict[str, Any],
                     held: list[dict[str, Any]], marks: dict[str, tuple[float, float]]) -> None:
        """Look at EVERY bar completed since the last one this lane finished, not only the newest (fixed 2026-12-02: both
        promoted setups fire once a day, on the first bar beyond a level, so a check that saw two new bars at once, or
        bars that arrived late in a batch, skipped the signal for good and the lanes made no trade). The first fresh
        signal is tried; a failed entry is retried on later checks up to ENTRY_TRIES times."""
        st = self.setup
        key = f"lablane_bar:{self.p.lane}:{sym}"
        done = self.store.get_state(key, "")
        for i, b in enumerate(d.bars):
            bar = b.ts.isoformat()
            if done and bar <= done:
                continue
            if (now - (b.ts + timedelta(minutes=5))).total_seconds() > MAX_BAR_AGE_S:
                self.store.set_state(key, done := bar)       # too old to act on now
                continue
            if st.window and not il._in_window(d, i):
                self.store.set_state(key, done := bar)
                continue
            side = st.signal(d, i, ctx) if (st.uses_prior or st.prepare) else st.signal(d, i)
            if side not in self.sides:
                self.store.set_state(key, done := bar)
                continue
            if not self._may_open(sym, held, marks):
                self.store.set_state(key, done := bar)
                out["skipped"] += 1
                out["skips"].append(f"{sym}: signal at {d.t[i].strftime('%H:%M')} but the lane is full or paused")
                continue
            made = self._enter(sym, "C" if side > 0 else "P", now, out,
                               {"bar": bar, "close": round(b.close, 4), "setup": st.name, "side": side}, held)
            tries_key = f"lablane_tries:{self.p.lane}:{sym}"
            prev, _, n = self.store.get_state(tries_key, "").partition("|")
            n = (int(n) if prev == bar and n.isdigit() else 0) + 1
            if made or n >= ENTRY_TRIES:
                self.store.set_state(key, done := bar)
            else:
                self.store.set_state(tries_key, f"{bar}|{n}")
            return                                            # one signal per name per check; retry or move on next time

    def _lab_exit(self, t: dict[str, Any], d: Optional[il.Day], ctx: Any, mark: Optional[tuple[float, float]],
                  now: datetime, out: dict[str, Any], held: list[dict[str, Any]]) -> None:
        if self._settle_expired(t, now, out, held):        # expired contracts have no quote (board B-20261204-1)
            return
        reason: Optional[str] = None
        if datetime.fromisoformat(t["opened_at"]).astimezone(NY).date() != now.astimezone(NY).date():
            reason = "carried_over"
        elif now.astimezone(NY).time() >= LIVE_FLAT_AT:
            reason = "flat_by_close"
        else:
            reason = self._premium_exit(t, mark)
        if reason is None and d is not None:
            sig = t["open_payload"].get("signal") or {}
            idx = next((k for k, b in enumerate(d.bars) if b.ts.isoformat() == sig.get("bar")), None)
            if idx is not None:
                tr = il.simulate(d, idx, int(sig.get("side") or 1), self.setup, ctx)
                if tr is not None and tr["exit_index"] < len(d.bars) and tr["reason"] in ("stop", "target", "trail", "time"):
                    reason = f"setup_{tr['reason']}"
        if reason is None:
            return
        if mark is None:
            out["errors"].append(f"{t['symbol']}: wanted to close on {reason} but there is no usable quote; it stays open")
            return
        info = {"bid": mark[0], "ask": mark[1], "spread_pct": round((mark[1] - mark[0]) / mark[1] * 100, 2) if mark[1] > 0 else None}
        if self._close(t, mark[0], reason, now, out, info):
            held[:] = [h for h in held if h["id"] != t["id"]]


class LabLanes:
    """Builds and steps every promoted lab lane (active or paused: paused ones still manage their exits)."""

    def __init__(self, provider: Any, store: Store, feed: Feed, **kw: Any) -> None:
        self.provider, self.store, self.feed, self.kw = provider, store, feed, kw
        self._lanes: dict[str, LabLane] = {}

    def lanes(self) -> list[LabLane]:
        reg = registry(self.store)
        for lid, entry in reg.items():
            if lid not in self._lanes and bool(entry.get("fictional")) == bool(self.provider.fictional):
                self._lanes[lid] = LabLane(self.provider, self.store, lid, entry, self.feed, **self.kw)
        for lid, lane in self._lanes.items():
            if lid in reg:
                lane.entry = reg[lid]
        return list(self._lanes.values())

    def step(self) -> list[dict[str, Any]]:
        return [lane.step() for lane in self.lanes()]

    def report(self, now: datetime) -> dict[str, Any]:
        reg = registry(self.store)
        rows = []
        for lid, entry in sorted(reg.items()):
            trades = self.store.lane_trades(lid, bool(entry.get("fictional")), 2000)
            n, total = net_after_fees(trades)
            last = self.store.get_state(f"optlane_last_result:{lid}", "")
            tried = self.store.get_state(f"optlane_last_tried:{lid}", "")
            rows.append({"lane": lid, **{k: v for k, v in entry.items() if k != "holdout"}, "closed": n,
                         "open": sum(1 for t in trades if t["closed_at"] is None), "net_after_fees": total,
                         "lab_holdout": entry.get("holdout"),
                         "last_check": json.loads(last) if last else None,     # what the last check did and why
                         "last_tried": json.loads(tried) if tried else None})  # the last check that did or hit something
        return {"lanes": rows, "rules": __doc__.split("Rules, fixed 2026-12-02 before any lab lane exists:")[1].strip()}
