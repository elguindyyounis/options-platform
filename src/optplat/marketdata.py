"""Market-data providers.

* ``DemoDataProvider``   - FICTIONAL, deterministic prices so the whole pipeline can run offline.
* ``StaticDataProvider`` - hand-set snapshots, for tests.
* ``YahooDataProvider``  - unofficial, delayed, research-only. Its quote times are never verified.
"""
from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional, Sequence

from .models import OptionContract, Quote, Right, utcnow


@dataclass(frozen=True)
class ChainRow:
    contract: OptionContract
    bid: float
    ask: float
    volume: Optional[int] = None
    open_interest: Optional[int] = None
    iv: Optional[float] = None
    last: Optional[float] = None  # last traded price, when the feed has it
    last_trade_at: Optional[datetime] = None  # display only: when the contract last traded (stale-quote hint)

    def to_quote(self, as_of: datetime, source: str, verified: bool) -> Quote:
        return Quote(self.contract, self.bid, self.ask, as_of, source, timestamp_verified=verified)


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    underlying: float
    closes: tuple[float, ...]
    rows: tuple[ChainRow, ...]
    as_of: datetime
    source: str
    timestamp_verified: bool
    fictional: bool = False


def snapshot_to_dict(snap: MarketSnapshot) -> dict[str, Any]:
    """JSON-safe form of a snapshot, for the recorder and for replay."""
    return {
        "symbol": snap.symbol,
        "underlying": snap.underlying,
        "closes": list(snap.closes),
        "as_of": snap.as_of.isoformat(),
        "source": snap.source,
        "timestamp_verified": snap.timestamp_verified,
        "fictional": snap.fictional,
        "rows": [
            {
                "contract": r.contract.to_dict(),
                "bid": r.bid,
                "ask": r.ask,
                "volume": r.volume,
                "open_interest": r.open_interest,
                "iv": r.iv,
                "last": r.last,
            }
            for r in snap.rows
        ],
    }


def snapshot_from_dict(d: dict[str, Any]) -> MarketSnapshot:
    return MarketSnapshot(
        symbol=d["symbol"],
        underlying=float(d["underlying"]),
        closes=tuple(float(c) for c in d["closes"]),
        rows=tuple(
            ChainRow(
                OptionContract.from_dict(r["contract"]),
                float(r["bid"]),
                float(r["ask"]),
                r.get("volume"),
                r.get("open_interest"),
                r.get("iv"),
                r.get("last"),
            )
            for r in d["rows"]
        ),
        as_of=datetime.fromisoformat(d["as_of"]),
        source=d["source"],
        timestamp_verified=bool(d["timestamp_verified"]),
        fictional=bool(d.get("fictional", False)),
    )


@dataclass(frozen=True)
class Bar:
    """One daily bar: enough to rank names by activity. Volume is shares, close is the unadjusted last price."""
    day: date
    close: float
    volume: float


@dataclass(frozen=True)
class IntradayBar:
    """One intraday bar. ``ts`` is the bar START in UTC; volume is shares."""
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def yahoo_period(months: int) -> str:
    """A period string Yahoo is documented to accept. Up to six months the 'Nmo' form is used (it is what the scanner
    already ran on); longer spans use the documented year forms, which round up rather than guess at '12mo'."""
    m = max(1, min(int(months), 24))
    if m <= 6:
        return f"{m}mo"
    return "1y" if m <= 12 else "2y"


