"""Intraday strategy lab: backtest pre-declared technical setups on 5-minute bars, both directions, before any paper trade.

Owner, 2026-12-02: "if you buy it at this time, using this strategy, can we be profitable on it?" — answered on the
underlying's own price history, with a held-back test period, a random-entry comparison and an options cost bar, instead
of choosing one signal and waiting weeks of paper trades to find out. Research only: nothing here places an order, opens
a lane trade or changes a rule. A setup that passes becomes a candidate for a new paper lane (owner decides).

Fixed before any result (2026-12-02):

* **Data.** Regular-session 5-minute bars (09:30-16:00 New York). Stored bars (``intraday_bars``) plus a download of the
  last 60 days (``yfinance``, research history only: orders and lane fills still use IBKR quotes). Downloaded bars are
  stored, so the history grows every run.
* **Setups.** ``SETUPS`` below, each long (calls) and short (puts), entry at the signal bar's close plus slippage, exits
  checked on later bars' high and low (stop before target, the pessimistic order), everything flat at 15:50. One open
  trade per symbol per setup. Stops and targets are in units of the 14-bar average true range (ATR) at entry.
* **Split.** The first 70% of the session days choose nothing; they are reported. The last 30% are the holdout.
* **Pass (CANDIDATE)**, all of: holdout has at least ``MIN_HOLDOUT_TRADES`` trades on ``MIN_HOLDOUT_DAYS`` days; holdout
  mean net move beats the options cost bar (``option_hurdle_pct``: spread plus time decay for the hold, in underlying
  terms); holdout profit factor above 1.1; the whole sample still positive without its three best trades; and the setup
  beats ``REPEATS`` random entries (same symbols, direction, exits and count, random bars 10:00-15:00) with p under
  0.05 divided by the number of setup-directions tried (Bonferroni).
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
REPEATS = 200
ALPHA = 0.05
# Options cost bar, in % of the underlying: a short-dated near-the-money option's round-trip spread (fixed part) plus its
# time decay while held (per hour). Rough, declared here, not fitted: ATM options lose roughly 0.05-0.1% of the
# underlying's price per hour in their last days; spreads add about 0.03% on liquid names.
OPTION_FIXED_PCT = 0.03
OPTION_PER_HOUR_PCT = 0.08
DOWNLOAD_DAYS = 60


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
    uses_prior: bool = False
    window: bool = True           # signals only between ENTRY_FROM and ENTRY_UNTIL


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


# ------------------------------------------------------------------ simulation
def simulate(d: Day, i: int, side: int, st: Setup) -> Optional[dict[str, Any]]:
    """Enter at bar i's close; exit on a later bar's stop or target, the time stop, or 15:50. None without an ATR."""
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
    return {"ret_pct": ret, "bars": held, "reason": reason, "exit_index": k,
            "hurdle_pct": OPTION_FIXED_PCT + OPTION_PER_HOUR_PCT * held * 5 / 60}


def _prior_hilo(days: Sequence[Day]) -> dict[date, tuple[float, float]]:
    return {days[n].day: (max(b.high for b in days[n - 1].bars), min(b.low for b in days[n - 1].bars))
            for n in range(1, len(days))}


def trades_for(symbol: str, days: Sequence[Day], st: Setup) -> list[dict[str, Any]]:
    prior = _prior_hilo(days) if st.uses_prior else {}
    out = []
    for d in days:
        i, busy_until = 0, -1
        while i < len(d.bars):
            if i > busy_until and (not st.window or _in_window(d, i)):
                side = st.signal(d, i, prior) if st.uses_prior else st.signal(d, i)
                if side:
                    tr = simulate(d, i, side, st)
                    if tr is not None:
                        out.append({**tr, "symbol": symbol, "day": d.day, "side": side, "at": d.t[i].strftime("%H:%M")})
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
            "mean_minutes": round(sum(t["bars"] for t in trades) / n * 5, 1) if n else None}


def random_baseline(by_symbol: dict[str, list[Day]], st: Setup, mine: Sequence[dict[str, Any]], seed: int) -> dict[str, Any]:
    """As many random entries as the setup made, per symbol and direction, at random bars 10:00-15:00, same exits."""
    if not mine:
        return {"repeats": 0, "mean_pct": None, "p_value": None}
    need: dict[tuple[str, int], int] = {}
    for t in mine:
        need[(t["symbol"], t["side"])] = need.get((t["symbol"], t["side"]), 0) + 1
    slots = {s: [(d, i) for d in days for i in range(len(d.bars)) if _in_window(d, i) and d.atr[i]] for s, days in by_symbol.items()}
    rng, means = random.Random(seed), []
    for _ in range(REPEATS):
        rets = []
        for (sym, side), k in need.items():
            pool = slots.get(sym) or []
            for d, i in (rng.sample(pool, k) if len(pool) >= k else pool):
                tr = simulate(d, i, side, st)
                if tr is not None:
                    rets.append(tr["ret_pct"])
        means.append(sum(rets) / len(rets) if rets else 0.0)
    mine_mean = sum(t["ret_pct"] for t in mine) / len(mine)
    return {"repeats": REPEATS, "mean_pct": round(sum(means) / len(means), 4),
            "p_value": round((1 + sum(m >= mine_mean for m in means)) / (REPEATS + 1), 4)}


def evaluate(bars: dict[str, Sequence[IntradayBar]], fictional: bool, setups: Sequence[Setup] = SETUPS) -> dict[str, Any]:
    by_symbol = {s: sessions(b) for s, b in bars.items()}
    by_symbol = {s: d for s, d in by_symbol.items() if len(d) >= 5}
    all_days = sorted({d.day for ds in by_symbol.values() for d in ds})
    split = all_days[int(len(all_days) * (1 - HOLDOUT_FRACTION))] if all_days else None
    tried = len(setups) * 2
    alpha = ALPHA / tried
    results = []
    for n, st in enumerate(setups):
        trades = [t for s, ds in by_symbol.items() for t in trades_for(s, ds, st)]
        for side, label in ((1, "long (calls)"), (-1, "short (puts)")):
            tr = sorted((t for t in trades if t["side"] == side), key=lambda t: (t["day"], t["symbol"], t["at"]))
            choose = [t for t in tr if split and t["day"] < split]
            hold = [t for t in tr if split and t["day"] >= split]
            a, c, h = summarize(tr), summarize(choose), summarize(hold)
            base = random_baseline(by_symbol, st, hold, seed=7000 + 2 * n + (side < 0))
            why = []
            if h["trades"] < MIN_HOLDOUT_TRADES or h["days"] < MIN_HOLDOUT_DAYS:
                why.append(f"holdout too small ({h['trades']} trades on {h['days']} days; need {MIN_HOLDOUT_TRADES} on {MIN_HOLDOUT_DAYS})")
            else:
                if (h["mean_pct"] or 0) <= (h["mean_hurdle_pct"] or 0):
                    why.append(f"holdout mean {h['mean_pct']}% does not clear the options cost bar {h['mean_hurdle_pct']}%")
                if not (h["profit_factor"] or 0) > MIN_PF_HOLDOUT:
                    why.append(f"holdout profit factor {h['profit_factor']} not above {MIN_PF_HOLDOUT}")
                if base["p_value"] is None or base["p_value"] > alpha:
                    why.append(f"does not beat random entries (p {base['p_value']}, bar {alpha:.4f})")
            if (a["mean_without_top3_pct"] or 0) <= 0:
                why.append("not positive without its three best trades")
            results.append({"setup": st.name, "direction": label, "description": st.description,
                            "exits": {"stop_atr": st.stop_atr, "target_atr": st.target_atr, "max_minutes": st.max_bars * 5},
                            "all": a, "choose": c, "holdout": h, "random_holdout": base,
                            "verdict": "CANDIDATE" if not why else "REJECTED", "reasons": why})
    results.sort(key=lambda r: (r["verdict"] != "CANDIDATE", -(r["holdout"]["mean_pct"] or -99)))
    return {"fictional": fictional, "generated_at": utcnow().isoformat(), "symbols": sorted(by_symbol),
            "sessions": len(all_days), "from": all_days[0].isoformat() if all_days else None,
            "to": all_days[-1].isoformat() if all_days else None, "holdout_from": split.isoformat() if split else None,
            "tried": tried, "alpha_per_setup": round(alpha, 5), "candidates": sum(r["verdict"] == "CANDIDATE" for r in results),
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
        rows = store.intraday_history(s, fictional, limit=5000)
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
        return rep
    finally:
        _RUN_LOCK.release()
