"""Intraday strategy lab: backtest pre-declared technical setups on 5-minute bars, both directions, before any paper trade.

Owner, 2026-12-02: "if you buy it at this time, using this strategy, can we be profitable on it?" — answered on the
underlying's own price history, with a held-back test period, a random-entry comparison and an options cost bar, instead
of choosing one signal and waiting weeks of paper trades to find out. Research only: nothing here places an order, opens
a lane trade or changes a rule. A setup that passes becomes a candidate for a new paper lane (owner decides).

Fixed before any result (2026-12-02):

* **Data.** Regular-session 5-minute bars (09:30-16:00 New York). Stored bars (``intraday_bars``) plus a download of the
  last 60 days (``yfinance``, research history only: orders and lane fills still use IBKR quotes). Downloaded bars are
  stored, so the history grows every run (the lab reads up to ``HISTORY_DAYS`` of it).
* **Setups.** ``SETUPS`` below, each long (calls) and short (puts), entry at the signal bar's close plus slippage, exits
  checked on later bars' high and low (stop before target, the pessimistic order), everything flat at 15:50. One open
  trade per symbol per setup. Stops and targets are in units of the 14-bar average true range (ATR) at entry.
* **Split.** The first 70% of the session days choose nothing; they are reported. The last 30% are the holdout.
* **Pass (CANDIDATE)**, all of: holdout has at least ``MIN_HOLDOUT_TRADES`` trades on ``MIN_HOLDOUT_DAYS`` days; holdout
  mean net move beats the options cost bar (``option_hurdle_pct``: spread plus time decay for the hold, in underlying
  terms); holdout profit factor above 1.1; the whole sample still positive without its three best trades; and the setup
  beats enough random entries (``repeats_for``: at least 4/alpha runs) (same symbols, direction, exits and count, random bars 10:00-15:00) with p under
  0.05 divided by the number of setup-directions tried (Bonferroni).
* **Published strategies** (``PUBLISHED``, added 2026-12-02 before the first real run, owner: "we shouldn't be
  reinventing the wheel"): the 5-minute opening-range breakout (Zarattini & Aziz 2023) and the noise-area intraday
  momentum (Zarattini, Aziz & Barbon 2024), rules as published, on SPY and QQQ, judged long and short together. Their
  random baseline keeps the same entries and exits and flips a coin for the direction: does the call matter?
* "CANDIDATE" is not an edge. The bars were also used to look at the result, and 60 days is a short history.
"""
from __future__ import annotations

import json
import math
import random
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Optional, Sequence

from .market_clock import NY
from .marketdata import IntradayBar
from .models import utcnow

SLIPPAGE_PCT = 0.02            # each way, on the underlying
SESSION_OPEN, SESSION_CLOSE = time(9, 30), time(16, 0)
FLAT_AT = time(15, 50)
ENTRY_FROM, ENTRY_UNTIL = time(10, 0), time(15, 0)
ATR_BARS = 14
HOLDOUT_FRACTION = 0.30
MIN_HOLDOUT_TRADES = 20
MIN_HOLDOUT_DAYS = 8
MIN_PF_HOLDOUT = 1.1
REPEATS = 200                   # minimum; evaluate() raises it so the smallest possible p-value is under the bar
P_RESOLUTION = 4                # random runs per unit of 1/alpha: with alpha 0.0028, at least 1,440 runs
ALPHA = 0.05
# Options cost bars, in % of the underlying: a near-the-money option's round-trip spread (fixed part) plus its time decay
# while held (per hour). Rough, declared, not fitted. 0-2 days to expiry: decay about 0.05-0.1% of the underlying an hour,
# spread about 0.03%. 7-14 days to expiry: decay about 0.05% a session (about 0.01% an hour), wider spread in underlying
# terms. A setup must clear the cheaper of the two for its own holding time (revised 2026-12-02, before the first real run:
# the first version had only the 0-2 day bar, which makes any all-day hold impossible to pass).
OPTION_BARS = {"0-2 DTE": (0.03, 0.08), "7-14 DTE": (0.05, 0.012)}
OPTION_FIXED_PCT, OPTION_PER_HOUR_PCT = OPTION_BARS["0-2 DTE"]
DOWNLOAD_DAYS = 60
# How far back the lab reads stored bars: as long as the store keeps them (``Store.record_intraday_bars`` keep_days).
# Until 2026-12-03 it read the newest 5,000 bars only (about 64 sessions), so the history never grew past that.
HISTORY_DAYS = 400