class MarketDataProvider(ABC):
    name: str = "abstract"
    fictional: bool = False

    @abstractmethod
    def snapshot(self, symbol: str) -> MarketSnapshot:
        """Underlying history plus an option chain sample. Raise on failure; never fabricate."""

    @abstractmethod
    def quotes_for(self, contracts: Sequence[OptionContract]) -> list[Quote]:
        """Current quotes for specific contracts (used to keep held positions marked)."""

    def snapshot_window(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int = 4) -> MarketSnapshot:
        """Like ``snapshot`` but for the nearest ``max_expiries`` expirations between ``min_dte`` and ``max_dte`` days out.
        Used by the research lanes and the scanner, which need weekly expirations the trading snapshot skips.
        A provider that cannot do this falls back to its normal snapshot."""
        return self.snapshot(symbol)

    def daily_bars(self, symbols: Sequence[str], months: int = 2) -> dict[str, list[Bar]]:
        """Daily bars per symbol (about two months by default, more for swing research). Optional: raise if unsupported."""
        raise NotImplementedError(f"{self.name} cannot supply daily bars")

    def intraday_bars(self, symbol: str) -> list["IntradayBar"]:
        """Today's 5-minute bars for the underlying. Optional: raise if unsupported."""
        raise NotImplementedError(f"{self.name} cannot supply intraday bars")


# ---------------------------------------------------------------- Black-Scholes (demo only)
def _ncdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(spot: float, strike: float, t_years: float, vol: float, rate: float, right: Right) -> float:
    if t_years <= 0:
        return max(0.0, spot - strike) if right is Right.CALL else max(0.0, strike - spot)
    sqrt_t = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t_years) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t
    call = spot * _ncdf(d1) - strike * math.exp(-rate * t_years) * _ncdf(d2)
    if right is Right.CALL:
        return call
    return call - spot + strike * math.exp(-rate * t_years)


