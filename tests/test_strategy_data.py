import math
from pathlib import Path
from datetime import date, timedelta

from helpers import NOW
from optplat.marketdata import (
    ChainRow,
    DemoDataProvider,
    MarketSnapshot,
    StaticDataProvider,
    bs_price,
    rows_from_records,
)
from optplat.models import OptionContract, Right
from optplat.pricing import buy_limit_for, sell_limit_for
from optplat.strategy import LiquidTrendStrategy

EXPIRY = NOW.date() + timedelta(days=60)


def row(strike=160.0, right=Right.CALL, bid=4.90, ask=5.10, vol=200, oi=2000, expiry=EXPIRY):
    return ChainRow(OptionContract("AAA", expiry, right, strike), bid, ask, vol, oi, 0.3)


def snap(closes, rows, underlying=None):
    return MarketSnapshot("AAA", underlying or closes[-1], tuple(closes), tuple(rows), NOW, "test", True)


UP = [100.0 + i for i in range(60)]
DOWN = [200.0 - i for i in range(60)]
FLAT = [100.0 + (i % 2) for i in range(60)]


# ---------------------------------------------------------------- strategy
def test_uptrend_proposes_calls_only():
    rows = [row(160, Right.CALL), row(160, Right.PUT)]
    proposals = LiquidTrendStrategy().propose(snap(UP, rows), NOW)
    assert [p.contract.right for p in proposals] == [Right.CALL]
    assert proposals[0].rationale["trend"] == "UP"
    assert proposals[0].limit_price == buy_limit_for(5.10)


def test_downtrend_proposes_puts_only():
    rows = [row(140, Right.CALL), row(140, Right.PUT)]
    proposals = LiquidTrendStrategy().propose(snap(DOWN, rows), NOW)
    assert [p.contract.right for p in proposals] == [Right.PUT]


def test_no_clear_trend_or_short_history_means_no_proposals():
    assert LiquidTrendStrategy().propose(snap(FLAT, [row(100)]), NOW) == []
    assert LiquidTrendStrategy().propose(snap(UP[:30], [row(130)]), NOW) == []


def test_filters_drop_illiquid_wide_far_or_mis_dated_contracts():
    rows = [
        row(160, bid=3.0, ask=5.10),                       # spread too wide
        row(160, oi=100),                                  # open interest too low
        row(160, vol=5),                                   # volume too low
        row(200),                                          # too far from the money
        row(160, expiry=NOW.date() + timedelta(days=10)),  # too soon
        row(160, expiry=NOW.date() + timedelta(days=400)), # too far out
        row(160, bid=0.0, ask=0.05),                       # no bid
        row(160, bid=5.20, ask=5.10),                      # crossed
    ]
    assert LiquidTrendStrategy().propose(snap(UP, rows), NOW) == []


def test_best_scoring_contract_comes_first_and_ordering_is_deterministic():
    tight_atm = row(160, bid=4.95, ask=5.05, oi=3000)
    looser = row(165, bid=3.00, ask=3.20, oi=800)
    result = LiquidTrendStrategy().propose(snap(UP, [looser, tight_atm]), NOW)
    assert result[0].contract.strike == 160
    assert result == LiquidTrendStrategy().propose(snap(UP, [tight_atm, looser]), NOW)


# ---------------------------------------------------------------- pricing helpers
def test_buy_limit_stays_within_policy_and_is_fillable_by_the_sim():
    for cents in range(1, 3000):
        ask = cents / 100
        limit = buy_limit_for(ask)
        assert ask - 1e-9 <= limit <= ask * 1.01 + 1e-9, ask
        assert limit >= round(ask * 1.005, 2) - 1e-9, ask  # sim fills at ask + 0.5% slippage


