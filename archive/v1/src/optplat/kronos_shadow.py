"""Kronos shadow forecaster and its registered test K1. Record-only: it never trades, votes or changes a rule.

Owner request 2026-12-01: try Kronos (github.com/shiyu-coder/Kronos, MIT), an open foundation model trained on
candlesticks, on the platform's own data, and let it prove itself before it may influence anything.

What it does, on every completed 5-minute bar of the short-term lane's names, while the market is open:
1. stores the bar (``intraday_bars``, 400 days kept, shared with the intraday lab), so the model has more than today's bars as context;
2. in a background thread, asks Kronos-small for the next ``HORIZON_BARS`` bars from up to ``CONTEXT_BARS`` stored
   bars, and records only the forecast close at the horizon (``kronos_forecasts``);
3. scores each forecast once the target bar is stored: the call is up or down (forecast close against the last close),
   the outcome is the real move over the same 30 minutes, in basis points, signed by the call.

It is optional: off unless ``OPTPLAT_KRONOS=1``, and PyTorch and the Kronos code are not platform dependencies
(``deploy/install_kronos.sh`` installs them next to the platform). If they are missing, it records bars, reports why,
and forecasts nothing.

**K1, registered 2026-12-01 before any forecast exists** (criteria fixed in code below):
* Statement: Kronos-small's 30-minute direction call on SPY, QQQ, IWM, AAPL, NVDA and TSLA is better than chance:
  the real move, signed by the call, is positive on average.
* Only forecasts whose origin bar ENDED on or after 2026-12-02 (New York) count, between 10:00 and 15:00 New York.
* One observation per name per New York day: the mean signed move of that day's forecasts (they overlap in time).
* A fixed sample: the first 120 observations in date order, across at least 20 days and all 6 names. One verdict.
* The bar: over the later 30% of the sample's days, the mean is positive and its day-clustered 95% interval
  (``robustness.day_clustered_ci``: names on one day move together) excludes zero; over the whole sample, the mean is
  still positive after dropping the three best observations. A flat call (forecast equals last close) is not counted.
* No cost is subtracted: K1 asks whether the forecast has direction skill at all. A trading use would need its own
  registered test with costs, and the owner's decision.
* "PASSED_CRITERIA" is not proof of an edge and changes nothing by itself.
"""
from __future__ import annotations

import math
import os
import sys
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from . import robustness
from .market_clock import NY
from .marketdata import MarketDataProvider
from .models import utcnow
from .shortterm import LANE_SYMBOLS, MAX_BAR_AGE_S, completed
from .store import Store

MODEL_ID = "NeoQuasar/Kronos-small"
TOKENIZER_ID = "NeoQuasar/Kronos-Tokenizer-base"
BAR = timedelta(minutes=5)
HORIZON_BARS = 6                 # 30 minutes
CONTEXT_BARS = 400               # what the repo's own 5-minute example uses; Kronos-small accepts up to 512
MIN_CONTEXT = 48                 # four hours of stored bars before the first forecast
SAMPLES = 5                      # forecast paths averaged by Kronos
TEMPERATURE = 1.0
TOP_P = 0.9
ORIGIN_FROM = time(10, 0)        # New York time of the origin bar's end
ORIGIN_UNTIL = time(15, 0)       # so the 30-minute target ends by 15:30, inside the session
DEFAULT_DIR = Path.home() / "Applications/OptionsPlatform/vendor/Kronos"


def enabled(env: Mapping[str, str] = os.environ) -> bool:
    return env.get("OPTPLAT_KRONOS", "") == "1"


