"""The platform's OWN IBKR market-data connection (owner decision 2026-11-30: never depend on the Options Alerter).

A read-only ``ib_async`` session to the local paper TWS (client id 72 by default), run on its own event-loop thread.
It answers the five requests ``IBKRDataProvider`` makes (health, snapshot, history, quotes, execution-quote) in the
same shapes the Alerter's service used, so every caller, budget and fallback in the platform works unchanged:

    IBKRDataProvider(transport=OwnIBKRFeed())

Read-only: no order method exists here, and the session is refused unless every managed account is a DU paper
account, the host is localhost and the port a paper port. Quotes are labelled ``LIVE_UNVERIFIED``; only
``execution-quote`` can verify one, by matching the live bid/ask with IBKR's own timestamped BID_ASK record (historical
ticks) within ``VERIFY_MAX_AGE_S``. Historical requests are paced inside IBKR's limit (60 per 10 minutes).
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import concurrent.futures
import re
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from .broker.ibkr import ALERTER_CLIENT_IDS, ALLOWED_PAPER_PORTS, LoopThread, is_paper_account
from .market_clock import CLOSE, EARLY_CLOSE, EARLY_CLOSES, HOLIDAYS, NY, OPEN, is_open

DEFAULT_FEED_CLIENT_ID = 72
FEED_CALL_TIMEOUT_S = 40.0
CONNECT_CALL_TIMEOUT_S = 75.0
# Circuit breaker (2026-12-01): each call has a timeout but their sum did not, so a session that stayed connected
# while IBKR stopped answering stretched one engine cycle to 15+ minutes and was never replaced. After this many
# timeouts in a row the feed drops the session and fails fast for BREAKER_OPEN_S; callers use their fallback, the
# next request after that reconnects. Fail-closed: nothing here makes data count as verified.
BREAKER_TIMEOUTS = 2
BREAKER_OPEN_S = 60.0
_TIMEOUTS = (TimeoutError, concurrent.futures.TimeoutError, asyncio.TimeoutError)
HIST_PER_10_MIN = 55          # IBKR allows 60 historical requests per 10 minutes; keep a margin
HIST_MIN_GAP_S = 0.6
VERIFY_MAX_AGE_S = 5.0
# Read-only futures data check (owner 2026-12-05): which CME micro futures the probe may ask about, and the IBKR error
# codes that mean the login lacks a live subscription (354 not subscribed; 10089/10090/10091/10168 delayed or partial).
FUTURES_PROBE_SYMBOLS = frozenset({"MES", "MNQ"})
NOT_SUBSCRIBED_CODES = frozenset({354, 10089, 10090, 10091, 10168})
PRICE_TOLERANCE = 0.005
TARGET_DTES = (14, 35, 70, 180)
STRIKES_PER_EXPIRY = 3
STRIKE_CANDIDATES = 12        # nearest union strikes tried per expiry (each a cached one-contract check)
INTRADAY_TTL_S, CHAIN_TTL_S, STRIKES_TTL_S = 60, 3600, 3600
STREAM_WAIT_S = 3.0           # longest a brief quote stream waits for every bid and ask (then the snapshot fallback)
STREAM_GREEKS_S = 1.5         # once quotes are in, how long an option may still wait for IBKR's model greeks (IV)
STREAM_BATCH = 40             # contracts streamed at once (IBKR allows ~100 market data lines per session)


def _finite(v: Any) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _has_quote(t: Any, contract: Any = None) -> bool:
    """A bid and an ask, and for an option also IBKR's day volume (2026-12-02: a stream cut before the volume tick
    made every contract fail the volume filter as "not reported", which blocked all main-account entries)."""
    if t is None or not (_finite(getattr(t, "bid", None)) and _finite(getattr(t, "ask", None))):
        return False
    return getattr(contract, "secType", "") != "OPT" or _finite(getattr(t, "volume", None))


async def _stream_quotes(ib: Any, contracts: list, wait_s: float) -> list:
    """Subscribe, wait until every contract has a bid and an ask (options: and model greeks, briefly), unsubscribe."""
    import asyncio
    loop = asyncio.get_running_loop()
    tickers = [ib.reqMktData(c, "", False, False) for c in contracts]
    start = loop.time()
    try:
        while loop.time() - start < wait_s:
            quoted = all(_has_quote(t, c) for c, t in zip(contracts, tickers))
            greeks = all(getattr(c, "secType", "") != "OPT" or getattr(t, "modelGreeks", None) is not None
                         for c, t in zip(contracts, tickers))
            if quoted and (greeks or loop.time() - start >= STREAM_GREEKS_S):
                break
            await asyncio.sleep(0.1)
    finally:
        for c in contracts:
            try:
                ib.cancelMktData(c)
            except Exception:  # noqa: BLE001 - a line that is already gone
                pass
    return tickers
# Daily bars only change once a day. A year of them is kept until a session closes (then fetched once more for the final
# bar), and refreshed at most every DAILY_SESSION_REFRESH_S while the market is open (today's bar is still forming).
# They are also kept on disk (OPTPLAT_IBKR_CACHE_DIR), so a restart does not fetch every name again.
DAILY_SESSION_REFRESH_S = 7200
CLOSE_SETTLE_S = 900          # IBKR's final daily bar is settled a few minutes after the close
_SAFE_SYMBOL = re.compile(r"^[A-Z0-9.\-]{1,12}$")


def last_settled_close(now: datetime) -> datetime:
    """The most recent regular-session close (plus CLOSE_SETTLE_S) at or before ``now``. Daily bars fetched before it
    are missing a completed bar."""
    local = now.astimezone(NY)
    for back in range(0, 15):
        day = local.date() - timedelta(days=back)
        if day.weekday() >= 5 or day in HOLIDAYS.get(day.year, frozenset()):
            continue
        close = EARLY_CLOSE if day in EARLY_CLOSES.get(day.year, frozenset()) else CLOSE
        settled = datetime.combine(day, close, NY) + timedelta(seconds=CLOSE_SETTLE_S)
        if settled <= local:
            return settled.astimezone(timezone.utc)
    return now - timedelta(days=15)


class FeedError(RuntimeError):
    """The feed could not answer. Callers (and the Yahoo fallback) treat this as 'no IBKR data'."""


def _num(x: Any) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v >= 0 else None


def _iso_day(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


class OwnIBKRFeed:
    """Callable like the old HTTP transport: ``feed(resource, params, timeout=...) -> dict``."""

    # Platform request tiers for this connection (see ibkr_data.TIER_LIMITS). It is not shared with the Alerter, so the
    # old 27-of-30 share no longer applies; the total stays under HIST_PER_10_MIN, which this feed enforces anyway.
    budget_limits = {"trade": 50, "lanes": 40, "research": 24}
    # The tiers above are checked against what this feed really sent to IBKR (``historical_used``), and a request the
    # feed can answer from its cache (``would_spend`` False) costs nothing and is never held.
    counts_real_cost = True
    intraday_share = 20       # 5-minute-bar fetches per 10 minutes (the Alerter's shared service allowed 12)
    daily_budget = 20         # new daily-bar fetches per 10 minutes for daily_bars() (was 15)

    def __init__(self, *, ib: Any = None, api: Any = None, runner: Optional[Callable[..., Any]] = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 monotonic: Callable[[], float] = time.monotonic, cache_dir: Optional[str] = None) -> None:
        self.host = os.environ.get("IBKR_HOST", "127.0.0.1")
        self.port = int(os.environ.get("IBKR_PAPER_PORT", "7497"))
        self.client_id = int(os.environ.get("IBKR_DATA_CLIENT_ID", DEFAULT_FEED_CLIENT_ID))
        if self.host not in ("localhost", "127.0.0.1"):
            raise ValueError("IBKR host must be local")
        if self.port not in ALLOWED_PAPER_PORTS:
            raise ValueError("IBKR paper-only port required (7497/4002)")
        if self.client_id in ALERTER_CLIENT_IDS or self.client_id == 71:
            raise ValueError(f"IBKR client id {self.client_id} is taken (Alerter, or the platform's order client 71)")
        self._ib, self._api, self._runner = ib, api, runner
        self._clock, self._mono = clock, monotonic
        self._lock = threading.RLock()
        self._cache: dict[Any, tuple[float, Any]] = {}
        self._daily: dict[str, tuple[datetime, dict]] = {}   # symbol -> (fetched at, UTC; the history answer)
        where = cache_dir if cache_dir is not None else os.environ.get("OPTPLAT_IBKR_CACHE_DIR", "")
        self._cache_dir = Path(where) if where else None
        self._hist: deque[float] = deque()
        self._last_hist = -1e9
        self._verified = False
        self.state = "NOT_CONNECTED"
        self.stage = ""
        self.last_error: Optional[str] = None
        self.last_quote_at: Optional[str] = None
        self._timeouts_in_row = 0
        self._breaker_until = -1e18
        self.breaker_trips = 0

    # ---- transport entry point ------------------------------------------------------------------------------------
    def __call__(self, resource: str, params: Optional[dict] = None, *, timeout: float = FEED_CALL_TIMEOUT_S) -> dict:
        params = params or {}
        if resource == "health":
            return self.health()
        try:
            if resource == "snapshot":
                return self.snapshot(params["symbol"], int(params.get("min_dte", 7)), int(params.get("max_dte", 730)),
                                     int(params.get("max_expiries", 4)))
            if resource == "history":
                return self.history(params["symbol"], params.get("interval", "1 day"),
                                    completed_only=bool(params.get("completed_only")))
            if resource == "quotes":
                return {"rows": self.quotes([self._key(c) for c in json.loads(params["contracts"])])}
            if resource == "execution-quote":
                return self.execution_quote(self._key(json.loads(params["contract"])))
            if resource == "futures-probe":
                return self.futures_probe(str(params.get("symbol", "")))
        except FeedError:
            raise
        except Exception as exc:  # noqa: BLE001 - one error type for callers; the cause is kept for the panel
            self.last_error = f"{resource}" + (f" ({self.stage})" if resource == "snapshot" else "") + f": {type(exc).__name__}"
            raise FeedError(self.last_error) from exc
        raise ValueError("Unknown read-only resource")

    # ---- session --------------------------------------------------------------------------------------------------
    def _session(self) -> Any:
        with self._lock:
            self._refuse_while_paused()
            if self._ib is None:
                import ib_async  # optional dependency (pip install -e .[ibkr])
                self._api = ib_async
                self._runner = self._runner or LoopThread()
                self._ib = self._runner(ib_async.IB)
            ib, run, local = self._ib, self._run, self._runner   # local: answers from ib_async's own state
            if not local(ib.isConnected):
                self._verified = False
                self.state = "CONNECTING"
                try:
                    kw = {}
                    fetch = getattr(self._api, "StartupFetch", None)
                    if fetch is not None:
                        kw["fetchFields"] = fetch(0)   # a data client needs no positions, orders or account sync
                    run(ib.connectAsync, self.host, self.port, clientId=self.client_id, readonly=True, timeout=15,
                        _timeout=CONNECT_CALL_TIMEOUT_S, **kw)
                except Exception as exc:
                    self.state, self.last_error = "DISCONNECTED", f"connect: {type(exc).__name__}"
                    raise FeedError(self.last_error) from exc
            if not self._verified:
                accounts = list(local(ib.managedAccounts) or [])
                if not accounts or not all(is_paper_account(a) for a in accounts):
                    local(ib.disconnect)
                    self.state, self.last_error = "REFUSED", "session is not paper-only"
                    raise FeedError(self.last_error)
                local(ib.reqMarketDataType, 1)
                self._verified = True
            self.state = "CONNECTED"
            return ib

    def _run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Every IBKR call goes through here: refused while the breaker is open, counted when it times out."""
        self._refuse_while_paused()
        try:
            out = self._runner(fn, *args, **kwargs)
        except _TIMEOUTS:
            self._timeouts_in_row += 1
            if self._timeouts_in_row >= BREAKER_TIMEOUTS:
                self._trip()
            raise
        self._timeouts_in_row = 0
        return out

    def _refuse_while_paused(self) -> None:
        if self._mono() < self._breaker_until:
            raise FeedError("IBKR not answering: requests paused for up to %ds" % int(BREAKER_OPEN_S))

    def _trip(self) -> None:
        """Drop a session that stopped answering, so the next request after the pause connects afresh."""
        self._breaker_until = self._mono() + BREAKER_OPEN_S
        self._timeouts_in_row = 0
        self.breaker_trips += 1
        self._verified = False
        if self._ib is not None and self._runner is not None:
            try:
                self._runner(self._ib.disconnect, _timeout=5.0)
            except Exception:  # noqa: BLE001 - the session is being dropped either way
                pass
        self.state = "DEGRADED"
        self.last_error = f"IBKR stopped answering ({BREAKER_TIMEOUTS} timeouts in a row): reconnecting"

    def health(self) -> dict:
        """State only: never connects, so /api/health stays fast. Data requests open the session."""
        return {"state": self.state, "connected": self.state == "CONNECTED", "execution_eligible": False,
                "source": "platform-own", "client_id": self.client_id, "port": self.port,
                "last_quote_at": self.last_quote_at, "last_error": self.last_error,
                "historical_sent_10min": self.historical_used(), "breaker_trips": self.breaker_trips,
                "breaker_open_s": max(0, int(self._breaker_until - self._mono()))}

    # ---- helpers --------------------------------------------------------------------------------------------------
    def _cached(self, key: Any, ttl: float, make: Callable[[], Any]) -> Any:
        now = self._mono()
        hit = self._cache.get(key)
        if hit and now - hit[0] <= ttl:
            return hit[1]
        value = make()
        self._cache[key] = (now, value)
        if len(self._cache) > 4000:
            for k in sorted(self._cache, key=lambda k: self._cache[k][0])[:1000]:
                self._cache.pop(k, None)
        return value

    def historical_used(self) -> int:
        """Historical requests this feed sent to IBKR in the last 10 minutes (IBKR's own limit is 60)."""
        now = self._mono()
        with self._lock:
            while self._hist and now - self._hist[0] > 600:
                self._hist.popleft()
            return len(self._hist)

    def would_spend(self, resource: str, params: Optional[dict] = None) -> bool:
        """Whether answering this request now would send a historical request to IBKR (a cache miss). Chains and
        daily bars answered from the cache cost nothing, so the platform does not count them against its tiers."""
        params = params or {}
        sym = str(params.get("symbol", "")).upper()
        if resource == "snapshot":
            return self._daily_get(sym) is None
        if resource == "history":
            if params.get("interval", "1 day") == "5 mins":
                hit = self._cache.get(("hist", sym, "5 mins"))
                return not (hit and self._mono() - hit[0] <= INTRADAY_TTL_S)
            return self._daily_get(sym, completed_only=bool(params.get("completed_only"))) is None
        return resource == "execution-quote"

    # ---- daily bars: memory, then disk, then IBKR ----------------------------------------------------------------
    def _daily_fresh(self, fetched: datetime, completed_only: bool = False) -> bool:
        """``completed_only``: the caller drops today's still-forming bar (the scanner, swing, next session), so bars
        fetched since the last close stay good all session; refreshing ~200 names every 2 hours only spent the budget."""
        now = self._clock()
        if fetched > now + timedelta(seconds=60) or fetched < last_settled_close(now):
            return False          # a session closed since: a completed bar is missing
        if not completed_only and is_open(now) and ((now - fetched).total_seconds() > DAILY_SESSION_REFRESH_S
                             or fetched < datetime.combine(now.astimezone(NY).date(), OPEN, NY)):
            return False          # today's bar is still forming (or did not exist yet when these were fetched)
        return True

    def _daily_path(self, sym: str) -> Optional[Path]:
        if self._cache_dir is None or not _SAFE_SYMBOL.match(sym):
            return None
        return self._cache_dir / f"{sym}.json"

    def _daily_get(self, sym: str, completed_only: bool = False) -> Optional[dict]:
        hit = self._daily.get(sym)
        if hit is None:
            path = self._daily_path(sym)
            try:
                if path is not None and path.is_file():
                    raw = json.loads(path.read_text())
                    at = datetime.fromisoformat(raw["fetched_at"])
                    value = raw["value"]
                    if at.tzinfo is not None and value.get("symbol") == sym and value.get("bars"):
                        hit = (at, value)
                        self._daily[sym] = hit
            except Exception:  # noqa: BLE001 - an unreadable cache file is a miss, never an error
                hit = None
        return hit[1] if hit is not None and self._daily_fresh(hit[0], completed_only) else None

    def _daily_put(self, sym: str, value: dict) -> None:
        at = self._clock()
        self._daily[sym] = (at, value)
        path = self._daily_path(sym)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetched_at": at.isoformat(), "value": value}))
            os.replace(tmp, path)
        except OSError:
            pass                  # the memory copy still works; the next restart just fetches again

    def _paced(self) -> None:
        """IBKR's historical limit: refuse rather than queue when the 10-minute window is used."""
        now = self._mono()
        while self._hist and now - self._hist[0] > 600:
            self._hist.popleft()
        if len(self._hist) >= HIST_PER_10_MIN:
            raise FeedError("IBKR historical pacing: 10-minute budget used")
        wait = HIST_MIN_GAP_S - (now - self._last_hist)
        if wait > 0:
            time.sleep(wait)
        self._last_hist = self._mono()
        self._hist.append(self._last_hist)

    @staticmethod
    def _key(c: dict) -> tuple[str, str, str, float, int]:
        return (str(c["symbol"]).upper(), str(c["expiry"]), str(c["right"]).upper()[:1], float(c["strike"]),
                int(c.get("multiplier", 100)))

    def _stock(self, symbol: str) -> Any:
        def make() -> Any:
            ib = self._session()
            rows = [r for r in (self._run(ib.qualifyContractsAsync, self._api.Stock(symbol, "SMART", "USD")) or []) if r]
            if len(rows) != 1:
                raise FeedError(f"{symbol}: no single US stock listing")
            return rows[0]
        return self._cached(("stock", symbol), 86400, make)

    def _option(self, key: tuple) -> Any:
        def make() -> Any:
            ib = self._session()
            sym, expiry, right, strike, mult = key
            want = self._api.Option(sym, expiry.replace("-", ""), strike, right, "SMART", multiplier=str(mult),
                                    currency="USD", tradingClass=sym)
            rows = [r for r in (self._run(ib.qualifyContractsAsync, want) or []) if r]
            return rows[0] if len(rows) == 1 else None
        found = self._cached(("option", key), 86400, make)
        if found is None:
            raise FeedError("option contract not listed")
        return found

    def _row(self, key: tuple, t: Any, now: datetime) -> dict:
        sym, expiry, right, strike, mult = key
        bid, ask = _num(getattr(t, "bid", None)), _num(getattr(t, "ask", None))
        mdt = getattr(t, "marketDataType", None)
        live = mdt == 1 and bid is not None and ask is not None and ask > 0 and bid <= ask
        greeks = getattr(t, "modelGreeks", None)
        iv = _num(getattr(greeks, "impliedVol", None)) if greeks is not None else None
        if live:
            self.last_quote_at = now.isoformat()
        return {"symbol": sym, "expiry": expiry, "right": right, "strike": strike, "multiplier": mult,
                "bid": bid, "ask": ask, "last": _num(getattr(t, "last", None)),
                "volume": _num(getattr(t, "volume", None)), "open_interest": None, "iv": iv,
                "market_data_type": mdt, "status": "LIVE_UNVERIFIED" if live else ("DELAYED" if mdt in (3, 4) else "STALE"),
                "received_at": now.isoformat() if live else None}

    def _tickers(self, contracts: list) -> list:
        """Quotes for these contracts, in order. Streams them briefly (2026-12-02): IBKR closes a snapshot request only
        after ~11 s even when bid and ask arrived at once, so a chain took two of those (spot, then options) and a
        20-name cycle 5-11 minutes. Anything still without a bid and ask (options: and volume) after STREAM_WAIT_S falls
        back to the old snapshot request, so a quote is never worse than before."""
        ib = self._session()
        out: list = []
        for i in range(0, len(contracts), STREAM_BATCH):
            batch = contracts[i:i + STREAM_BATCH]
            got = None
            if callable(getattr(ib, "reqMktData", None)) and callable(getattr(ib, "cancelMktData", None)):
                try:
                    got = list(self._run(_stream_quotes, ib, batch, STREAM_WAIT_S, _timeout=FEED_CALL_TIMEOUT_S))
                except FeedError:
                    raise
                except Exception:  # noqa: BLE001 - the snapshot below is the proven path
                    got = None
            if got is None or len(got) != len(batch):
                got = list(self._run(ib.reqTickersAsync, *batch, _timeout=FEED_CALL_TIMEOUT_S) or [])
            else:
                missing = [j for j, t in enumerate(got) if not _has_quote(t, batch[j])]
                if missing:
                    again = list(self._run(ib.reqTickersAsync, *[batch[j] for j in missing], _timeout=FEED_CALL_TIMEOUT_S) or [])
                    for j, t in zip(missing, again):
                        got[j] = t
            out += got
        return out

    def futures_probe(self, symbol: str) -> dict:
        """Read-only check (owner 2026-12-05, "I have CME don't I?"): does this IBKR login get LIVE quotes for a CME micro
        future? Qualifies the front month and asks for one quote; IBKR answers with a price, or an error such as 354
        ("not subscribed"). Data only: no order, no position, and nothing else in the platform uses futures."""
        sym = symbol.upper()
        if sym not in FUTURES_PROBE_SYMBOLS:
            raise ValueError("futures probe: only " + ", ".join(sorted(FUTURES_PROBE_SYMBOLS)))
        ib = self._session()
        errors: list[tuple[int, str]] = []

        def on_error(req_id: Any, code: Any, msg: Any = "", *rest: Any) -> None:
            try:
                errors.append((int(code), str(msg)[:200]))
            except (TypeError, ValueError):
                pass
        event = getattr(ib, "errorEvent", None)
        if event is not None:
            event += on_error
        try:
            cont = [r for r in (self._run(ib.qualifyContractsAsync, self._api.ContFuture(sym, "CME", currency="USD")) or []) if r]
            if len(cont) != 1:
                return {"symbol": sym, "result": "NOT_LISTED", "errors": errors}
            month = cont[0].lastTradeDateOrContractMonth
            fut = [r for r in (self._run(ib.qualifyContractsAsync,
                                         self._api.Future(sym, month, "CME", currency="USD")) or []) if r]
            if len(fut) != 1:
                return {"symbol": sym, "result": "NOT_LISTED", "contract_month": month, "errors": errors}
            t = (list(self._run(ib.reqTickersAsync, fut[0], _timeout=FEED_CALL_TIMEOUT_S) or []) or [None])[0]
        finally:
            if event is not None:
                event -= on_error
        bid, ask = _num(getattr(t, "bid", None)), _num(getattr(t, "ask", None))
        mdt = getattr(t, "marketDataType", None)
        codes = {c for c, _ in errors}
        if mdt == 1 and bid is not None and ask is not None and ask > 0:
            result = "LIVE"
        elif codes & NOT_SUBSCRIBED_CODES or mdt in (2, 3, 4):
            result = "NOT_SUBSCRIBED"
        else:
            result = "NO_QUOTE"
        return {"symbol": sym, "result": result, "contract_month": month, "bid": bid, "ask": ask,
                "market_data_type": mdt, "errors": errors[:5]}

    # ---- resources ------------------------------------------------------------------------------------------------
    def history(self, symbol: str, interval: str = "1 day", completed_only: bool = False) -> dict:
        intraday = interval == "5 mins"

        def make() -> dict:
            ib = self._session()
            stock = self._stock(symbol)
            self._paced()
            bars = self._run(ib.reqHistoricalDataAsync, stock, "", "1 D" if intraday else "1 Y",
                             "5 mins" if intraday else "1 day", "TRADES", True, formatDate=2,
                             _timeout=FEED_CALL_TIMEOUT_S) or []
            rows = []
            for b in bars:
                d = b.date
                if intraday:
                    ts = (d if isinstance(d, datetime) else datetime.fromisoformat(str(d))).astimezone(timezone.utc)
                    rows.append({"timestamp": ts.isoformat(), "open": b.open, "high": b.high, "low": b.low,
                                 "close": b.close, "volume": b.volume})
                else:
                    day = d.date() if isinstance(d, datetime) else d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
                    rows.append({"timestamp": day.isoformat(), "close": b.close, "volume": b.volume})
            if not rows:
                raise FeedError(f"{symbol}: IBKR returned no bars")
            return {"symbol": symbol, "interval": interval, "bars": rows}
        if intraday:
            return self._cached(("hist", symbol, interval), INTRADAY_TTL_S, make)
        found = self._daily_get(symbol, completed_only)
        if found is None:
            found = make()
            self._daily_put(symbol, found)
        return found

    def minute_bars(self, symbol: str, day: date) -> list[dict]:
        """One regular session of 1-minute TRADES bars for ``day`` (research history, v2 phase 2a). Uses this feed's
        pacing and breaker like every history request; never cached (the backfill stores the answer on disk)."""
        ib = self._session()
        stock = self._stock(symbol)
        self._paced()
        end = f"{day:%Y%m%d} 16:00:00 US/Eastern"
        bars = self._run(ib.reqHistoricalDataAsync, stock, end, "1 D", "1 min", "TRADES", True, formatDate=2,
                         _timeout=FEED_CALL_TIMEOUT_S) or []
        out = []
        for b in bars:
            d = b.date
            ts = (d if isinstance(d, datetime) else datetime.fromisoformat(str(d))).astimezone(timezone.utc)
            if ts.astimezone(NY).date() != day:
                continue
            out.append({"ts": ts.isoformat(), "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                        "volume": b.volume})
        return out

    def session_days(self, symbol: str, year: int) -> list[date]:
        """The days ``symbol`` traded in ``year``, from one daily-bar request (the backfill's trading calendar: the
        platform's holiday table only covers 2026-2027). Raises FeedError on an empty answer, never 'no sessions'."""
        ib = self._session()
        stock = self._stock(symbol)
        self._paced()
        end = "" if year >= datetime.now(NY).year else f"{year}1231 23:59:59 US/Eastern"
        bars = self._run(ib.reqHistoricalDataAsync, stock, end, "1 Y", "1 day", "TRADES", True, formatDate=1,
                         _timeout=FEED_CALL_TIMEOUT_S) or []
        days = set()
        for b in bars:
            d = b.date
            d = d.astimezone(NY).date() if isinstance(d, datetime) else d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
            if d.year == year:
                days.add(d)
        if not days:
            raise FeedError(f"{symbol}: IBKR returned no daily bars for {year}")
        return sorted(days)

    def _expiries(self, symbol: str) -> tuple[list[str], list[float]]:
        def make() -> list[str]:
            ib = self._session()
            stock = self._stock(symbol)
            params = self._run(ib.reqSecDefOptParamsAsync, symbol, "", "STK", stock.conId) or []
            chains = [p for p in params if p.exchange == "SMART" and p.tradingClass == symbol and str(p.multiplier) == "100"]
            if len(chains) != 1:
                raise FeedError(f"{symbol}: no single standard option chain")
            return sorted(chains[0].expirations), sorted(float(k) for k in chains[0].strikes)
        return self._cached(("chain", symbol), CHAIN_TTL_S, make)

    def _near(self, symbol: str, expiry: str, union: list[float], spot: float) -> list[tuple[float, Any, Any]]:
        """Up to STRIKES_PER_EXPIRY strikes nearest spot that THIS expiry lists in both rights, as (strike, call, put).

        The chain's strike list is a union over every expiry, so each candidate is checked with a one-contract
        qualification (cached, listed or not) rather than downloading every contract of the expiry, which for SPY is
        hundreds and timed out."""
        out = []
        for k in sorted(union, key=lambda x: abs(x - spot))[:STRIKE_CANDIDATES]:
            iso = _iso_day(expiry)
            try:
                call = self._option((symbol, iso, "C", k, 100))
                put = self._option((symbol, iso, "P", k, 100))
            except FeedError:
                continue
            out.append((k, call, put))
            if len(out) == STRIKES_PER_EXPIRY:
                break
        return out

    def snapshot(self, symbol: str, min_dte: int, max_dte: int, max_expiries: int) -> dict:
        now = self._clock()
        self.stage = "bars"
        bars = self.history(symbol)["bars"]
        self.stage = "spot"
        stock = self._stock(symbol)
        spot_t = (self._tickers([stock]) or [None])[0]
        spot = _num(getattr(spot_t, "marketPrice", lambda: None)()) if spot_t is not None else None
        if not spot:
            spot = _num(getattr(spot_t, "last", None)) or _num(getattr(spot_t, "close", None)) or bars[-1]["close"]
        today = now.date()
        window = []
        self.stage = "chain"
        expiries, union = self._expiries(symbol)
        for e in expiries:
            dte = (date.fromisoformat(_iso_day(e)) - today).days
            if min_dte <= dte <= max_dte:
                window.append((dte, e))
        chosen: list[str] = []
        for target in TARGET_DTES:
            if window and len(chosen) < max(1, min(4, max_expiries)):
                dte, e = min(window, key=lambda x: abs(x[0] - target))
                if e not in chosen:
                    chosen.append(e)
        contracts, keys = [], []
        self.stage = "strikes"
        for e in sorted(chosen):
            for k, call, put in self._near(symbol, e, union, spot):
                contracts += [call, put]
                keys += [(symbol, _iso_day(e), "C", k, 100), (symbol, _iso_day(e), "P", k, 100)]
        self.stage = "quotes"
        rows = [self._row(key, t, now) for key, t in zip(keys, self._tickers(contracts))]
        closes = [b["close"] for b in bars]
        if bars and bars[-1]["timestamp"] == now.astimezone(NY).date().isoformat() and spot:
            closes[-1] = spot     # today's bar may be up to DAILY_SESSION_REFRESH_S old; its close is the live price
        return {"symbol": symbol, "underlying": spot, "bars": [{"close": c} for c in closes],
                "rows": rows, "as_of": now.isoformat()}

    def quotes(self, keys: list[tuple]) -> list[dict]:
        now = self._clock()
        found = []
        for key in keys:
            try:
                found.append((key, self._option(key)))
            except FeedError:
                continue
        tickers = self._tickers([c for _, c in found])
        return [self._row(key, t, now) for (key, _), t in zip(found, tickers)]

    def execution_quote(self, key: tuple) -> dict:
        """Verified only when the live bid/ask equals IBKR's newest timestamped BID_ASK tick within VERIFY_MAX_AGE_S."""
        ib = self._session()
        contract = self._option(key)
        live = (self._tickers([contract]) or [None])[0]
        now = self._clock()
        row = self._row(key, live, now) if live is not None else None
        out = {**(row or {}), "status": "NOT_VERIFIED", "execution_eligible": False, "source_quote_at": None}
        if not row or row["status"] != "LIVE_UNVERIFIED":
            return out
        self._paced()
        ticks = self._run(ib.reqHistoricalTicksAsync, contract, "", now, 10, "BID_ASK", False,
                          _timeout=FEED_CALL_TIMEOUT_S) or []
        if not ticks:
            return out
        last = ticks[-1]
        at = last.time if isinstance(last.time, datetime) else datetime.fromtimestamp(float(last.time), timezone.utc)
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        age = (now - at).total_seconds()
        if (-1.0 <= age <= VERIFY_MAX_AGE_S and abs(float(last.priceBid) - row["bid"]) <= PRICE_TOLERANCE
                and abs(float(last.priceAsk) - row["ask"]) <= PRICE_TOLERANCE):
            out.update(status="PAPER_VERIFIED", execution_eligible=True, source_quote_at=at.isoformat())
        return out