def test_sell_limit_stays_within_policy_and_is_fillable_by_the_sim():
    for cents in range(1, 3000):
        bid = cents / 100
        limit = sell_limit_for(bid)
        assert bid * 0.97 - 1e-9 <= limit <= bid + 1e-9, bid
        assert limit <= round(bid * 0.995, 2) + 1e-9, bid  # sim fills at bid - 0.5% slippage


# ---------------------------------------------------------------- providers
def clock():
    return NOW


def test_demo_provider_is_deterministic_and_internally_consistent():
    a = DemoDataProvider(clock=clock).snapshot("SPY")
    b = DemoDataProvider(clock=clock).snapshot("SPY")
    assert a == b and a.fictional and a.timestamp_verified
    assert a.rows and all(0 < r.bid <= r.ask for r in a.rows)
    assert all(r.contract.expiry >= NOW.date() + timedelta(days=7) for r in a.rows)


def test_demo_provider_advance_moves_prices_and_quotes_follow():
    p = DemoDataProvider(clock=clock)
    first = p.snapshot("SPY")
    p.advance()
    second = p.snapshot("SPY")
    assert second.underlying != first.underlying
    c = second.rows[0].contract
    q = p.quotes_for([c])[0]
    assert q.contract == c and q.timestamp_verified and q.as_of == NOW


def test_demo_market_trends_let_the_baseline_strategy_trade_both_directions():
    p = DemoDataProvider(clock=clock)
    strategy = LiquidTrendStrategy()
    spy = strategy.propose(p.snapshot("SPY"), NOW)
    qqq = strategy.propose(p.snapshot("QQQ"), NOW)
    assert spy and all(x.contract.right is Right.CALL for x in spy)
    assert qqq and all(x.contract.right is Right.PUT for x in qqq)


def test_black_scholes_sanity():
    call = bs_price(100, 100, 0.5, 0.3, 0.04, Right.CALL)
    put = bs_price(100, 100, 0.5, 0.3, 0.04, Right.PUT)
    assert 0 < put < call < 100
    assert math.isclose(call - put, 100 - 100 * math.exp(-0.04 * 0.5), rel_tol=1e-9)  # put-call parity
    assert bs_price(110, 100, 0, 0.3, 0.04, Right.CALL) == 10


def test_static_provider_follows_the_injected_clock():
    p = StaticDataProvider(clock)
    p.set_snapshot(snap(UP, [row()]))
    assert p.snapshot("AAA").as_of == NOW
    c = row().contract
    assert p.quotes_for([c])[0].timestamp_verified is True
    assert p.quotes_for([OptionContract("ZZZ", EXPIRY, Right.CALL, 1.0)]) == []


def test_yahoo_style_records_are_mapped_and_bad_rows_dropped():
    records = [
        {"strike": 100, "bid": 1.0, "ask": 1.2, "volume": 10, "openInterest": 50, "impliedVolatility": 0.4},
        {"strike": 105, "bid": float("nan"), "ask": 1.0},          # NaN bid
        {"strike": 110, "bid": 2.0, "ask": 1.0},                   # crossed
        {"strike": 115, "bid": 0.0, "ask": 0.0},                   # zero ask
        {"strike": -5, "bid": 1.0, "ask": 1.2},                    # bad strike
        {"strike": 120, "bid": 0.5, "ask": 0.7, "volume": float("nan"), "impliedVolatility": 50},
    ]
    rows = rows_from_records(records, "SPY", date(2027, 1, 15), Right.CALL)
    assert [r.contract.strike for r in rows] == [100.0, 120.0]
    assert rows[0].volume == 10 and rows[0].open_interest == 50 and rows[0].iv == 0.4
    assert rows[1].volume is None and rows[1].iv is None  # NaN volume and absurd IV become unknown, not guessed


# ------------------------------------------------ explain_no_proposal (display only)
def test_explain_flat_trend_and_short_history():
    s = LiquidTrendStrategy()
    assert "No clear trend" in s.explain_no_proposal(snap(FLAT, [row()]), NOW)
    assert "Fewer than 50" in s.explain_no_proposal(snap(UP[:10], [row()]), NOW)


