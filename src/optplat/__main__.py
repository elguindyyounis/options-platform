"""Run the local API:  python -m optplat"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from .api import create_app
from .broker.sim import SimBroker
from .engine import EngineConfig, Runner, TradingEngine
from .marketdata import DemoDataProvider, YahooDataProvider
from .orders import OrderManager
from .risk import RiskPolicy
from .models import utcnow
from .store import Store

# Owner decision 2026-11-27, to test entries, exits and the IBKR mirror: the main account accepts option spreads up
# to 25% of the ask and expiries 21-200 days out (defaults: 15%/10% spread, 30-120 days). Paper only.
MAIN_MAX_SPREAD_PCT = 25.0
MAIN_MIN_DTE = 21
MAIN_MAX_DTE = 200
# Owner decision 2026-12-01 (after the TLT call: "options that will only move the account forward are things that are
# actually volatile"): the options account skips names whose last 20 days moved less than this, annualized
# (30% a year is about 1.9% on a typical day). A preference about what to trade, not a measured edge.
MAIN_MIN_YEARLY_MOVE_PCT = 30.0
# Owner, same day ("it should have automatically picked this up"): a trend trade needs the last 20 days to be a trend
# in its direction, not a range: strength (net move / path walked x sqrt 20, TRA's measure) at least 1.0. TLT scored
# +/-0.38, down, when the 20/50-day order called it an uptrend.
MAIN_MIN_TREND_STRENGTH = 1.0
from .strategy import FlowFollowStrategy, LiquidTrendStrategy, MovementFloor, TrendStrengthGate


_FRAGMENT_SAFE_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,200}")


def _open_when_ready(url: str, port: int, timeout_s: float = 15.0) -> None:
    """Open the dashboard once the server accepts connections (best effort, never raises)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.2)
    else:
        return
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - a missing browser must not stop the server
        pass