class KronosModel:
    """Loads Kronos from a local clone of its repository on first use. Any failure is kept and reported."""

    def __init__(self, repo_dir: Optional[str] = None) -> None:
        self.repo_dir = Path(repo_dir or os.environ.get("OPTPLAT_KRONOS_DIR", "") or DEFAULT_DIR)
        self._predictor: Any = None
        self.load_error: Optional[str] = None

    def _load(self) -> Any:
        if self._predictor is None:
            try:
                self._predictor = self._build()
            except Exception as exc:  # noqa: BLE001 - kept for the report, then raised so no forecast is recorded
                self.load_error = f"{type(exc).__name__}: {str(exc)[:160]}"
                raise
            self.load_error = None
        return self._predictor

    def _build(self) -> Any:
        if not (self.repo_dir / "model").is_dir():
            raise RuntimeError(f"Kronos code not found at {self.repo_dir} (run deploy/install_kronos.sh)")
        if str(self.repo_dir) not in sys.path:
            sys.path.insert(0, str(self.repo_dir))
        from model import Kronos, KronosPredictor, KronosTokenizer  # type: ignore[import-not-found]

        tokenizer = KronosTokenizer.from_pretrained(TOKENIZER_ID)
        model = Kronos.from_pretrained(MODEL_ID)
        return KronosPredictor(model, tokenizer, max_context=512)

    def predict_close(self, bars: Sequence[Mapping[str, Any]], future: Sequence[datetime]) -> float:
        """Forecast close of the last future bar. Bars are stored rows, oldest first; times go in as New York local."""
        import pandas as pd

        predictor = self._load()
        local = lambda ts: ts.astimezone(NY).replace(tzinfo=None)  # noqa: E731
        df = pd.DataFrame({k: [float(b[k]) for b in bars] for k in ("open", "high", "low", "close", "volume")})
        x_ts = pd.Series(pd.to_datetime([local(datetime.fromisoformat(b["ts"])) for b in bars]))
        y_ts = pd.Series(pd.to_datetime([local(t) for t in future]))
        out = predictor.predict(df=df, x_timestamp=x_ts, y_timestamp=y_ts, pred_len=len(future), T=TEMPERATURE,
                                top_p=TOP_P, sample_count=SAMPLES, verbose=False)
        return float(out["close"].iloc[-1])


def origin_ok(last_ts: datetime, now: datetime) -> bool:
    """The newest stored bar may start a forecast: complete, fresh, and ending inside the registered window."""
    end = last_ts + BAR
    if end > now or (now - end).total_seconds() > MAX_BAR_AGE_S:
        return False
    return ORIGIN_FROM <= end.astimezone(NY).time() <= ORIGIN_UNTIL


class KronosShadow:
    def __init__(self, provider: MarketDataProvider, store: Store, model: Any, *,
                 clock: Callable[[], datetime] = utcnow, symbols: Sequence[str] = LANE_SYMBOLS) -> None:
        self.provider, self.store, self.model, self.clock, self.symbols = provider, store, model, clock, tuple(symbols)
        self._worker: Optional[threading.Thread] = None
        self.status: dict[str, Any] = {"last_bars_at": None, "last_forecast_at": None, "made": 0, "errors": []}

    def record_bars(self) -> int:
        now, fict, added, errors = self.clock(), self.provider.fictional, 0, []
        for sym in self.symbols:
            try:
                added += max(0, self.store.record_intraday_bars(sym, completed(self.provider.intraday_bars(sym), now), fict, now))
            except Exception as exc:  # noqa: BLE001 - research only; the reason is shown
                errors.append(f"{sym} bars: {type(exc).__name__}: {str(exc)[:80]}")
        self.status.update(last_bars_at=now.isoformat(), bar_errors=errors)
        return added

    def forecast(self) -> int:
        """One forecast per name for its newest stored bar, if that bar may start one. Returns how many were recorded."""
        now, fict, made, errors = self.clock(), self.provider.fictional, 0, []
        for sym in self.symbols:
            hist = self.store.intraday_history(sym, fict, CONTEXT_BARS)
            if len(hist) < MIN_CONTEXT:
                continue
            last_ts = datetime.fromisoformat(hist[-1]["ts"])
            if not origin_ok(last_ts, now) or self.store.has_kronos_forecast(sym, last_ts, fict):
                continue
            future = [last_ts + BAR * k for k in range(1, HORIZON_BARS + 1)]
            try:
                pred = self.model.predict_close(hist, future)
            except Exception as exc:  # noqa: BLE001 - a model failure means no forecast, never a guess
                errors.append(f"{sym}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            if not (math.isfinite(pred) and pred > 0):
                errors.append(f"{sym}: unusable forecast {pred!r}")
                continue
            made += self.store.record_kronos_forecast(sym, last_ts, now, float(hist[-1]["close"]), pred, HORIZON_BARS,
                                                      len(hist), MODEL_ID, fict)
        self.status.update(last_forecast_at=now.isoformat(), errors=errors, made=self.status["made"] + made)
        return made

    def maybe_run(self) -> None:
        """Store this cycle's bars now; forecast in the background so the trading loop never waits for the model."""
        self.record_bars()
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._forecast_safely, name="kronos-shadow", daemon=True)
            self._worker.start()

    def _forecast_safely(self) -> None:
        try:
            self.forecast()
        except Exception as exc:  # noqa: BLE001
            self.status["errors"] = [f"{type(exc).__name__}: {str(exc)[:120]}"]


# ------------------------------------------------------------------ scoring and K1
K1_FIRST_DAY = date(2026, 12, 2)
K1_SAMPLE = 120
K1_MIN_DAYS = 20
K1_MIN_SYMBOLS = 6
LATER_FRACTION = 0.3
ALPHA = 0.05