@dataclass
class Day:
    day: date
    bars: list[IntradayBar]
    prev_close: Optional[float]
    t: list[time] = field(default_factory=list)       # New York bar start times
    vwap: list[float] = field(default_factory=list)
    atr: list[Optional[float]] = field(default_factory=list)
    ema9: list[float] = field(default_factory=list)


def sessions(bars: Sequence[IntradayBar]) -> list[Day]:
    """Group bars into New York regular sessions, oldest first, with VWAP, ATR(14, carried across days) and EMA9."""
    ok = sorted((b for b in bars if b.close > 0 and b.high >= b.low and math.isfinite(b.close)), key=lambda b: b.ts)
    by: dict[date, list[IntradayBar]] = {}
    for b in ok:
        lt = b.ts.astimezone(NY)
        if SESSION_OPEN <= lt.time() < SESSION_CLOSE:
            by.setdefault(lt.date(), []).append(b)
    out: list[Day] = []
    trs: list[float] = []
    prev: Optional[float] = None
    ema: Optional[float] = None
    for d in sorted(by):
        bs = by[d]
        day = Day(d, bs, prev)
        pv = vol = 0.0
        last = prev
        for b in bs:
            day.t.append(b.ts.astimezone(NY).time())
            typ = (b.high + b.low + b.close) / 3
            pv += typ * max(b.volume, 0.0)
            vol += max(b.volume, 0.0)
            day.vwap.append(pv / vol if vol > 0 else typ)
            trs.append(max(b.high - b.low, abs(b.high - last) if last else 0.0, abs(b.low - last) if last else 0.0))
            day.atr.append(sum(trs[-ATR_BARS:]) / ATR_BARS if len(trs) >= ATR_BARS else None)
            ema = b.close if ema is None else ema + (b.close - ema) * 2 / 10
            day.ema9.append(ema)
            last = b.close
        prev = bs[-1].close
        out.append(day)
    return out


# ------------------------------------------------------------------ setups: (day, i) -> +1 long, -1 short, 0 none
def _in_window(d: Day, i: int) -> bool:
    return ENTRY_FROM <= d.t[i] <= ENTRY_UNTIL


def ema9_vwap(d: Day, i: int) -> int:
    """The live short-term lanes' signal (control): EMA9 crosses VWAP, the bar closes on that side."""
    if i < 1:
        return 0
    up = d.ema9[i - 1] <= d.vwap[i - 1] and d.ema9[i] > d.vwap[i] and d.bars[i].close > d.vwap[i]
    dn = d.ema9[i - 1] >= d.vwap[i - 1] and d.ema9[i] < d.vwap[i] and d.bars[i].close < d.vwap[i]
    return 1 if up else -1 if dn else 0


def _opening_range(d: Day) -> Optional[tuple[float, float, int]]:
    idx = [k for k, t in enumerate(d.t) if t < time(10, 0)]
    if len(idx) < 4:
        return None
    return max(d.bars[k].high for k in idx), min(d.bars[k].low for k in idx), idx[-1]


def orb30(d: Day, i: int) -> int:
    """Opening-range breakout: the first close beyond the 09:30-10:00 high or low, before 14:00."""
    rng = _opening_range(d)
    if rng is None or i <= rng[2] or d.t[i] > time(14, 0):
        return 0
    hi, lo, last = rng
    prev = [b.close for b in d.bars[last + 1:i]]
    if d.bars[i].close > hi and all(c <= hi for c in prev):
        return 1
    if d.bars[i].close < lo and all(c >= lo for c in prev):
        return -1
    return 0