class DemoDataProvider(MarketDataProvider):
    """Synthetic market. The numbers are made up: use it to exercise the system, never to judge it."""

    name = "demo-synthetic"
    fictional = True

    def __init__(
        self,
        *,
        seed: int = 7,
        clock: Callable[[], datetime] = utcnow,
        vol: float = 0.30,
        rate: float = 0.04,
        bias: Optional[dict[str, float]] = None,
    ) -> None:
        self._seed = seed
        self._clock = clock
        self._vol = vol
        self._rate = rate
        self._bias = dict(bias if bias is not None else {"SPY": 0.004, "QQQ": -0.004})
        self._anchor = clock().date()
        self._rng = random.Random(seed)
        self._state: dict[str, list[float]] = {}

    def _closes(self, symbol: str) -> list[float]:
        if symbol not in self._state:
            rng = random.Random(f"{self._seed}:{symbol}")
            price = 50.0 + (sum(map(ord, symbol)) % 450)
            bias = self._bias.get(symbol, 0.0)
            closes: list[float] = []
            for _ in range(80):
                price *= math.exp(bias + 0.01 * rng.gauss(0, 1))
                closes.append(round(price, 2))
            self._state[symbol] = closes
        return self._state[symbol]

    def daily_bars(self, symbols: Sequence[str], months: int = 2) -> dict[str, list[Bar]]:
        """Fictional bars with made-up volume, for exercising the scanner. Deterministic per symbol."""
        today = self._clock().date()
        days: list[date] = []
        d = today
        want = 30 if months <= 2 else 21 * months
        while len(days) < want:
            if d.weekday() < 5:
                days.append(d)
            d -= timedelta(days=1)
        days.reverse()
        out: dict[str, list[Bar]] = {}
        for sym in symbols:
            rng = random.Random(f"{self._seed}:{sym}:bars")
            price = 50.0 + (sum(map(ord, sym)) % 450)
            base = 1_000_000 * (1 + sum(map(ord, sym)) % 40)
            bars = []
            for i, day in enumerate(days):
                price *= math.exp(0.012 * rng.gauss(0, 1))
                surge = 3.0 if (i == len(days) - 1 and sum(map(ord, sym)) % 7 == 0) else 1.0
                bars.append(Bar(day, round(price, 2), round(base * surge * (0.7 + 0.6 * rng.random()))))
            out[sym] = bars
        return out

    def intraday_bars(self, symbol: str) -> list[IntradayBar]:
        """Fictional 5-minute bars for the current session up to now. Deterministic per symbol and day."""
        from .market_clock import NY

        now = self._clock()
        local = now.astimezone(NY)
        day = local.date()
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        open_ts = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY).astimezone(timezone.utc)
        rng = random.Random(f"{self._seed}:{symbol}:{day.isoformat()}:intraday")
        price = 50.0 + (sum(map(ord, symbol)) % 450)
        drift = 0.0
        bars: list[IntradayBar] = []
        for i in range(78):  # 9:30 to 16:00 in 5-minute steps
            ts = open_ts + timedelta(minutes=5 * i)
            if ts + timedelta(minutes=5) > now:
                break
            drift = 0.8 * drift + 0.0006 * rng.gauss(0, 1)  # some persistence, so trends and crossings happen
            o = price
            price *= math.exp(drift + 0.0012 * rng.gauss(0, 1))
            hi, lo = max(o, price) * 1.0003, min(o, price) * 0.9997
            bars.append(IntradayBar(ts, round(o, 2), round(hi, 2), round(lo, 2), round(price, 2), float(round(20000 * (0.5 + rng.random())))))
        return bars

    def advance(self) -> None:
        """Move every known underlying one random step (call once per engine cycle)."""
        for closes in self._state.values():
            closes.append(round(closes[-1] * math.exp(0.012 * self._rng.gauss(0, 1)), 2))
            del closes[:-120]

    def _expiries(self) -> list[date]:
        out = []
        for days in (21, 42, 70, 105):
            d = self._anchor + timedelta(days=days)
            out.append(d + timedelta(days=(4 - d.weekday()) % 7))  # next Friday
        return out

    def _row(self, symbol: str, spot: float, expiry: date, right: Right, strike: float) -> Optional[ChainRow]:
        dte = (expiry - self._clock().date()).days
        if dte < 0 or strike <= 0:
            return None
        mid = max(0.05, bs_price(spot, strike, dte / 365, self._vol, self._rate, right))
        half = max(0.01, 0.03 * mid)
        bid = max(0.01, round(mid - half, 2))
        ask = round(mid + half, 2)
        m = abs(strike / spot - 1)
        volume = int(1500 * math.exp(-((m / 0.04) ** 2))) + 5
        oi = int(4000 * math.exp(-((m / 0.06) ** 2))) + 120
        h = sum(map(ord, f"{symbol}{expiry}{right.value}{strike}"))
        if m > 0.08 and h % 9 == 0:  # fictional fresh wing positioning, so the unusual scanner has low-OI cases to show
            volume, oi = 220 + (h * 7) % 400, h % 8
        # a fictional last trade near the ask, near the bid, or mid, so the buy/sell inference has all three to show
        last = (ask, bid, round((bid + ask) / 2, 2))[h % 3]
        return ChainRow(OptionContract(symbol, expiry, right, strike), bid, ask, volume, oi, self._vol, last)

    def snapshot(self, symbol: str) -> MarketSnapshot:
        return self._build(symbol, [e for e in self._expiries() if (e - self._clock().date()).days >= 7])

    def snapshot_window(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int = 4) -> MarketSnapshot:
        """Fictional weekly (Friday) expirations inside the window, plus today when the window starts at zero."""
        today = self._clock().date()
        days = [today + timedelta(days=n) for n in range(max(0, min_dte), max_dte + 1)]
        picks = [d for d in days if d.weekday() == 4 or (d == today and min_dte <= 0)]
        return self._build(symbol, picks[:max_expiries])

    def _build(self, symbol: str, expiries: Sequence[date]) -> MarketSnapshot:
        closes = self._closes(symbol)
        spot = closes[-1]
        now = self._clock()
        step = 5.0 if spot > 100 else 1.0
        base = round(spot / step) * step
        rows: list[ChainRow] = []
        for expiry in expiries:
            for k in range(-6, 7):
                for right in (Right.CALL, Right.PUT):
                    row = self._row(symbol, spot, expiry, right, base + k * step)
                    if row:
                        rows.append(row)
        return MarketSnapshot(symbol, spot, tuple(closes), tuple(rows), now, self.name, True, True)

    def quotes_for(self, contracts: Sequence[OptionContract]) -> list[Quote]:
        now = self._clock()
        out = []
        for c in contracts:
            spot = self._closes(c.underlying)[-1]
            row = self._row(c.underlying, spot, c.expiry, c.right, c.strike)
            if row:
                out.append(row.to_quote(now, self.name, True))
        return out