def _start_browser_opener(url: str, port: int) -> None:
    threading.Thread(target=_open_when_ready, args=(url, port), name="optplat-open-browser", daemon=True).start()


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _is_this_dashboard(port: int) -> bool:
    """True when whatever owns the port serves this platform's dashboard page."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1.5) as response:  # noqa: S310 - fixed localhost URL
            return b"<title>options-platform</title>" in response.read(8192)
    except Exception:  # noqa: BLE001 - anything else on the port is simply "not this"
        return False


def choose_port(preferred: int, search: int = 20) -> int:
    """Pick the port to serve on, so this platform can run beside other local apps (the options-alerter uses 8787).

    * free: use it;
    * already serving this dashboard: stop with a clear message, because a second engine on the same database would
      place every simulated trade twice;
    * taken by something else: use the next free port and say so."""
    if _port_is_free(preferred):
        return preferred
    if _is_this_dashboard(preferred):
        sys.exit(f"The platform is already running at http://127.0.0.1:{preferred}. Open that page instead (its token is in the "
                 "terminal that started it), or stop it first. Not starting a second copy: two engines on one database "
                 "would trade everything twice.")
    for candidate in range(preferred + 1, preferred + search + 1):
        if _port_is_free(candidate):
            print(f"Port {preferred} is used by another program, so the dashboard will be on port {candidate} instead.", flush=True)
            return candidate
    sys.exit(f"Ports {preferred} to {preferred + search} are all busy. Set OPTPLAT_PORT to a free port.")


def main() -> None:
    try:
        port = choose_port(int(os.environ.get("OPTPLAT_PORT", "8800")))
    except ValueError:
        sys.exit("OPTPLAT_PORT must be a number")
    token = os.environ.get("OPTPLAT_API_TOKEN", "")
    if not token:
        # Show the one-off token in the terminal that started the server, so it can be pasted into the dashboard.
        token = secrets.token_urlsafe(32)
        print(
            "\nNo OPTPLAT_API_TOKEN was set, so a one-off token was generated for this run.\n"
            f"Paste it into the dashboard:\n\n    {token}\n",
            flush=True,
        )
    elif len(token) < 16:
        sys.exit("OPTPLAT_API_TOKEN must be at least 16 characters (or leave it unset to get a generated one).")

    from . import account as acct
    try:
        paper_cash = acct.start_cash(os.environ)
    except ValueError as exc:
        sys.exit(str(exc))
    which = os.environ.get("OPTPLAT_BROKER", "sim")
    if which == "sim" and os.environ.get("OPTPLAT_IBKR_MIRROR") == "1":
        # Owner decision 2026-11-26: the simulated account stays the record; its orders are copied to IBKR paper.
        from .broker.ibkr import IBKRPaperBroker
        from .broker.mirror import MirroredSimBroker

        try:
            broker = MirroredSimBroker(IBKRPaperBroker(), starting_cash=paper_cash)
            print("IBKR paper mirror ON: main-account orders are also sent to the IBKR paper account.", flush=True)
        except ValueError as exc:
            # A bad paper-only setting must never take the platform down: run without the mirror and say why.
            broker = SimBroker(starting_cash=paper_cash)
            broker.mirror_disabled_reason = str(exc)
            print(f"IBKR paper mirror OFF: {exc}. Check IBKR_PAPER_ACCOUNT (DU + digits, or remove it to use "
                  "the one paper account TWS is logged into) and IBKR_PAPER_PORT (7497 or 4002) in config.env.", flush=True)
    elif which == "sim":
        broker = SimBroker(starting_cash=paper_cash)
    elif which == "ibkr_paper":
        from .broker.ibkr import IBKRPaperBroker

        broker = IBKRPaperBroker()
    else:
        sys.exit("OPTPLAT_BROKER must be 'sim' or 'ibkr_paper'")

    data = os.environ.get("OPTPLAT_DATA", "demo" if which == "sim" else "yahoo")
    if data == "demo":
        provider = DemoDataProvider()
    elif data == "yahoo":
        provider = YahooDataProvider()
    elif data == "ibkr":
        from .ibkr_data import IBKRDataProvider
        from .ibkr_feed import OwnIBKRFeed

        # Owner decision 2026-11-30: the platform's own read-only IBKR connection (client 72), never the Alerter's.
        # Daily bars are kept on disk beside the database, so a restart does not fetch every name from IBKR again.
        cache_dir = os.environ.get("OPTPLAT_IBKR_CACHE_DIR") or str(
            Path(os.environ.get("OPTPLAT_DB", "optplat.db")).resolve().parent / "ibkr_cache")
        provider = IBKRDataProvider(transport=OwnIBKRFeed(cache_dir=cache_dir))
        provider.name = "ibkr-platform-research-only"
        if os.environ.get("OPTPLAT_DATA_FALLBACK", "yahoo") == "yahoo":
            # Owner decision 2026-11-27: Yahoo only where IBKR has no research data; never for order quotes.
            from .fallback_data import IBKRWithYahooFallback
            provider = IBKRWithYahooFallback(provider, YahooDataProvider,
                                             oi_cache_path=str(Path(cache_dir) / "yahoo_open_interest.json"))
        elif os.environ.get("OPTPLAT_DATA_FALLBACK") != "none":
            sys.exit("OPTPLAT_DATA_FALLBACK must be 'yahoo' or 'none'")
    else:
        sys.exit("OPTPLAT_DATA must be 'demo', 'yahoo' or 'ibkr'")

    # Unofficial quotes carry no verified timestamp; the safe default rejects them. Allowing them is an
    # explicit, visible choice.
    allow_unverified = os.environ.get("OPTPLAT_ALLOW_UNVERIFIED_QUOTES") == "1" and data != "ibkr"
    try:
        policy = acct.risk_policy(os.environ, require_verified_quote_time=not allow_unverified)
    except ValueError as exc:
        sys.exit(str(exc))
    # Owner decision 2026-11-27: the risk policy's spread limit follows the main account's test setting.
    policy = dataclasses.replace(policy, max_spread_pct_of_ask=MAIN_MAX_SPREAD_PCT)
    if policy.version != RiskPolicy().version:
        print(f"Risk limits set by the owner: {policy.max_position_pct:g}% of equity per order, "
              f"{policy.max_total_premium_pct:g}% open in total.", flush=True)

    store = Store(os.environ.get("OPTPLAT_DB", "optplat.db"))
    if isinstance(broker, SimBroker):
        # A new account size starts a new paper account; earlier orders stay in the database as history (account.py).
        ep = acct.start_account(store, paper_cash, utcnow())
        if ep and ep["started_now"]:
            print(f"NEW PAPER ACCOUNT: ${ep['start_cash']:,.2f} from {ep['started_at']}. Earlier orders stay in the database as "
                  f"history; {ep['open_positions_left']} open position(s) of the old account are not carried over.", flush=True)
    manager = OrderManager(broker, store, policy)
    if hasattr(broker, "attach_audit"):
        broker.attach_audit(store.audit)
    if isinstance(broker, SimBroker):
        # The simulated broker lives in memory. Replay the saved fills so a restart does not forget open positions
        # or reset cash (which would hide real simulated losses).
        restored = broker.restore(store.list_orders(limit=1_000_000))
        store.audit("broker_restore", None, restored)
        print(f"Restored simulated account from {restored['orders_replayed']} filled orders: "
              f"{restored['open_positions']} open positions, cash ${restored['cash']:,.2f}.", flush=True)
        for w in restored["warnings"]:
            print(f"WARNING (restore): {w}", flush=True)
    # The demo market is fictional and runs at any hour, so market-hours enforcement is off by default there.
    default_cfg = EngineConfig(enforce_market_hours=(data != "demo"))
    from .events import EventCalendar, earnings_source_for

    which_strategy = os.environ.get("OPTPLAT_STRATEGY", "liquid-trend")
    strategies = {
        # Owner decision 2026-11-27 ("loosen the expiry window and spread limit to test today"): wider than the
        # class defaults (30-120 days, 10% spread). Remove to go back.
        "liquid-trend": lambda: MovementFloor(TrendStrengthGate(LiquidTrendStrategy(min_dte=MAIN_MIN_DTE, max_dte=MAIN_MAX_DTE,
                                                                                    max_spread_pct=MAIN_MAX_SPREAD_PCT),
                                                                MAIN_MIN_TREND_STRENGTH),
                                              MAIN_MIN_YEARLY_MOVE_PCT),
        "flow-otm": lambda: FlowFollowStrategy(mode="flagged"),
        "flow-near": lambda: FlowFollowStrategy(mode="nearer"),
    }
    if which_strategy not in strategies:
        sys.exit("OPTPLAT_STRATEGY must be one of: " + ", ".join(strategies))
    strategy = strategies[which_strategy]()
    print(f"Strategy: {strategy.name} (paper research, no demonstrated edge)", flush=True)
    calendar = EventCalendar(earnings_source=earnings_source_for(data, os.environ.get("OPTPLAT_DATA_FALLBACK", "yahoo")))
    engine = TradingEngine(manager, provider, strategy, default_config=default_cfg, calendar=calendar)
    scan_every = os.environ.get("OPTPLAT_SCAN_EVERY_S", "")
    if scan_every:
        try:
            engine.set_config({"scan_interval_s": int(scan_every)})
        except ValueError:
            sys.exit("OPTPLAT_SCAN_EVERY_S must be 0 or a number of seconds from 600 to 86400")
    if os.environ.get("OPTPLAT_SHORTTERM", "") == "1":
        engine.set_config({"shortterm_enabled": True})  # research lane only: simulated share trades, no orders
    if os.environ.get("OPTPLAT_KRONOS", "") == "1":
        from .kronos_shadow import KronosModel, KronosShadow  # record-only forecasts (K1); torch is loaded lazily

        engine.kronos = KronosShadow(provider, engine.store, KronosModel(), clock=engine.clock)
    if os.environ.get("OPTPLAT_SWING", "") == "1":
        engine.set_config({"swing_enabled": True})  # research lane only: simulated share trades, no orders
    if os.environ.get("OPTPLAT_OPTION_LANES", "") == "1":
        engine.set_config({"option_lanes_enabled": True})  # research lanes only: simulated long calls and puts, no orders
    mode = os.environ.get("OPTPLAT_COMMITTEE", "")
    if mode:
        if mode not in ("off", "shadow", "active"):
            sys.exit("OPTPLAT_COMMITTEE must be off, shadow or active")
        engine.set_config({"committee_mode": mode})  # saved with the other settings; the dashboard can change it later
    runner = Runner(engine)
    if sys.platform == "darwin" and os.environ.get("OPTPLAT_MANAGED") == "1" \
            and os.environ.get("OPTPLAT_KEEP_AWAKE", "1") != "0":
        from .keepawake import KeepAwake
        def downloading() -> bool:
            job = getattr(engine, "minute_backfill", None)
            return job is not None and job.has_work()
        # owner 2026-11-30: Mac stays awake around market hours; also while the minute backfill has days left
        runner.keep_awake = KeepAwake(runner.running, busy=downloading)
        runner.keep_awake.start()
    dashboard = f"http://127.0.0.1:{port}"
    print(f"Dashboard: {dashboard}   broker={which}   data={data}", flush=True)
    if data == "demo":
        print("NOTE: demo data is FICTIONAL random prices. Profit or loss here means nothing.", flush=True)
    if allow_unverified:
        print("WARNING: unverified, delayed quotes are allowed through the risk gate. Research only.", flush=True)
    if os.environ.get("OPTPLAT_AUTOSTART_LOOP") == "1":
        # Starts the cycle loop only. Automatic entries stay exactly as saved (off unless the owner turned them on).
        runner.start()
        entries = "ON" if engine.config().auto_entries else "off"
        print(f"Loop started automatically. Automatic entries: {entries} (saved setting).", flush=True)
    if os.environ.get("OPTPLAT_OPEN_BROWSER") == "1":
        # The token travels in the URL fragment, which browsers never send to the server. The dashboard reads it
        # once and removes it from the address bar. Tokens with unusual characters are not put in a URL.
        url = f"{dashboard}/#token={token}" if _FRAGMENT_SAFE_TOKEN.fullmatch(token) else dashboard
        _start_browser_opener(url, port)
    # Bound to localhost only. Do not expose this server to the internet.
    uvicorn.run(create_app(manager, token, engine, runner), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