def vwap_pullback(d: Day, i: int) -> int:
    """Trend-day pullback: price has held one side of a VWAP that is moving its way; a bar tags VWAP and closes back."""
    if i < 12:
        return 0
    b, v = d.bars[i], d.vwap[i]
    rising, falling = d.vwap[i] > d.vwap[i - 12], d.vwap[i] < d.vwap[i - 12]
    above = all(d.bars[k].close > d.vwap[k] for k in range(i - 6, i))
    below = all(d.bars[k].close < d.vwap[k] for k in range(i - 6, i))
    if rising and above and b.low <= v < b.close:
        return 1
    if falling and below and b.high >= v > b.close:
        return -1
    return 0


def vwap_reversion(d: Day, i: int) -> int:
    """Stretch fade: a close more than 2 ATR away from VWAP is bet back toward it."""
    a = d.atr[i]
    if not a:
        return 0
    gap = d.bars[i].close - d.vwap[i]
    return -1 if gap > 2 * a else 1 if gap < -2 * a else 0


def gap_go(d: Day, i: int) -> int:
    """Gap and go: a gap of 0.5% or more whose first half hour held the gap's direction; enter at 10:00."""
    if d.prev_close is None or d.t[i] != time(9, 55):
        return 0
    g = d.bars[0].open / d.prev_close - 1
    if abs(g) < 0.005:
        return 0
    held = (d.bars[i].close - d.bars[0].open) * g > 0
    return (1 if g > 0 else -1) if held else 0


def gap_fade(d: Day, i: int) -> int:
    """Gap fade: a gap of 0.5% or more whose first half hour moved against it; bet on the gap closing, at 10:00."""
    if d.prev_close is None or d.t[i] != time(9, 55):
        return 0
    g = d.bars[0].open / d.prev_close - 1
    if abs(g) < 0.005:
        return 0
    against = (d.bars[i].close - d.bars[0].open) * g < 0
    return (-1 if g > 0 else 1) if against else 0


def prior_day_break(d: Day, i: int, prior: dict[date, tuple[float, float]]) -> int:
    """The first close beyond yesterday's high (long) or low (short), from 10:00."""
    p = prior.get(d.day)
    if p is None or i < 1:
        return 0
    hi, lo = p
    if d.bars[i].close > hi >= d.bars[i - 1].close:
        return 1
    if d.bars[i].close < lo <= d.bars[i - 1].close:
        return -1
    return 0


def late_momentum(d: Day, i: int) -> int:
    """Power hour: at 15:00, a day up 0.5% or more from the open and above VWAP is bought to the close (mirror short)."""
    if d.t[i] != time(14, 55):
        return 0
    r = d.bars[i].close / d.bars[0].open - 1
    if r >= 0.005 and d.bars[i].close > d.vwap[i]:
        return 1
    if r <= -0.005 and d.bars[i].close < d.vwap[i]:
        return -1
    return 0


@dataclass(frozen=True)
class Setup:
    name: str
    description: str
    signal: Callable[..., int]
    stop_atr: float
    target_atr: float
    max_bars: int                 # time stop, in 5-minute bars (flat at 15:50 regardless)
    uses_prior: bool = False      # signal(d, i, ctx) with ctx = prepare(days) (default: yesterday's high and low)
    window: bool = True           # signals only between ENTRY_FROM and ENTRY_UNTIL
    prepare: Optional[Callable[[Sequence[Day]], Any]] = None
    exit_fn: Optional[Callable[..., Optional[tuple[int, float, str]]]] = None  # (exit bar, price, reason), replaces ATR exits
    symbols: Optional[tuple[str, ...]] = None   # only these names (published strategies: their own instruments)
    combined: bool = False        # judged long and short together, as published
    null: str = "timing"          # random baseline: "timing" (random bars) or "direction" (same entries, random side)
    source: Optional[str] = None  # where the rules come from