class StaticDataProvider(MarketDataProvider):
    """Returns whatever snapshots you set. Quote times follow the injected clock."""

    name = "static-test"

    def __init__(self, clock: Callable[[], datetime] = utcnow) -> None:
        self._clock = clock
        self._snaps: dict[str, MarketSnapshot] = {}

    def set_snapshot(self, snap: MarketSnapshot) -> None:
        self._snaps[snap.symbol] = snap

    def snapshot(self, symbol: str) -> MarketSnapshot:
        if symbol not in self._snaps:
            raise RuntimeError(f"No static snapshot for {symbol}")
        return replace(self._snaps[symbol], as_of=self._clock())

    def quotes_for(self, contracts: Sequence[OptionContract]) -> list[Quote]:
        now = self._clock()
        wanted = set(contracts)
        return [
            r.to_quote(now, self.name, s.timestamp_verified)
            for s in self._snaps.values()
            for r in s.rows
            if r.contract in wanted
        ]


# ---------------------------------------------------------------- Yahoo (unofficial)
def _num(value: Any) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _parse_time(value: Any) -> Optional[datetime]:
    """Best-effort timezone-aware UTC time from a pandas Timestamp, datetime or ISO string; unknown -> None."""
    try:
        if value is None:
            return None
        if hasattr(value, "to_pydatetime"):
            value = value.to_pydatetime()
        if isinstance(value, str):
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if not isinstance(value, datetime):
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def rows_from_records(records: Iterable[dict[str, Any]], symbol: str, expiry: date, right: Right) -> list[ChainRow]:
    """Map raw chain records (e.g. DataFrame.to_dict('records')) to rows. Bad rows are dropped, not repaired."""
    rows: list[ChainRow] = []
    for r in records:
        strike, bid, ask = _num(r.get("strike")), _num(r.get("bid")), _num(r.get("ask"))
        if strike is None or strike <= 0 or bid is None or ask is None or ask <= 0 or bid < 0 or bid > ask:
            continue
        volume, oi, iv = _num(r.get("volume")), _num(r.get("openInterest")), _num(r.get("impliedVolatility"))
        last = _num(r.get("lastPrice"))
        if iv is not None and not 0 < iv < 10:
            iv = None
        rows.append(
            ChainRow(
                OptionContract(symbol, expiry, right, strike),
                bid,
                ask,
                int(volume) if volume is not None else None,
                int(oi) if oi is not None else None,
                iv,
                last if last is not None and last > 0 else None,
                _parse_time(r.get("lastTradeDate")),
            )
        )
    return rows


