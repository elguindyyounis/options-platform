"""Local HTTP API. There is deliberately no live-trading endpoint."""
from __future__ import annotations

import hmac
import json
import os
import re
from datetime import date
from typing import Any

from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .broker.sim import SimBroker
from .closed_trades import describe_fill_model, summarize_closed_trades, summarize_open_positions
from .engine import Runner, TradingEngine
from .models import OptionContract, OrderIntent, Quote, Right, Side, utcnow
from .orders import InvalidTransition, LiveTradingDisabled, OrderManager

STATIC_DIR = Path(__file__).parent / "static"

SYMBOL = r"^[A-Z][A-Z0-9.\-]{0,9}$"


class ContractBody(BaseModel):
    underlying: str = Field(pattern=SYMBOL)
    expiry: date
    right: Right
    strike: float = Field(gt=0, lt=100_000)

    def to_contract(self) -> OptionContract:
        return OptionContract(self.underlying, self.expiry, self.right, self.strike)


class OrderBody(ContractBody):
    idempotency_key: str = Field(min_length=8, max_length=64)
    candidate_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=100)
    limit_price: float = Field(gt=0, lt=100_000)
    note: str = Field(default="", max_length=200)
    side: Side = Side.BUY_TO_OPEN


class PipelineTestBody(ContractBody):
    side: Side = Side.BUY_TO_OPEN


class EngineConfigBody(BaseModel):
    watchlist: Optional[list[str]] = None
    auto_entries: Optional[bool] = None
    auto_exits: Optional[bool] = None
    max_new_per_cycle: Optional[int] = None
    order_ttl_s: Optional[int] = None
    interval_s: Optional[int] = None
    enforce_market_hours: Optional[bool] = None
    take_profit_pct: Optional[float] = None
    stop_loss_pct: Optional[float] = None
    max_days_held: Optional[int] = None
    min_dte_to_hold: Optional[int] = None
    exit_agent: Optional[bool] = None
    trim_at_pct: Optional[float] = None
    trim_final_tp_pct: Optional[float] = None
    reentry_cooldown_s: Optional[int] = None
    record_snapshots: Optional[bool] = None
    snapshot_retention_days: Optional[int] = None
    committee_mode: Optional[str] = None
    scan_interval_s: Optional[int] = None
    shortterm_enabled: Optional[bool] = None
    swing_enabled: Optional[bool] = None
    option_lanes_enabled: Optional[bool] = None


class CalloutBody(BaseModel):
    symbol: str
    expiry: date
    right: str = "C"
    strike: float
    price: float
    size: str
    source: str
    day: date
    note: str = ""


class KillSwitchBody(BaseModel):
    active: bool
    reason: str = Field(default="", max_length=200)


class SimQuoteBody(ContractBody):
    bid: float = Field(ge=0)
    ask: float = Field(gt=0)