def test_explain_counts_why_each_contract_failed():
    s = LiquidTrendStrategy()
    rows = [row(160, bid=1.0, ask=5.0), row(161, vol=1), row(150, expiry=NOW.date() + timedelta(days=5)), row(400)]
    text = s.explain_no_proposal(snap(UP, rows), NOW)
    assert "Trend is up" in text
    for part in ("1 bid/ask spread too wide", "1 volume or open interest too low",
                 "1 expiry outside the allowed window", "1 strike too far"):
        assert part in text


def test_explain_separates_unreported_volume_oi_from_low_values():
    s = LiquidTrendStrategy()
    rows = [row(160, vol=None), row(161, oi=None), row(162, vol=1)]
    text = s.explain_no_proposal(snap(UP, rows), NOW)
    # 2026-12-02: the two causes are named apart (volume is IBKR's, open interest Yahoo's prior-session figure).
    assert "1 volume not reported by IBKR" in text
    assert "1 open interest not found" in text
    assert "1 volume or open interest too low" in text
    assert s.propose(snap(UP, rows), NOW) == []  # unknown stays fail-closed: still never proposed


def test_explain_never_changes_proposals():
    s = LiquidTrendStrategy()
    sn = snap(UP, [row(160)])
    before = s.propose(sn, NOW)
    s.explain_no_proposal(sn, NOW)
    assert s.propose(sn, NOW) == before


# ------------------------------------------------ last-trade age (display only)
def test_last_trade_time_is_parsed_or_unknown():
    from datetime import datetime, timezone
    recs = [
        {"strike": 100, "bid": 1.0, "ask": 1.2, "lastTradeDate": "2026-11-13T20:59:00+00:00"},
        {"strike": 101, "bid": 1.0, "ask": 1.2, "lastTradeDate": datetime(2026, 11, 13, 15, 0)},  # naive -> UTC
        {"strike": 102, "bid": 1.0, "ask": 1.2, "lastTradeDate": "garbage"},
        {"strike": 103, "bid": 1.0, "ask": 1.2},
    ]
    rows = rows_from_records(recs, "SPY", date(2027, 1, 15), Right.CALL)
    assert rows[0].last_trade_at == datetime(2026, 11, 13, 20, 59, tzinfo=timezone.utc)
    assert rows[1].last_trade_at == datetime(2026, 11, 13, 15, 0, tzinfo=timezone.utc)
    assert rows[2].last_trade_at is None and rows[3].last_trade_at is None


def test_age_hours_helper_never_guesses():
    from datetime import datetime, timezone
    from optplat.engine import _age_hours
    now = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)
    assert _age_hours("2026-11-16T12:00:00+00:00", now) == 3.0
    assert _age_hours(None, now) is None
    assert _age_hours("2026-11-16T12:00:00", now) is None  # naive time: unknown, not assumed
    assert _age_hours("2026-11-17T12:00:00+00:00", now) is None  # future: unknown



# ---- movement floor (owner decision 2026-12-01, after the TLT call) ----------------------------------------------

def _closes(daily_pct: float, n: int = 60, start: float = 100.0) -> list[float]:
    """An uptrend that zig-zags: +2x then -x, so the trend holds and the daily moves are about `daily_pct`."""
    out, px = [], start
    for i in range(n):
        px *= 1 + (2 * daily_pct if i % 2 == 0 else -daily_pct) / 100
        out.append(px)
    return out


def test_yearly_move_is_annualized_daily_stdev_and_unknown_when_short():
    from optplat.strategy import yearly_move_pct
    assert yearly_move_pct([100.0] * 10) is None
    assert yearly_move_pct([100.0] * 21) == 0.0
    assert yearly_move_pct([100.0] * 20 + [float("nan")]) is None
    calm, wild = yearly_move_pct(_closes(0.5)), yearly_move_pct(_closes(3.0))
    assert calm is not None and wild is not None and calm < 30 < wild