class YahooDataProvider(MarketDataProvider):
    """Unofficial and delayed. Quote times are NOT verified, so the default risk policy rejects them."""

    name = "yahoo-unofficial"

    def __init__(self, *, max_expiries: int = 4, clock: Callable[[], datetime] = utcnow) -> None:
        self._max = max_expiries
        self._clock = clock

    def _chain_rows(self, ticker: Any, symbol: str, expiry: date) -> list[ChainRow]:
        chain = ticker.option_chain(expiry.isoformat())
        # Yahoo sometimes answers with no chain (or no calls / puts table) instead of an error. That is "no rows", which the
        # engine reports as an empty chain in plain words, not a crash ("'NoneType' object has no attribute 'to_dict'").
        calls, puts = getattr(chain, "calls", None), getattr(chain, "puts", None)
        out: list[ChainRow] = []
        if calls is not None:
            out += rows_from_records(calls.to_dict("records"), symbol, expiry, Right.CALL)
        if puts is not None:
            out += rows_from_records(puts.to_dict("records"), symbol, expiry, Right.PUT)
        return out

    def snapshot(self, symbol: str) -> MarketSnapshot:
        return self._read(symbol, 14, 180, self._max)

    def snapshot_window(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int = 4) -> MarketSnapshot:
        return self._read(symbol, min_dte, max_dte, max_expiries)

    def _read(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int) -> MarketSnapshot:
        import yfinance as yf  # optional dependency: pip install -e ".[yahoo]"

        ticker = yf.Ticker(symbol)
        history = ticker.history(period="6mo", interval="1d", auto_adjust=True)
        closes = [v for v in (_num(x) for x in history["Close"].tolist()) if v and v > 0]
        if len(closes) < 5:
            raise RuntimeError("No usable underlying price history")
        today = self._clock().date()
        expiries = []
        for e in ticker.options or []:
            d = date.fromisoformat(e)
            if min_dte <= (d - today).days <= max_dte:
                expiries.append(d)
        rows: list[ChainRow] = []
        for d in expiries[:max_expiries]:
            rows.extend(self._chain_rows(ticker, symbol, d))
        return MarketSnapshot(symbol, closes[-1], tuple(closes[-120:]), tuple(rows), self._clock(), self.name, False)

    def open_interest(self, symbol: str, expiries: Sequence[date]) -> dict[tuple[date, str, float], int]:
        """Prior-session open interest per (expiry, right, strike) for these expiries only. Exchanges publish open
        interest once a day, so this is the same figure a live feed would show; contracts Yahoo lacks are left out."""
        import yfinance as yf

        ticker = yf.Ticker(symbol)
        listed = set(ticker.options or [])
        out: dict[tuple[date, str, float], int] = {}
        for d in expiries:
            if d.isoformat() not in listed:
                continue
            for row in self._chain_rows(ticker, symbol, d):
                if row.open_interest is not None:
                    out[(d, row.contract.right.value, float(row.contract.strike))] = row.open_interest
        return out

    def daily_bars(self, symbols: Sequence[str], months: int = 2) -> dict[str, list[Bar]]:
        import yfinance as yf

        frame = yf.download(list(symbols), period=yahoo_period(months), interval="1d", group_by="ticker", auto_adjust=False,
                            progress=False, threads=True)
        out: dict[str, list[Bar]] = {}
        for sym in symbols:
            try:
                sub = frame[sym] if len(symbols) > 1 else frame
                bars = []
                for ts, close, vol in zip(sub.index, sub["Close"].tolist(), sub["Volume"].tolist()):
                    c, v = _num(close), _num(vol)
                    if c and c > 0 and v is not None and v >= 0:
                        bars.append(Bar(ts.date(), c, v))
                if bars:
                    out[sym] = bars
            except Exception:  # noqa: BLE001 - one symbol failing must not hide the others
                continue
        if not out:
            raise RuntimeError("Yahoo returned no usable daily bars")
        return out

    def intraday_bars(self, symbol: str) -> list[IntradayBar]:
        import yfinance as yf

        frame = yf.download(symbol, period="1d", interval="5m", auto_adjust=False, progress=False)
        if getattr(frame.columns, "nlevels", 1) > 1:
            frame.columns = frame.columns.get_level_values(0)
        out: list[IntradayBar] = []
        for ts, o, h, l, c, v in zip(frame.index, frame["Open"].tolist(), frame["High"].tolist(), frame["Low"].tolist(),
                                     frame["Close"].tolist(), frame["Volume"].tolist()):
            vals = [_num(x) for x in (o, h, l, c, v)]
            if any(x is None for x in vals) or vals[3] <= 0 or vals[4] < 0:
                continue
            dt = ts.to_pydatetime()
            dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
            out.append(IntradayBar(dt, vals[0], vals[1], vals[2], vals[3], vals[4]))
        if not out:
            raise RuntimeError(f"Yahoo returned no usable intraday bars for {symbol}")
        return out

    def quotes_for(self, contracts: Sequence[OptionContract]) -> list[Quote]:
        import yfinance as yf

        now = self._clock()
        wanted = set(contracts)
        out: list[Quote] = []
        for symbol, expiry in sorted({(c.underlying, c.expiry) for c in contracts}):
            for row in self._chain_rows(yf.Ticker(symbol), symbol, expiry):
                if row.contract in wanted:
                    out.append(row.to_quote(now, self.name, False))
        return out