def create_app(
    manager: OrderManager,
    api_token: str,
    engine: Optional[TradingEngine] = None,
    runner: Optional[Runner] = None,
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "testserver"),
    local_autoconnect: Optional[bool] = None,  # None: on unless OPTPLAT_REQUIRE_PASTED_TOKEN=1
    local_clients: tuple[str, ...] = ("127.0.0.1", "::1"),
) -> FastAPI:
    if not api_token or len(api_token) < 16:
        raise ValueError("api_token must be at least 16 characters")
    import threading as _threading_mod

    intraday_running = _threading_mod.Event()  # one intraday lab run at a time (research only)
    if local_autoconnect is None:
        local_autoconnect = os.environ.get("OPTPLAT_REQUIRE_PASTED_TOKEN") != "1"
    app = FastAPI(title="options-platform", docs_url=None, redoc_url=None)
    # Reject unexpected Host headers (DNS-rebinding protection for a localhost service).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    @app.middleware("http")
    async def security_headers(request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
        return response

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/static/app.js", include_in_schema=False)
    def dashboard_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "app.js", media_type="text/javascript")

    def auth(x_api_token: str = Header(default="")) -> None:
        if not hmac.compare_digest(x_api_token.encode(), api_token.encode()):
            raise HTTPException(status_code=401, detail="Invalid or missing API token")

    @app.get("/api/session", include_in_schema=False)
    def session(request: Request, x_optplat_page: str = Header(default="")) -> dict[str, str]:
        """Owner decision 2026-11-19: this local, paper-only dashboard connects itself, so the token is handed to the
        dashboard page of the same machine. Every other route still checks the token. Hands it out only when ALL hold:
        the switch is on, the caller is this machine, the Host header is local (middleware above), the request comes from
        this page's own script (custom header, so another site's page cannot ask without a CORS preflight, which is never
        answered) and the browser does not say it is cross-site. Set OPTPLAT_REQUIRE_PASTED_TOKEN=1 to switch it off."""
        client = request.client.host if request.client else ""
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site", "same-origin")
        if (not local_autoconnect or client not in local_clients or x_optplat_page != "1" or site not in ("same-origin", "none")
                or (origin is not None and origin.split("://", 1)[-1] != request.headers.get("host"))):
            raise HTTPException(status_code=403, detail="Automatic connection is not available for this request")
        return {"token": api_token}

    if engine is not None:
        @app.get("/api/data-feed", dependencies=[Depends(auth)])
        def data_feed() -> dict[str, Any]:
            """Where the market data came from: the IBKR connection's state, then per kind and symbol IBKR or Yahoo."""
            prov = engine.provider
            health = prov.health() if hasattr(prov, "health") else {}
            rows = prov.feed_record() if hasattr(prov, "feed_record") else []
            by_source: dict[str, int] = {}
            for r in rows:
                by_source[r["source"]] = by_source.get(r["source"], 0) + 1
            return {"provider": getattr(prov, "name", type(prov).__name__), "fictional": bool(getattr(prov, "fictional", False)),
                    "connection": health, "by_source": by_source, "rows": rows[:300]}

    if engine is not None:
        @app.get("/api/data-feed/futures-probe", dependencies=[Depends(auth)])
        def futures_probe(symbol: str = "MES") -> dict[str, Any]:
            """Read-only: does this IBKR login get live CME data for a micro future (MES or MNQ)? One quote, no orders."""
            transport = getattr(engine.provider, "_request", None)
            if transport is None or not hasattr(transport, "futures_probe"):
                raise HTTPException(status_code=409, detail="The platform's own IBKR feed is not in use")
            try:
                return transport.futures_probe(symbol)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:  # noqa: BLE001 - report the failure, never raise into the server
                return {"symbol": symbol.upper(), "result": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:160]}"}

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        try:
            broker = manager.broker.healthcheck()
        except Exception as exc:  # noqa: BLE001
            broker = {"connected": False, "error": type(exc).__name__}
        from .deploy import build_id

        body: dict[str, Any] = {"ok": True, "mode": manager.broker.mode.value, "broker": broker, "build_id": build_id()}
        if engine is not None and hasattr(engine.provider, "health"):
            body["market_data"] = engine.provider.health()
        if runner is not None:
            body["runner"] = runner.health()  # counts and flags only; error text stays behind the token
        return body

    @app.post("/api/deployment/check-on-refresh", dependencies=[Depends(auth)])
    def check_on_refresh() -> dict[str, Any]:
        """The dashboard calls this once per page load. It takes no input, so it cannot pick a branch or run a command."""
        from .deploy import request_update

        return request_update()

    @app.get("/api/portfolio", dependencies=[Depends(auth)])
    def portfolio() -> dict[str, Any]:
        body = manager.portfolio()
        # The paper account's size and, if it was restarted at a new size, since when (account.py). Display only.
        body["account_start"] = {"start_cash": getattr(manager.broker, "starting_cash", None), "since": manager.store.account_since}
        return body

    @app.get("/api/paper/orders", dependencies=[Depends(auth)])
    def list_orders(open_only: bool = False) -> list[dict[str, Any]]:
        return [o.to_dict() for o in manager.list(open_only=open_only)]

    if engine is not None:
        @app.post("/api/mirror/catch-up", dependencies=[Depends(auth)])
        def mirror_catch_up() -> dict[str, Any]:
            """Owner-triggered: sell at IBKR paper what this platform owns there but its simulated account no longer
            holds. Needs a verified quote per contract; buys nothing."""
            if manager.kill_switch_active():
                raise HTTPException(status_code=409, detail="Kill switch is on")
            catch = getattr(manager.broker, "catch_up", None)
            verify = getattr(engine.provider, "execution_quote", None)
            if catch is None or verify is None:
                return {"result": "UNAVAILABLE", "detail": "needs the IBKR mirror and IBKR data"}
            return {"result": "DONE", "sells": catch(verify, engine.clock())}

    @app.post("/api/mirror/probe", dependencies=[Depends(auth)])
    def mirror_probe() -> dict[str, Any]:
        """Owner-triggered: connect the IBKR paper adapter now and say where it stops. Places nothing."""
        adapter = getattr(manager.broker, "mirror", None)
        if adapter is None:
            return {"mirror": "off"}
        return adapter.healthcheck()

    @app.get("/api/mirror", dependencies=[Depends(auth)])
    def mirror() -> dict[str, Any]:
        """Read-only: simulated fills against the IBKR paper mirror, per order (the mirror report, newest 200 orders)."""
        from . import mirror_report

        out = mirror_report.report(manager.store)
        out["orders"] = out["orders"][-200:]
        return out

    @app.post("/api/paper/orders", dependencies=[Depends(auth)])
    def submit_order(body: OrderBody) -> dict[str, Any]:
        intent = OrderIntent(
            idempotency_key=body.idempotency_key,
            candidate_id=body.candidate_id,
            contract=body.to_contract(),
            quantity=body.quantity,
            limit_price=body.limit_price,
            note=body.note,
            side=body.side,
        )
        try:
            return manager.submit(intent).to_dict()
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except LiveTradingDisabled as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/api/paper/orders/{order_id}/cancel", dependencies=[Depends(auth)])
    def cancel_order(order_id: str) -> dict[str, Any]:
        try:
            return manager.cancel(order_id).to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Order not found") from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/paper/reconcile", dependencies=[Depends(auth)])
    def reconcile() -> dict[str, Any]:
        return {"changed": manager.reconcile()}

    @app.post("/api/risk/kill-switch", dependencies=[Depends(auth)])
    def kill_switch(body: KillSwitchBody) -> dict[str, Any]:
        manager.set_kill_switch(body.active, body.reason)
        return {"kill_switch": manager.kill_switch_active()}

    @app.get("/api/risk/policy", dependencies=[Depends(auth)])
    def policy() -> dict[str, Any]:
        return manager.policy.to_dict()

    if isinstance(manager.broker, SimBroker):
        sim: SimBroker = manager.broker

        @app.post("/api/sim/quote", dependencies=[Depends(auth)])
        def set_sim_quote(body: SimQuoteBody) -> dict[str, Any]:
            if body.bid > body.ask:
                raise HTTPException(status_code=422, detail="bid must not exceed ask")
            sim.set_quote(
                Quote(body.to_contract(), body.bid, body.ask, utcnow(), "sim", timestamp_verified=True)
            )
            return {"ok": True}

    @app.get("/api/results", dependencies=[Depends(auth)])
    def results() -> dict[str, Any]:
        """Closed-trade summary with sample-size and limitation labels (research display only)."""
        body = summarize_closed_trades(manager.store.list_orders(limit=5000),
                                       starting_equity=getattr(manager.broker, "starting_cash", 100_000.0))
        body["fill_model"] = describe_fill_model(manager.broker)
        try:
            positions = manager.broker.get_positions()
            body["open_positions"] = summarize_open_positions(positions, manager.broker.get_quote, utcnow())
        except Exception:  # fail closed: say the marks are unavailable rather than omit open risk
            body["open_positions"] = {"unrealized_pnl_usd": None, "error": "positions_unavailable"}
        return body

    @app.get("/api/report", dependencies=[Depends(auth)])
    def report() -> dict[str, Any]:
        return manager.report()

    if engine is not None:

        @app.get("/api/kronos", dependencies=[Depends(auth)])
        def kronos_report() -> dict[str, Any]:
            from .kronos_shadow import report

            return report(engine.store, engine.provider.fictional, engine.kronos)

        @app.get("/api/regime", dependencies=[Depends(auth)])
        def market_regime() -> dict[str, Any]:
            from .regime import describe

            from .regime import held_back

            out = describe(engine.regime, data_source=getattr(engine.provider, "name", "provider") + " daily bars (SPY)", fictional=engine.provider.fictional)
            out["held_back"] = held_back(engine.store, engine.clock(), fictional=engine.provider.fictional)
            return out

        @app.get("/api/not-taken", dependencies=[Depends(auth)])
        def entries_not_taken() -> dict[str, Any]:
            from .nottaken import not_taken

            return not_taken(engine.store, engine.clock(), fictional=engine.provider.fictional)

        @app.get("/api/exposure", dependencies=[Depends(auth)])
        def open_exposure_report() -> dict[str, Any]:
            from .exposure import open_exposure
            from .optionlanes import ALL_PARAMS

            lanes = [p.lane for p in ALL_PARAMS] + ["challenge-10x", "small-account-1k"]
            return open_exposure(engine.store, lanes, engine.provider.fictional, engine.clock())

        @app.get("/api/engine/status", dependencies=[Depends(auth)])
        def engine_status() -> dict[str, Any]:
            return {**engine.status(), "runner": runner.status() if runner else {"running": False}}

        @app.get("/api/journal", dependencies=[Depends(auth)])
        def journal(limit: int = 50, kind: Optional[str] = None) -> list[dict[str, Any]]:
            if kind is not None and not re.fullmatch(r"[A-Z_]{1,24}", kind):
                raise HTTPException(status_code=422, detail="kind must be upper-case letters and underscores")
            return engine.store.list_decisions(kind=kind, limit=max(1, min(limit, 500)))

        @app.get("/api/journal/summary", dependencies=[Depends(auth)])
        def journal_report() -> dict[str, Any]:
            from .journal import journal_summary

            return journal_summary(engine.store, engine.clock())

        @app.get("/api/decider/compare", dependencies=[Depends(auth)])
        def decider_compare(horizon_h: float = 24.0) -> dict[str, Any]:
            from .decider import compare

            return compare(engine.store, engine.clock(), engine.provider.fictional, max(1.0, min(horizon_h, 168.0)))

        @app.get("/api/equity", dependencies=[Depends(auth)])
        def equity(limit: int = 500) -> dict[str, Any]:
            from .evaluation import equity_summary

            fictional = engine.provider.fictional  # never mix a made-up curve with a real one
            points = engine.store.list_equity(limit=max(2, min(limit, 2000)), fictional=fictional)
            return {"fictional": fictional, "points": [{"ts": p["ts"], "equity": p["equity"]} for p in points],
                    "summary": equity_summary(points)}

        @app.get("/api/scan", dependencies=[Depends(auth)])
        def scan_latest() -> dict[str, Any]:
            return {"status": engine.scanner.status(), "result": engine.scanner.latest(),
                    "interval_s": engine.config().scan_interval_s}

        @app.get("/api/context", dependencies=[Depends(auth)])
        def market_context() -> dict[str, Any]:
            """Option sentiment, gamma levels and expected moves for index funds and mega-caps, from the latest scan.
            Earnings dates come from the event calendar and are None (unknown) when no source is wired."""
            from . import context

            latest = engine.scanner.latest() or {}
            ctx = latest.get("market_context") or {"rows": [], "groups": {}, "missing": list(context.CORE), "notes": list(context.NOTES),
                                                   "errors": [], "as_of": None, "fictional": engine.provider.fictional}
            today = engine.clock().date()
            from datetime import timedelta as _td

            earnings = {}
            for sym in context.MEGA_CAPS:
                ev = engine.calendar.earnings(sym, today, today + _td(days=45))
                earnings[sym] = None if ev is None else [e.day.isoformat() for e in ev]
            macro = engine.calendar.macro(today, today + _td(days=45))
            return {**ctx, "scan_session_day": latest.get("session_day"),
                    "earnings": earnings, "earnings_note": "null means the date is unknown (no source or the source failed), not that none is scheduled.",
                    "macro": None if macro is None else [e.to_dict() for e in macro]}

        @app.get("/api/lab", dependencies=[Depends(auth)])
        def lab_latest() -> Optional[dict[str, Any]]:
            import json as _json

            raw = engine.store.get_state("lab_latest", "")
            return _json.loads(raw) if raw else None

        @app.post("/api/lab/run", dependencies=[Depends(auth)])
        def lab_run() -> dict[str, Any]:
            """Re-run the strategy lab on the core tickers' daily bars from the current data source. Research only."""
            from . import context, lab

            try:
                return lab.run_and_store(engine.provider, engine.store, context.CORE, months=24)
            except Exception as exc:  # noqa: BLE001 - say why, never invent results
                raise HTTPException(status_code=502, detail=f"The lab could not run: {type(exc).__name__}: {str(exc)[:120]}") from exc

        @app.get("/api/minute-history", dependencies=[Depends(auth)])
        def minute_history_report() -> dict[str, Any]:
            """SPY/QQQ 1-minute IBKR history backfill: progress and gaps (v2 phase 2a)."""
            job = getattr(engine, "minute_backfill", None)
            return job.report() if job is not None else {"running": False, "why": "no IBKR feed (demo data or not started)"}

        @app.get("/api/lab-lanes", dependencies=[Depends(auth)])
        def lab_lanes_report() -> dict[str, Any]:
            return engine.option_lanes.lab.report(engine.clock())

        @app.get("/api/intraday-lab", dependencies=[Depends(auth)])
        def intraday_lab_latest() -> dict[str, Any]:
            import json as _json

            raw = engine.store.get_state("intraday_lab_latest", "")
            return {"running": intraday_running.is_set(), "report": _json.loads(raw) if raw else None,
                    "last_attempt_at": engine.store.get_state("intraday_lab_attempt_at", "") or None,
                    "error": engine.store.get_state("intraday_lab_error", "") or None}

        @app.post("/api/intraday-lab/run", dependencies=[Depends(auth)])
        def intraday_lab_run() -> dict[str, Any]:
            """Backtest the declared intraday setups on 5-minute bars, in the background. Research only: no order, no lane."""
            import threading as _threading

            from . import context, intraday_lab

            if intraday_running.is_set():
                return {"started": False, "running": True}
            intraday_running.set()

            def work() -> None:
                try:
                    intraday_lab.run_and_store(engine.store, context.CORE, engine.provider.fictional)
                except Exception as exc:  # noqa: BLE001 - say why, never invent results
                    engine.store.set_state("intraday_lab_error", f"{type(exc).__name__}: {str(exc)[:160]}")
                finally:
                    intraday_running.clear()

            _threading.Thread(target=work, name="intraday-lab", daemon=True).start()
            return {"started": True, "running": True}

        @app.get("/api/tracker", dependencies=[Depends(auth)])
        def tracker_report() -> dict[str, Any]:
            from . import tracker
            from .scanner import session_day, unusual_criteria

            now = engine.clock()
            return tracker.report(engine.store, engine.provider.fictional, now, session_day(now), unusual_criteria())

        @app.get("/api/shadow", dependencies=[Depends(auth)])
        def shadow_report() -> dict[str, Any]:
            from . import shadow
            from .scanner import session_day

            return shadow.report(engine.store, engine.provider.fictional, session_day(engine.clock()))

        @app.get("/api/callouts", dependencies=[Depends(auth)])
        def callouts_summary() -> dict[str, Any]:
            from . import callouts
            from .scanner import session_day

            return callouts.summary(engine.store, engine.provider.fictional, session_day(engine.clock()))

        @app.post("/api/callouts", dependencies=[Depends(auth)])
        def callouts_add(body: CalloutBody) -> dict[str, Any]:
            from . import callouts

            if engine.provider.fictional:
                raise HTTPException(status_code=409, detail="Callouts are real posts; they are not logged while the fictional demo provider is active")
            try:
                added = callouts.record(engine.store, symbol=body.symbol, expiry=body.expiry, right=body.right, strike=body.strike, price=body.price,
                                        size=body.size, source=body.source, day=body.day, note=body.note)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"logged": added}

        @app.get("/api/shadow/exits", dependencies=[Depends(auth)])
        def shadow_exits() -> dict[str, Any]:
            from . import exit_replay
            from .scanner import session_day

            return exit_replay.report(engine.store, engine.provider.fictional, session_day(engine.clock()))

        @app.get("/api/shadow/entries", dependencies=[Depends(auth)])
        def shadow_entries() -> dict[str, Any]:
            from . import entry_replay
            from .scanner import session_day

            return entry_replay.report(engine.store, engine.provider.fictional, session_day(engine.clock()))

        @app.get("/api/rotation", dependencies=[Depends(auth)])
        def sector_rotation() -> dict[str, Any]:
            from . import rotation

            return rotation.build(engine.store.scan_history(engine.provider.fictional), engine.provider.fictional)

        @app.post("/api/scan/run", dependencies=[Depends(auth)])
        def scan_run() -> dict[str, Any]:
            started = engine.scanner.start()
            return {"started": started, **engine.scanner.status()}

        @app.get("/api/shortterm", dependencies=[Depends(auth)])
        def shortterm_report() -> dict[str, Any]:
            from .shortterm import build_report

            return {**build_report(engine.store, engine.provider.fictional, engine.clock()),
                    "enabled": engine.config().shortterm_enabled}

        @app.post("/api/shortterm/step", dependencies=[Depends(auth)])
        def shortterm_step() -> dict[str, Any]:
            cfg = engine.config()
            if not cfg.shortterm_enabled:
                raise HTTPException(status_code=409, detail="The short-term lane is switched off. Turn it on in Controls first.")
            return engine.maybe_shortterm() or {"note": "Market closed or no data: nothing evaluated"}

        @app.get("/api/swing", dependencies=[Depends(auth)])
        def swing_report() -> dict[str, Any]:
            from .swing import build_report

            from .lane_control import paused
            from .swing import LANE

            return {**build_report(engine.store, engine.provider.fictional, engine.clock()),
                    "enabled": engine.config().swing_enabled, "paused": paused(LANE, now=engine.clock())}

        @app.post("/api/swing/step", dependencies=[Depends(auth)])
        def swing_step() -> dict[str, Any]:
            if not engine.config().swing_enabled:
                raise HTTPException(status_code=409, detail="The swing lane is switched off. Turn it on in Controls first.")
            return engine.maybe_swing(force=True) or {"note": "Nothing evaluated"}

        @app.get("/api/next-session", dependencies=[Depends(auth)])
        def next_session_plan() -> dict[str, Any]:
            from . import nextsession
            return nextsession.saved(engine.store) or {"status": "NOT_BUILT", "places_orders": False,
                                                       "next_session": nextsession.next_session(engine.clock())}

        @app.get("/api/next-session/review", dependencies=[Depends(auth)])
        def next_session_review() -> dict[str, Any]:
            from . import nextsession
            return nextsession.review_history(engine.store, engine.provider.fictional, engine.clock())

        @app.post("/api/next-session/refresh", dependencies=[Depends(auth)])
        def next_session_refresh() -> dict[str, Any]:
            from . import nextsession
            return nextsession.refresh(engine)

        @app.get("/api/optlanes", dependencies=[Depends(auth)])
        def optlanes_report() -> dict[str, Any]:
            return {**engine.option_lanes.reports(engine.clock()), "enabled": engine.config().option_lanes_enabled}

        @app.get("/api/errors", dependencies=[Depends(auth)])
        def errors_report() -> dict[str, Any]:
            from .errorhelp import error_report
            from .optionlanes import ALL_PARAMS
            lanes = []
            for p in ALL_PARAMS:
                raw = engine.store.get_state(f"optlane_last_result:{p.lane}", "")
                try:
                    lanes.append((p.lane, p.label, json.loads(raw) if raw else None))
                except ValueError:
                    lanes.append((p.lane, p.label, {"errors": ["stored lane result unreadable"]}))
            try:
                mirror = (manager.broker.healthcheck() or {}).get("ibkr_mirror")
            except Exception:  # noqa: BLE001 - a broker without a status still gets its errors explained
                mirror = None
            try:
                from .quietday import quiet_report
                quiet = quiet_report(engine.store, engine.config(), engine.provider.fictional, engine.clock())["items"]
            except Exception:  # noqa: BLE001 - the alarm must never hide the other errors
                quiet = [{"error": "no-trade check failed", "kind": "UNKNOWN", "symbol": None, "who": "agent", "cause": "The check "
                          "that counts sessions without a trade raised.", "fix": "A code fix.", "code": None, "repeats": None, "alert": True}]
            try:
                from . import flatcheck
                quiet = list(quiet) + flatcheck.error_items(flatcheck.not_flat(engine.store, engine.provider.fictional, engine.clock()))
            except Exception:  # noqa: BLE001 - the alarm must never hide the other errors
                quiet = list(quiet) + [{"error": "not-flat-at-close check failed", "kind": "UNKNOWN", "symbol": None, "who": "agent",
                                        "cause": "The check for day-only trades held past their flat time raised.", "fix": "A code fix.",
                                        "code": None, "repeats": None, "alert": True}]
            return error_report(engine.last_cycle(), lanes, mirror if isinstance(mirror, dict) else None, quiet)

        @app.get("/api/quiet", dependencies=[Depends(auth)])
        def quiet_sessions() -> dict[str, Any]:
            from .quietday import quiet_report
            return quiet_report(engine.store, engine.config(), engine.provider.fictional, engine.clock())

        @app.get("/api/challenge", dependencies=[Depends(auth)])
        def challenge_report() -> dict[str, Any]:
            return {**engine.option_lanes.challenge.report(engine.clock()), "enabled": engine.config().option_lanes_enabled}

        @app.get("/api/small-account", dependencies=[Depends(auth)])
        def small_account_report() -> dict[str, Any]:
            return {**engine.option_lanes.small.report(engine.clock()), "enabled": engine.config().option_lanes_enabled}

        @app.post("/api/challenge/restart", dependencies=[Depends(auth)])
        def challenge_restart() -> dict[str, Any]:
            return engine.option_lanes.challenge.restart(engine.clock())

        @app.post("/api/optlanes/step", dependencies=[Depends(auth)])
        def optlanes_step() -> dict[str, Any]:
            if not engine.config().option_lanes_enabled:
                raise HTTPException(status_code=409, detail="The options lanes are switched off. Turn them on in Controls first.")
            res = engine.maybe_option_lanes(force=True)
            return {"lanes": res} if res is not None else {"note": "Market closed or no data: nothing evaluated"}

        @app.get("/api/trades", dependencies=[Depends(auth)])
        def trades_list(limit: int = 300) -> dict[str, Any]:
            from .trades import build_trades

            return {**build_trades(manager, limit, engine.provider.fictional), "fictional": engine.provider.fictional}

        @app.get("/api/alltrades", dependencies=[Depends(auth)])
        def all_trades() -> dict[str, Any]:
            from .alltrades import build_all

            return build_all(manager, engine.store, engine.provider.fictional, engine.clock(), engine.option_lanes)

        @app.get("/api/trades/{trade_id}", dependencies=[Depends(auth)])
        def trades_one(trade_id: str) -> dict[str, Any]:
            from .trades import trade_detail

            found = trade_detail(manager, trade_id, engine.provider.fictional)
            if found is None:
                raise HTTPException(status_code=404, detail="Trade not found")
            return found

        @app.get("/api/committee", dependencies=[Depends(auth)])
        def committee_review() -> dict[str, Any]:
            from . import committee

            fictional = engine.provider.fictional
            return {"mode": engine.config().committee_mode, "fictional": fictional,
                    **committee.scorecard(engine.store, engine.clock(), fictional)}

        @app.get("/api/learning", dependencies=[Depends(auth)])
        def learning_report() -> dict[str, Any]:
            from . import committee, learning, tracker
            from .alltrades import build_all
            from .scanner import session_day, unusual_criteria

            now, fictional = engine.clock(), engine.provider.fictional
            rows = build_all(manager, engine.store, fictional, now, engine.option_lanes)["trades"]
            digest = engine.option_lanes.reports(now).get("digest", {})
            hyps = [{"id": h["id"], "statement": h["payload"]["statement"],
                     "status": (engine.store.hypothesis_results(h["id"]) or [{"status": "NOT_EVALUATED"}])[-1]["status"]} for h in engine.store.list_hypotheses()]
            return learning.build(
                rows, engine.store.list_agent_weights(fictional, limit=60), committee.scorecard(engine.store, now, fictional), digest,
                tracker.report(engine.store, fictional, now, session_day(now), unusual_criteria()), engine.option_lanes.challenge.report(now), hyps, fictional, now.isoformat())

        @app.get("/api/research/hypotheses", dependencies=[Depends(auth)])
        def hypotheses() -> list[dict[str, Any]]:
            from .research import verify

            out = []
            for h in engine.store.list_hypotheses():
                results = engine.store.hypothesis_results(h["id"])
                out.append({
                    "id": h["id"], "registered_at": h["registered_at"], "statement": h["payload"]["statement"],
                    "challenger": h["payload"]["challenger"], "criteria": h["payload"]["criteria"],
                    "intact": verify(h), "status": results[-1]["status"] if results else "NOT_EVALUATED",
                    "evaluations": len(results),
                })
            return out

        @app.get("/api/signals/{symbol}", dependencies=[Depends(auth)])
        def signals(symbol: str) -> dict[str, Any]:
            from datetime import datetime as _dt

            from .marketdata import snapshot_from_dict
            from .signals import compute_signals

            rows = engine.store.list_snapshots(symbol=symbol.upper(), include_fictional=engine.provider.fictional, limit=100_000)
            if not rows:
                raise HTTPException(status_code=404, detail="No recorded snapshot for that symbol yet")
            last = rows[-1]
            return compute_signals(snapshot_from_dict(last["payload"]), _dt.fromisoformat(last["recorded_at"]))

        @app.put("/api/engine/config", dependencies=[Depends(auth)])
        def engine_config(body: EngineConfigBody) -> dict[str, Any]:
            try:
                return engine.set_config(body.model_dump(exclude_none=True)).to_dict()
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.post("/api/paper/pipeline-test", dependencies=[Depends(auth)])
        def pipeline_test(body: PipelineTestBody) -> dict[str, Any]:
            try:
                return engine.pipeline_test_order(body.to_contract(), body.side)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except LiveTradingDisabled as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        @app.post("/api/engine/cycle", dependencies=[Depends(auth)])
        def engine_cycle() -> dict[str, Any]:
            return engine.run_cycle()

        if runner is not None:

            @app.post("/api/engine/start", dependencies=[Depends(auth)])
            def engine_start() -> dict[str, Any]:
                runner.start()
                return runner.status()

            @app.post("/api/engine/stop", dependencies=[Depends(auth)])
            def engine_stop() -> dict[str, Any]:
                runner.stop()
                return runner.status()

    return app