def score(store: Store, fictional: bool) -> list[dict[str, Any]]:
    """Every forecast with its outcome, or ``signed_bp`` None while its target bar is not stored."""
    out = []
    for f in store.kronos_forecasts(fictional):
        origin = datetime.fromisoformat(f["origin_ts"])
        target = store.intraday_bar_at(f["symbol"], origin + BAR * f["horizon_bars"], fictional)
        call = (f["pred_close"] > f["last_close"]) - (f["pred_close"] < f["last_close"])
        signed = None
        if target is not None and call != 0 and f["last_close"] > 0:
            signed = call * (target["close"] / f["last_close"] - 1) * 1e4
        out.append({"symbol": f["symbol"], "origin_end": (origin + BAR).isoformat(), "call": call,
                    "day": (origin + BAR).astimezone(NY).date().isoformat(), "signed_bp": signed})
    return out


def k1_observations(scored: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[float]] = {}
    for r in scored:
        end = datetime.fromisoformat(r["origin_end"])
        if r["signed_bp"] is None or end.astimezone(NY).date() < K1_FIRST_DAY:
            continue
        if not ORIGIN_FROM <= end.astimezone(NY).time() <= ORIGIN_UNTIL:
            continue
        groups.setdefault((r["day"], r["symbol"]), []).append(r["signed_bp"])
    obs = [{"day": d, "symbol": s, "signed_bp": sum(v) / len(v), "hits": sum(x > 0 for x in v), "n": len(v)}
           for (d, s), v in groups.items()]
    obs.sort(key=lambda o: (o["day"], o["symbol"]))
    return obs


def k1_evaluate(scored: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    obs = k1_observations(scored)
    out: dict[str, Any] = {"id": "K1", "first_day": K1_FIRST_DAY.isoformat(), "sample_required": K1_SAMPLE,
                           "observations": len(obs), "statement": "Kronos-small's 30-minute direction call beats chance."}
    if len(obs) < K1_SAMPLE:
        return {**out, "verdict": "COLLECTING"}
    fixed = obs[:K1_SAMPLE]
    days = sorted({o["day"] for o in fixed})
    out.update(sample_days=len(days), sample_symbols=len({o["symbol"] for o in fixed}))
    if len(days) < K1_MIN_DAYS or out["sample_symbols"] < K1_MIN_SYMBOLS:
        return {**out, "verdict": "FAILED_CRITERIA", "reason": "fixed sample too concentrated in days or names"}
    later_days = set(days[-max(1, round(len(days) * LATER_FRACTION)):])
    later = [(o["day"], o["signed_bp"]) for o in fixed if o["day"] in later_days]
    ci = robustness.day_clustered_ci(later, ALPHA, ())
    vals = sorted(o["signed_bp"] for o in fixed)
    mean_later = sum(v for _, v in later) / len(later)
    mean_trim = sum(vals[:-3]) / (len(vals) - 3)
    passed = ci is not None and mean_later > 0 and ci[0] > 0 and mean_trim > 0
    return {**out, "verdict": "PASSED_CRITERIA" if passed else "FAILED_CRITERIA",
            "mean_bp": round(sum(vals) / len(vals), 2), "mean_later_bp": round(mean_later, 2),
            "ci_later_bp": None if ci is None else [round(ci[0], 2), round(ci[1], 2)], "ci_level": 1 - ALPHA,
            "mean_without_top3_bp": round(mean_trim, 2),
            "note": "Mechanical check of pre-registered criteria on paper data. Not proof of an edge."}


def report(store: Store, fictional: bool, shadow: Optional[KronosShadow]) -> dict[str, Any]:
    scored = score(store, fictional)
    done = [r for r in scored if r["signed_bp"] is not None]
    return {
        "enabled": shadow is not None, "fictional": fictional, "model": MODEL_ID,
        "horizon_minutes": HORIZON_BARS * 5, "symbols": list(shadow.symbols if shadow else LANE_SYMBOLS),
        "status": dict(shadow.status) if shadow else None,
        "model_error": getattr(getattr(shadow, "model", None), "load_error", None),
        "forecasts": len(scored), "scored": len(done),
        "hit_rate": round(sum(r["signed_bp"] > 0 for r in done) / len(done), 3) if done else None,
        "k1": k1_evaluate(scored),
        "caveats": ["Record-only: Kronos forecasts never trade, vote or change a rule.",
                    "Forecasts overlap in time and names move together; only the K1 verdict, on its fixed sample, counts.",
                    "Bars come from the platform's data feed; delayed or missing bars delay or drop a score."],
    }