SETUPS: tuple[Setup, ...] = (
    Setup("ema9-vwap", "Live short-term signal (control): EMA9 crosses VWAP", ema9_vwap, 1.5, 3.0, 24),
    Setup("orb-30", "Opening-range (first 30 min) breakout", orb30, 1.5, 3.0, 48),
    Setup("vwap-pullback", "Trend day: pullback to a VWAP moving with the trend", vwap_pullback, 1.0, 2.0, 24),
    Setup("vwap-reversion", "Stretch of 2 ATR from VWAP, bet back toward it", vwap_reversion, 1.5, 2.0, 12),
    Setup("gap-go", "Gap of 0.5%+ that held its direction for 30 min", gap_go, 2.0, 4.0, 60, window=False),
    Setup("gap-fade", "Gap of 0.5%+ that reversed in the first 30 min", gap_fade, 2.0, 3.0, 60, window=False),
    Setup("prior-day-break", "First close beyond yesterday's high or low", prior_day_break, 1.5, 3.0, 36, uses_prior=True),
    Setup("late-momentum", "Up or down 0.5%+ on the day at 15:00, ride to the close", late_momentum, 1.5, 3.0, 11),
)



# ------------------------------------------------------------------ published strategies (rules as written by their authors)
def orb5_signal(d: Day, i: int) -> int:
    """Zarattini & Aziz (2023), 5-minute ORB: the first 5-minute bar's direction, entered at 09:35; a doji takes nothing."""
    if i != 0 or not d.bars:  # only the first bar is needed: live, the entry is at 09:35 when it has just closed
        return 0
    b = d.bars[0]
    if abs(b.close - b.open) <= b.open * 0.0001:
        return 0
    return 1 if b.close > b.open else -1


def orb5_exit(d: Day, i: int, side: int, ctx: Any, entry: float) -> Optional[tuple[int, float, str]]:
    """Stop at the first bar's low (long) or high (short); target 10 times that risk; otherwise out at the close."""
    stop = d.bars[0].low if side > 0 else d.bars[0].high
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    target = entry + side * 10 * risk
    for k in range(i + 1, len(d.bars)):
        b = d.bars[k]
        if (side > 0 and b.low <= stop) or (side < 0 and b.high >= stop):
            return k, stop, "stop"
        if (side > 0 and b.high >= target) or (side < 0 and b.low <= target):
            return k, target, "target"
    return len(d.bars) - 1, d.bars[-1].close, "close"


def noise_prepare(days: Sequence[Day]) -> dict[date, dict[time, float]]:
    """Per day and bar time, the mean absolute move from the open to that time over the previous 14 sessions."""
    out: dict[date, dict[time, float]] = {}
    for n in range(14, len(days)):
        moves: dict[time, list[float]] = {}
        for d in days[n - 14:n]:
            o = d.bars[0].open
            for t, b in zip(d.t, d.bars):
                moves.setdefault(t, []).append(abs(b.close / o - 1))
        out[days[n].day] = {t: sum(v) / len(v) for t, v in moves.items() if len(v) >= 10}
    return out


def _noise_bounds(d: Day, k: int, ctx: Any) -> Optional[tuple[float, float]]:
    sig = (ctx or {}).get(d.day, {}).get(d.t[k])
    if sig is None:
        return None
    o = d.bars[0].open
    pc = d.prev_close if d.prev_close else o
    return max(o, pc) * (1 + sig), min(o, pc) * (1 - sig)


def _half_hour_check(t: time) -> bool:
    """A bar that ENDS on the hour or half hour (starts at :25 or :55)."""
    return t.minute in (25, 55)


def noise_signal(d: Day, i: int, ctx: Any) -> int:
    """Zarattini, Aziz & Barbon (2024): at each HH:00 / HH:30 from 10:00 to 15:30, a close above the upper noise boundary
    goes long, below the lower one goes short."""
    if not _half_hour_check(d.t[i]) or not (time(9, 55) <= d.t[i] <= time(15, 25)):
        return 0
    bounds = _noise_bounds(d, i, ctx)
    if bounds is None:
        return 0
    up, lo = bounds
    c = d.bars[i].close
    return 1 if c > up else -1 if c < lo else 0


