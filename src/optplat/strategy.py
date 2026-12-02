"""Strategy interface plus a deliberately simple BASELINE.

``LiquidTrendStrategy`` exists to exercise the pipeline end to end. It has no demonstrated edge.
Treat any strategy as unproven until it survives out-of-sample, cost-aware testing.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import math
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Optional

from .marketdata import MarketSnapshot
from .models import OptionContract, Right
from .pricing import buy_limit_for


@dataclass(frozen=True)
class Proposal:
    contract: OptionContract
    limit_price: float
    score: float  # ranking heuristic only; not a probability of profit
    rationale: dict[str, Any]


class Strategy(ABC):
    name: str = "abstract"
    version: str = "0"

    @abstractmethod
    def propose(self, snapshot: MarketSnapshot, now: datetime) -> list[Proposal]:
        """Return candidate buys, best first. Proposals are suggestions; risk still decides."""


class LiquidTrendStrategy(Strategy):
    """Follow a clear 20/50-day trend with a liquid, near-the-money, mid-dated option."""

    name = "liquid-trend"
    version = "0.1.0"

    def __init__(
        self,
        *,
        min_dte: int = 30,
        max_dte: int = 120,
        max_moneyness_pct: float = 5.0,
        max_spread_pct: float = 10.0,
        min_volume: int = 50,
        min_open_interest: int = 500,
    ) -> None:
        self.min_dte = min_dte
        self.max_dte = max_dte
        self.max_moneyness_pct = max_moneyness_pct
        self.max_spread_pct = max_spread_pct
        self.min_volume = min_volume
        self.min_open_interest = min_open_interest

    def explain_no_proposal(self, snapshot: MarketSnapshot, now: datetime) -> str:
        """Plain-language reason `propose` found nothing. Display only; never used to trade."""
        closes = snapshot.closes
        if len(closes) < 50 or snapshot.underlying <= 0:
            return "Fewer than 50 daily closes, so no trend can be measured."
        sma20 = sum(closes[-20:]) / 20
        sma50 = sum(closes[-50:]) / 50
        last = closes[-1]
        if last > sma20 > sma50:
            right = Right.CALL
        elif last < sma20 < sma50:
            right = Right.PUT
        else:
            return "No clear trend (price, 20-day and 50-day averages are not lined up), so no trade."
        counts = {"expiry": 0, "quote": 0, "spread": 0, "volume_missing": 0, "oi_missing": 0, "liquidity": 0, "strike": 0}
        for row in snapshot.rows:
            c = row.contract
            if c.right is not right:
                continue
            if not self.min_dte <= (c.expiry - now.date()).days <= self.max_dte:
                counts["expiry"] += 1
            elif row.bid <= 0 or row.ask <= 0 or row.bid > row.ask:
                counts["quote"] += 1
            elif (row.ask - row.bid) / row.ask * 100 > self.max_spread_pct:
                counts["spread"] += 1
            elif row.volume is None or row.open_interest is None:
                # Display only: propose() still rejects these (None counts as 0), but the reason differs. Volume comes
                # from IBKR and open interest from Yahoo's prior session (2026-12-02: one message hid which was missing).
                counts["volume_missing" if row.volume is None else "oi_missing"] += 1
            elif row.volume < self.min_volume or row.open_interest < self.min_open_interest:
                counts["liquidity"] += 1
            elif abs(c.strike / snapshot.underlying - 1) * 100 > self.max_moneyness_pct:
                counts["strike"] += 1
        label = {
            "expiry": "expiry outside the allowed window",
            "quote": "no usable bid/ask",
            "spread": "bid/ask spread too wide",
            "volume_missing": "volume not reported by IBKR (treated as failing)",
            "oi_missing": "open interest not found (Yahoo's prior-session figure; treated as failing)",
            "liquidity": "volume or open interest too low",
            "strike": "strike too far from the price",
        }
        trend = "up" if right is Right.CALL else "down"
        parts = [f"{n} {label[k]}" for k, n in counts.items() if n]
        if not parts:
            return f"Trend is {trend} but the snapshot has no {right.name.lower()} contracts to consider."
        return f"Trend is {trend}, but every {right.name.lower()} contract failed: " + "; ".join(parts) + "."

    def propose(self, snapshot: MarketSnapshot, now: datetime) -> list[Proposal]:
        closes = snapshot.closes
        if len(closes) < 50 or snapshot.underlying <= 0:
            return []
        sma20 = sum(closes[-20:]) / 20
        sma50 = sum(closes[-50:]) / 50
        last = closes[-1]
        if last > sma20 > sma50:
            right, trend = Right.CALL, "UP"
        elif last < sma20 < sma50:
            right, trend = Right.PUT, "DOWN"
        else:
            return []

        out: list[Proposal] = []
        for row in snapshot.rows:
            c = row.contract
            if c.right is not right:
                continue
            dte = (c.expiry - now.date()).days
            if not self.min_dte <= dte <= self.max_dte:
                continue
            if row.bid <= 0 or row.ask <= 0 or row.bid > row.ask:
                continue
            spread = (row.ask - row.bid) / row.ask * 100
            if spread > self.max_spread_pct:
                continue
            if (row.volume or 0) < self.min_volume or (row.open_interest or 0) < self.min_open_interest:
                continue
            moneyness = abs(c.strike / snapshot.underlying - 1) * 100
            if moneyness > self.max_moneyness_pct:
                continue
            score = round(100 - spread * 2 - moneyness + min(row.open_interest or 0, 5000) / 500, 2)
            out.append(
                Proposal(
                    contract=c,
                    limit_price=buy_limit_for(row.ask),
                    score=score,
                    rationale={
                        "strategy": f"{self.name} {self.version}",
                        "trend": trend,
                        "sma20": round(sma20, 2),
                        "sma50": round(sma50, 2),
                        "spread_pct": round(spread, 2),
                        "volume": row.volume,
                        "open_interest": row.open_interest,
                        "last_trade_at": row.last_trade_at.isoformat() if row.last_trade_at else None,
                        "dte": dte,
                        "moneyness_pct": round(moneyness, 2),
                        "note": "Baseline strategy with no demonstrated edge",
                    },
                )
            )
        out.sort(key=lambda p: (-p.score, p.contract.occ_symbol))
        return out


class FlowFollowStrategy(Strategy):
    """Follow unusual single-contract turnover with an OUT-of-the-money option (owner request, 2026-11-16).

    ``mode="flagged"`` buys the flagged contract itself (typically far out of the money).
    ``mode="nearer"`` buys the same side and expiry but a strike closer to the money, around
    ``nearer_target_otm_pct``, which is usually more liquid and less of a lottery ticket.
    The trigger is volume far above open interest at large premium. A free chain cannot show who
    bought or whether the trade opened a position, so the flow may be a hedge: direction is an
    ASSUMPTION, not evidence. No demonstrated edge. Defaults match the platform risk gate (7+ days,
    spread 15% or less), so proposals are not pre-rejected; the risk policy itself is untouched.
    """

    version = "0.1.0"

    def __init__(
        self,
        *,
        mode: str = "flagged",
        min_dte: int = 7,
        max_dte: int = 30,
        min_premium_usd: float = 100_000.0,
        min_ask: float = 0.05,
        max_spread_pct: float = 15.0,
        nearer_target_otm_pct: float = 8.0,
        nearer_min_volume: int = 100,
        nearer_min_open_interest: int = 100,
    ) -> None:
        if mode not in ("flagged", "nearer"):
            raise ValueError("mode must be 'flagged' or 'nearer'")
        self.mode = mode
        self.name = "flow-otm" if mode == "flagged" else "flow-near"
        self.min_dte, self.max_dte = min_dte, max_dte
        self.min_premium_usd, self.min_ask = min_premium_usd, min_ask
        self.max_spread_pct = max_spread_pct
        self.nearer_target_otm_pct = nearer_target_otm_pct
        self.nearer_min_volume, self.nearer_min_open_interest = nearer_min_volume, nearer_min_open_interest

    @staticmethod
    def _otm(snapshot: MarketSnapshot, c: OptionContract) -> float:
        raw = (snapshot.underlying - c.strike) if c.right is Right.PUT else (c.strike - snapshot.underlying)
        return max(0.0, raw) / snapshot.underlying * 100

    def _ok_quote(self, row: Any) -> bool:
        return row.bid > 0 and row.ask >= self.min_ask and row.bid <= row.ask and (row.ask - row.bid) / row.ask * 100 <= self.max_spread_pct

    def explain_no_proposal(self, snapshot: MarketSnapshot, now: datetime) -> str:
        from .flow import scan_flow

        flagged = scan_flow(snapshot)
        if not flagged:
            return "No unusual turnover (volume far above open interest) in this chain, so nothing to follow."
        return (
            f"{len(flagged)} unusual-turnover contract(s) found, but none passed: premium at least "
            f"${self.min_premium_usd:,.0f}, {self.min_dte}-{self.max_dte} days to expiry, an out-of-the-money strike, and a usable quote."
        )

    def propose(self, snapshot: MarketSnapshot, now: datetime) -> list[Proposal]:
        from .flow import scan_flow

        if snapshot.underlying <= 0:
            return []
        rows = {(r.contract.expiry, r.contract.right, r.contract.strike): r for r in snapshot.rows}
        out: list[Proposal] = []
        for f in scan_flow(snapshot):
            if f["premium_at_quoted_mid_usd"] is None or f["premium_at_quoted_mid_usd"] < self.min_premium_usd:
                continue
            if not self.min_dte <= f["dte"] <= self.max_dte or not f["otm_pct"]:
                continue  # at or in the money is not what this strategy is for
            right = Right(f["right"])
            expiry = now.date().__class__.fromisoformat(f["expiry"])
            pick = rows.get((expiry, right, f["strike"]))
            if self.mode == "nearer":
                cands = [
                    r for k, r in rows.items()
                    if k[0] == expiry and k[1] is right and self._otm(snapshot, r.contract) > 0
                    and self._ok_quote(r) and (r.volume or 0) >= self.nearer_min_volume
                    and (r.open_interest or 0) >= self.nearer_min_open_interest
                    and self._otm(snapshot, r.contract) < f["otm_pct"]
                ]
                pick = min(cands, key=lambda r: (abs(self._otm(snapshot, r.contract) - self.nearer_target_otm_pct), r.contract.strike), default=None)
            if pick is None or not self._ok_quote(pick):
                continue
            spread = (pick.ask - pick.bid) / pick.ask * 100
            otm = self._otm(snapshot, pick.contract)
            out.append(
                Proposal(
                    contract=pick.contract,
                    limit_price=buy_limit_for(pick.ask),
                    score=round({"EXTREME": 90, "HIGH": 70, "ELEVATED": 50}[f["tier"]] - spread, 2),
                    rationale={
                        "strategy": f"{self.name} {self.version}",
                        "trend": f"flow {f['right']}",
                        "flagged_contract": f["contract"],
                        "flagged_volume_oi_ratio": f["volume_oi_ratio"],
                        "flagged_premium_at_mid_usd": f["premium_at_quoted_mid_usd"],
                        "spread_pct": round(spread, 2),
                        "volume": pick.volume,
                        "open_interest": pick.open_interest,
                        "dte": f["dte"],
                        "otm_pct": round(otm, 1),
                        "note": "Follows unusual turnover; direction unverified (may be a hedge). No demonstrated edge.",
                    },
                )
            )
        out.sort(key=lambda p: (-p.score, p.contract.occ_symbol))
        return out


# ---- movement floor (owner decision 2026-12-01) --------------------------------------------------------------------
MOVE_DAYS = 20  # daily returns behind the movement floor


def yearly_move_pct(closes: Any, days: int = MOVE_DAYS) -> Optional[float]:
    """How much the underlying has been moving: the standard deviation of its last ``days`` daily log returns,
    annualized (x sqrt 252), in percent. None when there are too few usable closes (callers treat None as failing)."""
    tail = list(closes)[-(days + 1):]
    if len(tail) < days + 1 or any(not (math.isfinite(c) and c > 0) for c in tail):
        return None
    rets = [math.log(b / a) for a, b in zip(tail, tail[1:])]
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252) * 100


class MovementFloor(Strategy):
    """Wraps a strategy and skips underlyings that have been moving too little (owner, 2026-12-01, after a TLT call).

    A calm name such as a long-bond ETF can drift for weeks, and the owner wants the options account in names that
    actually move. This is a preference about WHAT to trade, not a measured edge. Written as a wrapper so the wrapped
    strategy, the frozen baseline and its fingerprint stay exactly as they were; unknown movement means no trade."""

    def __init__(self, inner: Strategy, min_yearly_move_pct: float) -> None:
        if not (math.isfinite(min_yearly_move_pct) and 0 < min_yearly_move_pct <= 300):
            raise ValueError("min_yearly_move_pct must be above 0 and at most 300")
        self.inner, self.min_yearly_move_pct = inner, min_yearly_move_pct
        self.name = inner.name
        self.version = f"{inner.version}+move{min_yearly_move_pct:g}"  # journal lines say which rule picked a trade

    def moves_too_little(self, closes: Any) -> Optional[str]:
        """Why this name is skipped, or None when it moves enough."""
        move, floor = yearly_move_pct(closes), self.min_yearly_move_pct
        if move is None:
            return f"Too few daily closes to measure how much it moves, so no trade (this account needs {floor:.0f}% a year)."
        if move < floor:
            return (f"Moves too little: about {move / math.sqrt(252):.1f}% on a typical day ({move:.0f}% a year) over the last "
                    f"{MOVE_DAYS} days; this account needs {floor / math.sqrt(252):.1f}% ({floor:.0f}% a year), so no trade.")
        return None

    def propose(self, snapshot: MarketSnapshot, now: datetime) -> list[Proposal]:
        if self.moves_too_little(snapshot.closes):
            return []
        move = yearly_move_pct(snapshot.closes)
        tag = f"{self.name} {self.version}"
        return [replace(p, rationale={**p.rationale, "strategy": tag, "yearly_move_pct": round(move, 1) if move is not None else None})
                for p in self.inner.propose(snapshot, now)]

    def explain_no_proposal(self, snapshot: MarketSnapshot, now: datetime) -> str:
        """Display only; never used to trade."""
        calm = self.moves_too_little(snapshot.closes)
        if calm:
            return calm
        explain = getattr(self.inner, "explain_no_proposal", None)
        return explain(snapshot, now) if callable(explain) else "No candidate."


# ---- trend strength (owner, 2026-12-01: "it should have automatically picked this up") -----------------------------
TREND_DAYS = 20


def trend_strength(closes: Any, days: int = TREND_DAYS) -> Optional[float]:
    """Net move over the last ``days`` daily steps against the path walked, scaled by sqrt(steps), so a random walk sits
    near 1 on any window (BijectiveLabs TRA, features/price.py). Signed: positive when the window ended higher. None when
    there are too few usable closes."""
    tail = list(closes)[-(days + 1):]
    if len(tail) < days + 1 or any(not (math.isfinite(c) and c > 0) for c in tail):
        return None
    walked = sum(abs(b - a) for a, b in zip(tail, tail[1:]))
    if walked <= 0:
        return 0.0
    return (tail[-1] - tail[0]) / walked * math.sqrt(days)


class TrendStrengthGate(Strategy):
    """Wraps a trend strategy and refuses a trend trade where the last 20 days were a range (TRA's regime rule: a trend
    setup in a ranging market is refused by name). A call needs the window to have ended higher with strength at least
    ``min_strength``; a put needs the same downward. The 20/50-day average order alone let a flat TLT (strength 0.38,
    window down) through as an "uptrend" on 2026-11-30. A check that a trend exists, not a measured edge."""

    def __init__(self, inner: Strategy, min_strength: float = 1.0) -> None:
        if not (math.isfinite(min_strength) and 0 < min_strength <= 5):
            raise ValueError("min_strength must be above 0 and at most 5")
        self.inner, self.min_strength = inner, min_strength
        self.name = inner.name
        self.version = f"{inner.version}+trend{min_strength:g}"

    def _refusal(self, closes: Any, right: Right) -> Optional[str]:
        s = trend_strength(closes)
        if s is None:
            return f"Too few daily closes to measure the {TREND_DAYS}-day trend, so no trade."
        want = s if right is Right.CALL else -s
        if want < self.min_strength:
            shape = "a range" if abs(s) < 1 else ("a move the other way" if want < 0 else "a weak trend")
            return (f"The last {TREND_DAYS} days were {shape} (trend strength {s:+.2f}; a {right.name.lower()} needs "
                    f"{'+' if right is Right.CALL else '-'}{self.min_strength:.1f} or stronger), so no trend trade.")
        return None

    def propose(self, snapshot: MarketSnapshot, now: datetime) -> list[Proposal]:
        out = []
        s = trend_strength(snapshot.closes)
        for p in self.inner.propose(snapshot, now):
            if self._refusal(snapshot.closes, p.contract.right) is None:
                out.append(replace(p, rationale={**p.rationale, "strategy": f"{self.name} {self.version}",
                                                 "trend_strength_20d": round(s, 2) if s is not None else None}))
        return out

    def explain_no_proposal(self, snapshot: MarketSnapshot, now: datetime) -> str:
        """Display only; never used to trade."""
        raw = self.inner.propose(snapshot, now)
        if raw:
            why = self._refusal(snapshot.closes, raw[0].contract.right)
            if why:
                return why
        explain = getattr(self.inner, "explain_no_proposal", None)
        return explain(snapshot, now) if callable(explain) else "No candidate."