def test_movement_floor_skips_a_calm_name_says_why_and_leaves_the_inner_rule_alone():
    import pytest
    from optplat.strategy import MovementFloor
    inner = LiquidTrendStrategy()
    s = MovementFloor(inner, 30)
    assert s.name == "liquid-trend" and s.version == "0.1.0+move30" and inner.version == "0.1.0"
    for pct, expect in ((0.5, 0), (3.0, 1)):
        closes = _closes(pct)
        sn = snap(closes, [row(round(closes[-1]), Right.CALL)])
        assert len(inner.propose(sn, NOW)) == 1  # the wrapped rule on its own takes both
        got = s.propose(sn, NOW)
        assert len(got) == expect
        if expect:
            assert got[0].rationale["yearly_move_pct"] > 30 and got[0].rationale["strategy"].endswith("+move30")
        else:
            why = s.explain_no_proposal(sn, NOW)
            assert why.startswith("Moves too little") and "30% a year" in why
    assert "Too few daily closes" in s.moves_too_little([100.0] * 5)  # unknown means no trade
    assert s.explain_no_proposal(snap(_closes(3.0), []), NOW) == inner.explain_no_proposal(snap(_closes(3.0), []), NOW)
    for bad in (0, -1, 301, float("nan")):
        with pytest.raises(ValueError):
            MovementFloor(inner, bad)


def test_the_options_account_uses_the_movement_floor():
    src = (Path(__file__).resolve().parents[1] / "src" / "optplat" / "__main__.py").read_text()
    assert "MAIN_MIN_YEARLY_MOVE_PCT = 30.0" in src and "MovementFloor(TrendStrengthGate(" in src


def test_trend_strength_matches_tra_and_refuses_a_range():
    from optplat.strategy import TrendStrengthGate, trend_strength
    tlt = [81.84, 81.73, 81.11, 81.76, 81.93, 81.92, 81.96, 80.88, 80.92, 79.72, 79.38, 79.38, 79.55, 80.22, 80.35,
           81.45, 81.69, 81.49, 82.24, 81.27, 81.105]  # TLT daily closes to 2026-11-30 (TradingView)
    assert round(trend_strength(tlt), 2) == -0.38
    assert trend_strength([1.0] * 5) is None and trend_strength([100.0] * 21) == 0.0
    steady = [100.0 + i for i in range(60)]
    assert round(trend_strength(steady), 2) == round(20 ** 0.5, 2)  # a straight line is as strong as it gets

    inner = LiquidTrendStrategy()
    g = TrendStrengthGate(inner, 1.0)
    assert g.version == "0.1.0+trend1" and g.name == "liquid-trend"
    choppy = [100.0 + i * 0.3 + (3 if i % 2 else -3) for i in range(60)]  # 20/50-day order says up, path is a range
    sn = snap(choppy, [row(round(choppy[-1]), Right.CALL)])
    assert len(inner.propose(sn, NOW)) == 1 and g.propose(sn, NOW) == []
    assert "range" in g.explain_no_proposal(sn, NOW) and "no trend trade" in g.explain_no_proposal(sn, NOW)
    sn2 = snap(steady, [row(round(steady[-1]), Right.CALL)])
    got = g.propose(sn2, NOW)
    assert len(got) == 1 and got[0].rationale["trend_strength_20d"] > 1 and got[0].rationale["strategy"].endswith("+trend1")
    import pytest
    for bad in (0, -1, 6, float("nan")):
        with pytest.raises(ValueError):
            TrendStrengthGate(inner, bad)


def test_options_account_stacks_both_checks():
    src = (Path(__file__).resolve().parents[1] / "src" / "optplat" / "__main__.py").read_text()
    assert "MovementFloor(TrendStrengthGate(LiquidTrendStrategy(" in src and "MAIN_MIN_TREND_STRENGTH = 1.0" in src