def noise_exit(d: Day, i: int, side: int, ctx: Any, entry: float) -> Optional[tuple[int, float, str]]:
    """VWAP variant of the trailing stop, checked at each half hour: a long exits when the close falls below the higher of
    the upper boundary and VWAP (a short: above the lower of the lower boundary and VWAP). Otherwise out at the close."""
    for k in range(i + 1, len(d.bars)):
        if not _half_hour_check(d.t[k]):
            continue
        bounds = _noise_bounds(d, k, ctx)
        if bounds is None:
            continue
        up, lo = bounds
        c = d.bars[k].close
        if side > 0 and c < max(up, d.vwap[k]):
            return k, c, "trail"
        if side < 0 and c > min(lo, d.vwap[k]):
            return k, c, "trail"
    return len(d.bars) - 1, d.bars[-1].close, "close"


PUBLISHED: tuple[Setup, ...] = (
    Setup("orb5-qqq", "5-minute opening-range breakout, both ways, 10R target, out at the close", orb5_signal, 0, 0, 78,
          window=False, exit_fn=orb5_exit, symbols=("QQQ", "SPY"), combined=True, null="direction",
          source="Zarattini & Aziz (2023), Can Day Trading Really Be Profitable?, SSRN 4416622"),
    Setup("noise-momentum-spy", "Intraday momentum out of the 14-day noise area, VWAP trailing stop, out at the close",
          noise_signal, 0, 0, 78, window=False, prepare=noise_prepare, exit_fn=noise_exit, symbols=("SPY", "QQQ"),
          combined=True, null="direction",
          source="Zarattini, Aziz & Barbon (2024), Beat the Market, Swiss Finance Institute RP 24-97"),
)

# ------------------------------------------------------------------ simulation
def _hurdles(held_bars: int) -> dict[str, float]:
    return {k: fixed + per_hour * held_bars * 5 / 60 for k, (fixed, per_hour) in OPTION_BARS.items()}


def simulate(d: Day, i: int, side: int, st: Setup, ctx: Any = None) -> Optional[dict[str, Any]]:
    """Enter at bar i's close; exit by the setup's own rule, or else on a later bar's ATR stop or target, the time stop,
    or 15:50. None when the exit cannot be set (no ATR, no risk)."""
    if st.exit_fn is not None:
        entry = d.bars[i].close * (1 + side * SLIPPAGE_PCT / 100)
        got = st.exit_fn(d, i, side, ctx, d.bars[i].close)
        if got is None:
            return None
        k, px, reason = got
        exit_ = px * (1 - side * SLIPPAGE_PCT / 100)
        hurdles = _hurdles(k - i)
        return {"ret_pct": side * (exit_ / entry - 1) * 100, "bars": k - i, "reason": reason, "exit_index": k,
                "hurdle_pct": hurdles["0-2 DTE"], "hurdles": hurdles}
    a = d.atr[i]
    if not a or a <= 0:
        return None
    entry = d.bars[i].close * (1 + side * SLIPPAGE_PCT / 100)
    stop, target = entry - side * st.stop_atr * a, entry + side * st.target_atr * a
    k = i
    reason, px = "flat", d.bars[i].close
    while k + 1 < len(d.bars):
        k += 1
        b = d.bars[k]
        if (side > 0 and b.low <= stop) or (side < 0 and b.high >= stop):
            reason, px = "stop", stop
            break
        if (side > 0 and b.high >= target) or (side < 0 and b.low <= target):
            reason, px = "target", target
            break
        px = b.close
        if d.t[k] >= FLAT_AT:
            reason = "flat"
            break
        if k - i >= st.max_bars:
            reason = "time"
            break
    exit_ = px * (1 - side * SLIPPAGE_PCT / 100)
    ret = side * (exit_ / entry - 1) * 100
    held = k - i
    hurdles = _hurdles(held)
    return {"ret_pct": ret, "bars": held, "reason": reason, "exit_index": k, "hurdle_pct": hurdles["0-2 DTE"], "hurdles": hurdles}


