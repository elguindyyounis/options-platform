"""IBKR first; Yahoo only for research data IBKR did not give (owner decision, 2026-11-27).

The owner said IBKR is preferred and Yahoo should be used only when there is really no market data from IBKR. So:

* Chains (``snapshot`` / ``snapshot_window``), daily bars and intraday bars come from IBKR. Only when IBKR fails or
  returns nothing for a symbol does that symbol's data come from Yahoo. A fallback chain is labelled
  ``FALLBACK_SOURCE``, so every recorded snapshot and scan says where it came from, and the option lanes refuse to
  open simulated trades on it (their marks are paused under ``execution_veto``, so an entry would have no exit).
* Anything that can lead to an order never falls back: ``quotes_for``, ``decision_quotes_for`` and ``execution_quote``
  are IBKR's alone, and ``execution_veto`` stays on. A Yahoo quote has no verified time, so the risk policy would
  refuse it anyway; this keeps it from ever being offered.
* Open interest (2026-11-30): the platform's own IBKR feed sends bid/ask and volume but no open interest, so every IBKR
  chain row failed the strategies' open-interest check ("not reported by the data provider"). An IBKR chain whose rows
  lack it gets the prior session's open interest from Yahoo for those exact contracts (exchanges publish it once a day,
  so it is the same figure). Prices, volume, times and the source label stay IBKR's; a contract Yahoo lacks stays
  unknown and still fails. Cached per symbol, expiry and New York day.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from .market_clock import NY
from .marketdata import MarketDataProvider, MarketSnapshot
from .models import OptionContract, Quote


FALLBACK_SOURCE = "yahoo-fallback"
OI_EMPTY_RETRY_S = 900


class IBKRWithYahooFallback(MarketDataProvider):
    execution_veto = True

    def __init__(self, primary: MarketDataProvider, fallback_factory: Callable[[], MarketDataProvider],
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 oi_cache_path: Optional[str] = None) -> None:
        self.primary = primary
        self._factory = fallback_factory
        self._fallback: Optional[MarketDataProvider] = None
        self._fallback_error: Optional[str] = None
        self._clock = clock
        self.name = f"{primary.name}+yahoo-fallback"
        self.fallback_counts: dict[str, int] = {"snapshot": 0, "daily_bars": 0, "intraday_bars": 0}
        self.last_fallback: Optional[dict[str, Any]] = None
        self.last_chain_why: dict[str, str] = {}  # per symbol: why the newest chain did not come from IBKR
        # The data feed record (owner, 2026-11-30): per (kind, symbol) where the newest data came from and why.
        self.feed: dict[tuple[str, str], dict[str, Any]] = {}
        self._oi: dict[tuple[str, date, date], dict[tuple[date, str, float], int]] = {}  # (symbol, NY day, expiry)
        # 2026-12-02: an empty Yahoo answer (a hiccup or rate limit) was kept all day, so those contracts failed "not
        # reported" until tomorrow; it is now asked again after OI_EMPTY_RETRY_S. Good answers are kept on disk for the
        # New York day (prior-session open interest does not change), so a restart does not ask Yahoo for every name
        # again: that made the first cycle after a restart take 8-11 minutes.
        self._oi_empty_at: dict[tuple[str, date, date], datetime] = {}
        self._oi_path = Path(oi_cache_path) if oi_cache_path else None
        self._load_oi()
        self.oi_filled: dict[str, dict[str, Any]] = {}  # per symbol: rows given Yahoo open interest, and when

    # ---- the order path: IBKR only, never Yahoo
    def quotes_for(self, contracts: Sequence[OptionContract]) -> list[Quote]:
        return self.primary.quotes_for(contracts)

    def __getattr__(self, attr: str) -> Any:
        # execution_quote, decision_quotes_for and anything else IBKR-specific pass straight to IBKR.
        if attr in ("primary", "_factory", "_fallback"):
            raise AttributeError(attr)
        return getattr(self.primary, attr)

    # ---- research data: IBKR, else Yahoo
    def _yahoo(self) -> Optional[MarketDataProvider]:
        if self._fallback is None and self._fallback_error is None:
            try:
                self._fallback = self._factory()
            except Exception as exc:  # noqa: BLE001 - no Yahoo means no fallback, never a crash
                self._fallback_error = type(exc).__name__
        return self._fallback

    def _record(self, kind: str, symbol: str, source: str, items: int, why: Optional[str] = None) -> None:
        self.feed[(kind, symbol)] = {"kind": kind, "symbol": symbol, "source": source, "items": items, "why": why,
                                     "at": self._clock().isoformat()}
        if len(self.feed) > 2000:
            for k in sorted(self.feed, key=lambda k: self.feed[k]["at"])[:500]:
                self.feed.pop(k, None)

    def feed_record(self) -> list[dict[str, Any]]:
        """Newest first: one row per data kind and symbol, saying IBKR or Yahoo, when, how much, and why."""
        return sorted(self.feed.values(), key=lambda r: r["at"], reverse=True)

    def _note(self, kind: str, symbol: str, why: str) -> None:
        self.fallback_counts[kind] += 1
        self.last_fallback = {"kind": kind, "symbol": symbol, "why": why, "at": self._clock().isoformat()}

    def _chain(self, symbol: str, call: Callable[[MarketDataProvider], MarketSnapshot]) -> MarketSnapshot:
        try:
            snap = call(self.primary)
            if snap.rows:
                self.last_chain_why.pop(symbol, None)
                self._record("chain", symbol, "ibkr", len(snap.rows))
                return self._with_open_interest(symbol, snap)
            why: str = "IBKR returned no usable quotes"
        except Exception as exc:  # noqa: BLE001
            snap, why = None, f"IBKR failed: {type(exc).__name__}: {str(exc)[:80]}"
        self.last_chain_why[symbol] = why
        yahoo = self._yahoo()
        if yahoo is None:
            self._record("chain", symbol, "none", 0, why)
            if snap is not None:
                return snap
            raise RuntimeError(f"{why}; Yahoo fallback unavailable")
        out = replace(call(yahoo), source=FALLBACK_SOURCE, timestamp_verified=False)
        self._note("snapshot", symbol, why)
        self._record("chain", symbol, "yahoo", len(out.rows), why)
        return out

    def _with_open_interest(self, symbol: str, snap: MarketSnapshot) -> MarketSnapshot:
        """Fill open interest the IBKR rows lack from Yahoo's prior-session figure; any failure leaves them unknown."""
        missing = sorted({r.contract.expiry for r in snap.rows if r.open_interest is None})
        if not missing:
            return snap
        yahoo = self._yahoo()
        reader = getattr(yahoo, "open_interest", None)
        if not callable(reader):
            return snap
        now = self._clock()
        day = now.astimezone(NY).date()
        want = [e for e in missing if (symbol, day, e) not in self._oi
                or (not self._oi[(symbol, day, e)] and (now - self._oi_empty_at.get((symbol, day, e), now)).total_seconds()
                    >= OI_EMPTY_RETRY_S)]
        if want:
            try:
                got = reader(symbol, want)
            except Exception:  # noqa: BLE001 - no open interest means the rows stay unknown (and fail), never a crash
                return snap
            for e in want:
                found = {k: v for k, v in got.items() if k[0] == e}
                self._oi[(symbol, day, e)] = found
                if found:
                    self._oi_empty_at.pop((symbol, day, e), None)
                else:
                    self._oi_empty_at[(symbol, day, e)] = now
            for k in [k for k in self._oi if k[1] != day]:
                del self._oi[k]
                self._oi_empty_at.pop(k, None)
            self._save_oi(day)
        rows, filled = [], 0
        for r in snap.rows:
            if r.open_interest is None:
                c = r.contract
                oi = self._oi.get((symbol, day, c.expiry), {}).get((c.expiry, c.right.value, float(c.strike)))
                if oi is not None:
                    r = replace(r, open_interest=oi)
                    filled += 1
            rows.append(r)
        self.oi_filled[symbol] = {"rows": filled, "of": len(snap.rows), "source": "yahoo prior-session open interest",
                                  "at": self._clock().isoformat()}
        return replace(snap, rows=tuple(rows)) if filled else snap

    def _save_oi(self, day: date) -> None:
        if self._oi_path is None:
            return
        rows = [[s, e.isoformat(), [[k[1], k[2], v] for k, v in oi.items()]]
                for (s, d, e), oi in self._oi.items() if d == day and oi]
        try:
            self._oi_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._oi_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"day": day.isoformat(), "rows": rows}))
            os.replace(tmp, self._oi_path)
        except OSError:
            pass                      # memory still works; a restart just asks Yahoo again

    def _load_oi(self) -> None:
        if self._oi_path is None:
            return
        try:
            raw = json.loads(self._oi_path.read_text())
            day = date.fromisoformat(raw["day"])
            if day != self._clock().astimezone(NY).date():
                return                # yesterday's figures: today's prior session is a different one
            for symbol, exp, items in raw["rows"]:
                e = date.fromisoformat(exp)
                self._oi[(str(symbol), day, e)] = {(e, str(r), float(k)): int(v) for r, k, v in items}
        except (OSError, ValueError, KeyError, TypeError):
            return                    # a missing or broken file is no cache, never an error

    def snapshot(self, symbol: str) -> MarketSnapshot:
        return self._chain(symbol, lambda p: p.snapshot(symbol))

    def snapshot_window(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int = 4) -> MarketSnapshot:
        return self._chain(symbol, lambda p: p.snapshot_window(symbol, min_dte, max_dte, max_expiries))

    def daily_bars(self, symbols: Sequence[str], months: int = 2, completed_only: bool = False) -> dict[str, list[Any]]:
        try:
            out = dict(self.primary.daily_bars(symbols, months, completed_only=completed_only)
                       if completed_only else self.primary.daily_bars(symbols, months))
        except Exception:  # noqa: BLE001
            out = {}
        held = set(getattr(self.primary, "last_daily_held", ()) or ())
        for s in symbols:
            if out.get(s):
                self._record("daily_bars", s, "ibkr", len(out[s]))
        missing = [s for s in symbols if not out.get(s)]
        yahoo = self._yahoo() if missing else None
        if yahoo is not None:
            try:
                got = yahoo.daily_bars(missing, months)
            except Exception:  # noqa: BLE001 - those names stay unknown this round
                got = {}
            for s in missing:
                if got.get(s):
                    out[s] = got[s]
                    why = "IBKR daily-bar budget used this round" if s in held else "IBKR had no bars"
                    self._note("daily_bars", s, why)
                    self._record("daily_bars", s, "yahoo", len(got[s]), why)
        return out

    def intraday_bars(self, symbol: str) -> list[Any]:
        try:
            bars = self.primary.intraday_bars(symbol)
            if bars:
                self._record("intraday_bars", symbol, "ibkr", len(bars))
                return bars
            why = "IBKR returned no bars"
        except Exception as exc:  # noqa: BLE001
            why = f"IBKR failed: {type(exc).__name__}: {str(exc)[:80]}"
        yahoo = self._yahoo()
        if yahoo is None:
            return []
        bars = yahoo.intraday_bars(symbol)
        self._note("intraday_bars", symbol, why)
        self._record("intraday_bars", symbol, "yahoo", len(bars), why)
        return bars

    def health(self) -> dict[str, Any]:
        h = self.primary.health()
        h = dict(h) if isinstance(h, dict) else {"primary": h}
        h["yahoo_fallback"] = {"available": self._fallback_error is None, "error": self._fallback_error,
                               "counts": dict(self.fallback_counts), "last": self.last_fallback,
                               "open_interest_filled": dict(self.oi_filled)}
        usage = getattr(self.primary, "usage", None)
        if callable(usage):
            try:
                h["platform_usage"] = usage()
            except Exception:  # noqa: BLE001 - display only
                pass
        return h