def _prior_hilo(days: Sequence[Day]) -> dict[date, tuple[float, float]]:
    return {days[n].day: (max(b.high for b in days[n - 1].bars), min(b.low for b in days[n - 1].bars))
            for n in range(1, len(days))}


def context_for(days: Sequence[Day], st: Setup) -> Any:
    if st.prepare is not None:
        return st.prepare(days)
    return _prior_hilo(days) if st.uses_prior else None


def trades_for(symbol: str, days: Sequence[Day], st: Setup) -> list[dict[str, Any]]:
    ctx = context_for(days, st)
    out = []
    for d in days:
        i, busy_until = 0, -1
        while i < len(d.bars):
            if i > busy_until and (not st.window or _in_window(d, i)):
                side = st.signal(d, i, ctx) if (st.uses_prior or st.prepare) else st.signal(d, i)
                if side:
                    tr = simulate(d, i, side, st, ctx)
                    if tr is not None:
                        out.append({**tr, "symbol": symbol, "day": d.day, "side": side, "i": i, "at": d.t[i].strftime("%H:%M")})
                        busy_until = tr["exit_index"]
            i += 1
    return out


# ------------------------------------------------------------------ statistics
def summarize(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    rets = sorted(t["ret_pct"] for t in trades)
    gains, losses = sum(r for r in rets if r > 0), -sum(r for r in rets if r < 0)
    trim = rets[:-3] if n > 3 else []
    return {"trades": n, "days": len({t["day"] for t in trades}),
            "win_rate_pct": round(sum(r > 0 for r in rets) / n * 100, 1) if n else None,
            "mean_pct": round(sum(rets) / n, 4) if n else None,
            "profit_factor": round(gains / losses, 2) if losses > 0 else (None if not gains else 999.0),
            "mean_without_top3_pct": round(sum(trim) / len(trim), 4) if trim else None,
            "mean_hurdle_pct": round(sum(t["hurdle_pct"] for t in trades) / n, 4) if n else None,
            "mean_hurdles_pct": {k: round(sum(t["hurdles"][k] for t in trades) / n, 4) for k in OPTION_BARS} if n else None,
            "mean_minutes": round(sum(t["bars"] for t in trades) / n * 5, 1) if n else None}


def repeats_for(alpha: float) -> int:
    """Random runs needed so a setup that beats every run gets p = 1/(n+1), well under ``alpha``.

    Fixed 2026-12-02 after the first real run: 200 runs gave a smallest possible p of 0.005, above the Bonferroni bar of
    0.0028, so no setup could pass whatever its result. The bar itself (alpha) is unchanged."""
    return max(REPEATS, math.ceil(P_RESOLUTION / alpha))


def random_baseline(by_symbol: dict[str, list[Day]], st: Setup, mine: Sequence[dict[str, Any]], seed: int,
                    repeats: int = REPEATS) -> dict[str, Any]:
    """The setup's trades against chance. ``timing`` null: as many random entries per symbol and direction at random bars
    10:00-15:00, same exits. ``direction`` null: the same entries and exits with a coin-flip direction."""
    if not mine:
        return {"repeats": 0, "mean_pct": None, "p_value": None, "null": st.null}
    if st.null == "direction":
        days = {(s, d.day): d for s, ds in by_symbol.items() for d in ds}
        ctxs = {s: context_for(ds, st) for s, ds in by_symbol.items()}
        rng, means = random.Random(seed), []
        for _ in range(repeats):
            rets = []
            for t in mine:
                tr = simulate(days[(t["symbol"], t["day"])], t["i"], rng.choice((1, -1)), st, ctxs[t["symbol"]])
                if tr is not None:
                    rets.append(tr["ret_pct"])
            means.append(sum(rets) / len(rets) if rets else 0.0)
        mine_mean = sum(t["ret_pct"] for t in mine) / len(mine)
        return {"repeats": repeats, "null": "direction", "mean_pct": round(sum(means) / len(means), 4),
                "p_value": round((1 + sum(m >= mine_mean for m in means)) / (repeats + 1), 5)}
    need: dict[tuple[str, int], int] = {}
    for t in mine:
        need[(t["symbol"], t["side"])] = need.get((t["symbol"], t["side"]), 0) + 1
    slots = {s: [(d, i) for d in days for i in range(len(d.bars)) if _in_window(d, i) and d.atr[i]] for s, days in by_symbol.items()}
    ctxs = {s: context_for(ds, st) for s, ds in by_symbol.items()}
    rng, means = random.Random(seed), []
    for _ in range(repeats):
        rets = []
        for (sym, side), k in need.items():
            pool = slots.get(sym) or []
            for d, i in (rng.sample(pool, k) if len(pool) >= k else pool):
                tr = simulate(d, i, side, st, ctxs.get(sym))
                if tr is not None:
                    rets.append(tr["ret_pct"])
        means.append(sum(rets) / len(rets) if rets else 0.0)
    mine_mean = sum(t["ret_pct"] for t in mine) / len(mine)
    return {"repeats": repeats, "null": "timing", "mean_pct": round(sum(means) / len(means), 4),
            "p_value": round((1 + sum(m >= mine_mean for m in means)) / (repeats + 1), 5)}


def evaluate(bars: dict[str, Sequence[IntradayBar]], fictional: bool, setups: Optional[Sequence[Setup]] = None) -> dict[str, Any]:
    setups = tuple(SETUPS + PUBLISHED) if setups is None else tuple(setups)
    by_symbol = {s: sessions(b) for s, b in bars.items()}
    by_symbol = {s: d for s, d in by_symbol.items() if len(d) >= 5}
    all_days = sorted({d.day for ds in by_symbol.values() for d in ds})
    split = all_days[int(len(all_days) * (1 - HOLDOUT_FRACTION))] if all_days else None
    tried = sum(1 if st.combined else 2 for st in setups)
    alpha = ALPHA / tried
    results = []
    for n, st in enumerate(setups):
        names = {s: ds for s, ds in by_symbol.items() if st.symbols is None or s in st.symbols}
        trades = [t for s, ds in names.items() for t in trades_for(s, ds, st)]
        groups = [((1, -1), "long and short (as published)")] if st.combined else [((1,), "long (calls)"), ((-1,), "short (puts)")]
        for g, (sides, label) in enumerate(groups):
            tr = sorted((t for t in trades if t["side"] in sides), key=lambda t: (t["day"], t["symbol"], t["at"]))
            choose = [t for t in tr if split and t["day"] < split]
            hold = [t for t in tr if split and t["day"] >= split]
            a, c, h = summarize(tr), summarize(choose), summarize(hold)
            base = random_baseline(names, st, hold, seed=7000 + 2 * n + g, repeats=repeats_for(alpha))
            bars_ = h["mean_hurdles_pct"] or {}
            instrument = min(bars_, key=bars_.get) if bars_ else None
            why = []
            if h["trades"] < MIN_HOLDOUT_TRADES or h["days"] < MIN_HOLDOUT_DAYS:
                why.append(f"holdout too small ({h['trades']} trades on {h['days']} days; need {MIN_HOLDOUT_TRADES} on {MIN_HOLDOUT_DAYS})")
            else:
                if instrument is None or (h["mean_pct"] or 0) <= bars_[instrument]:
                    why.append(f"holdout mean {h['mean_pct']}% does not clear the cheapest options cost bar "
                               f"({instrument} {bars_.get(instrument)}%)")
                if not (h["profit_factor"] or 0) > MIN_PF_HOLDOUT:
                    why.append(f"holdout profit factor {h['profit_factor']} not above {MIN_PF_HOLDOUT}")
                if base["p_value"] is None or base["p_value"] > alpha:
                    why.append(f"does not beat the random-{st.null} baseline (p {base['p_value']}, bar {alpha:.4f})")
            if (a["mean_without_top3_pct"] or 0) <= 0:
                why.append("not positive without its three best trades")
            results.append({"setup": st.name, "direction": label, "description": st.description, "source": st.source,
                            "symbols": sorted(names), "option": instrument,
                            "exits": {"stop_atr": st.stop_atr, "target_atr": st.target_atr, "max_minutes": st.max_bars * 5}
                            if st.exit_fn is None else "as published",
                            "all": a, "choose": c, "holdout": h, "random_holdout": base,
                            "verdict": "CANDIDATE" if not why else "REJECTED", "reasons": why})
    results.sort(key=lambda r: (r["verdict"] != "CANDIDATE", -(r["holdout"]["mean_pct"] or -99)))
    return {"fictional": fictional, "generated_at": utcnow().isoformat(), "symbols": sorted(by_symbol),
            "sessions": len(all_days), "from": all_days[0].isoformat() if all_days else None,
            "to": all_days[-1].isoformat() if all_days else None, "holdout_from": split.isoformat() if split else None,
            "tried": tried, "alpha_per_setup": round(alpha, 5), "random_runs": repeats_for(alpha), "candidates": sum(r["verdict"] == "CANDIDATE" for r in results),
            "results": results,
            "note": ("FICTIONAL data: these numbers mean nothing. " if fictional else "") +
                    "Underlying 5-minute bars, not option fills; the options cost bar is a declared rough estimate. "
                    "CANDIDATE means 'not refuted on this history', never 'has an edge'."}


# ------------------------------------------------------------------ data and running
def download_5m(symbol: str, days: int = DOWNLOAD_DAYS) -> list[IntradayBar]:
    """Research history only: the last ``days`` days of regular-session 5-minute bars from Yahoo (yfinance)."""
    import yfinance as yf

    frame = yf.download(symbol, period=f"{days}d", interval="5m", auto_adjust=False, progress=False, prepost=False)
    if getattr(frame.columns, "nlevels", 1) > 1:
        frame.columns = frame.columns.get_level_values(0)
    out = []
    for ts, o, h, l, c, v in zip(frame.index, frame["Open"].tolist(), frame["High"].tolist(), frame["Low"].tolist(),
                                 frame["Close"].tolist(), frame["Volume"].tolist()):
        vals = [float(x) for x in (o, h, l, c, v)]
        if any(not math.isfinite(x) for x in vals) or vals[3] <= 0:
            continue
        dt = ts.to_pydatetime()
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        out.append(IntradayBar(dt, *vals))
    return out


def load_bars(store: Any, symbols: Sequence[str], fictional: bool, downloader: Callable[[str], list[IntradayBar]] = download_5m,
              now: Optional[datetime] = None) -> tuple[dict[str, list[IntradayBar]], list[str]]:
    """Stored bars plus a fresh download per symbol (stored too, so the history grows). Errors are listed, never hidden."""
    bars, errors = {}, []
    for s in symbols:
        if not fictional:
            try:
                store.record_intraday_bars(s, downloader(s), False, now)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{s}: {type(exc).__name__}: {str(exc)[:80]}")
        rows = store.intraday_history_since(s, fictional, (now or utcnow()) - timedelta(days=HISTORY_DAYS))
        bars[s] = [IntradayBar(datetime.fromisoformat(r["ts"]), r["open"], r["high"], r["low"], r["close"], r["volume"]) for r in rows]
    return bars, errors


_RUN_LOCK = threading.Lock()


def run_and_store(store: Any, symbols: Sequence[str], fictional: bool, **kw: Any) -> dict[str, Any]:
    if not _RUN_LOCK.acquire(blocking=False):
        raise RuntimeError("an intraday lab run is already in progress")
    try:
        bars, errors = load_bars(store, symbols, fictional, **kw)
        rep = {**evaluate(bars, fictional), "data_errors": errors}
        store.set_state("intraday_lab_latest", json.dumps(rep, default=str))
        from . import lab_lanes  # promote / pause paper lanes from this run (owner 2026-12-02: the platform decides)

        rep["lab_lanes"] = lab_lanes.update(store, rep, utcnow())
        store.set_state("intraday_lab_latest", json.dumps(rep, default=str))
        return rep
    finally:
        _RUN_LOCK.release()
