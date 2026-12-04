"""Lanes the owner has paused: they open no new trades. Trades already open keep their normal exits.

Owner decision 2026-12-02 (simplify: "keep our successful lanes that are almost there"): the lanes below stopped opening
trades. Each one lost money or broke even, and its rule failed a backtest on price history (the daily lab rejected
``pullback-trend``, the swing rule; the live EMA9/VWAP signal on shares lost or broke even on SPY, QQQ and NVDA over 6
months of 5-minute bars). Their records, tests (SW1, ST1) and open trades stay. Pausing only removes entries, so it can
never add risk. ``OPTPLAT_PAUSED_LANES`` (comma-separated lane ids) pauses more lanes; it cannot unpause these.

Owner decision 2026-12-04 (v2, project doc BLUEPRINT-V2): every v1 lane, the main account and every lab lane stop
opening trades from ``V1_FREEZE_AT``, the morning after the 72-hour test's verdict, so that test's last session runs
as planned. Open trades keep their exits; data recording and the nightly lab keep running. Nothing can unfreeze it
except a code change: v2 strategies start on the v2 branch's promotion ladder instead.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Mapping, Optional

PAUSED_BY_OWNER: dict[str, str] = {
    "swing-options-aggr": "paused by the owner 2026-12-02: -$10,032 on 3 closed trades; swing rule failed the backtest",
    "swing-options-base": "paused by the owner 2026-12-02: same swing rule, which failed the backtest",
    "swing-pullback": "paused by the owner 2026-12-02: 1 win in 12 (-$1,105); swing rule failed the backtest",
    "shortterm-ema9-vwap": "paused by the owner 2026-12-02: 33 trades, -$16; the signal on shares has no edge in the backtest",
}


V1_FREEZE_AT: Optional[datetime] = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)  # Sat 16:00 Bangkok
V1_FROZEN = "paused 2026-12-05: owner chose v2 (2026-12-04); v1 lanes open nothing new, open trades keep their exits"


def paused(lane: str, env: Mapping[str, str] = os.environ, now: Optional[datetime] = None) -> Optional[str]:
    """Why ``lane`` (a lane id, or ``main`` for the main account) may not open a trade, or None if it may."""
    if V1_FREEZE_AT is not None and (now or datetime.now(timezone.utc)) >= V1_FREEZE_AT:
        return V1_FROZEN
    if lane in PAUSED_BY_OWNER:
        return PAUSED_BY_OWNER[lane]
    extra = {x.strip() for x in env.get("OPTPLAT_PAUSED_LANES", "").split(",") if x.strip()}
    return "paused in config (OPTPLAT_PAUSED_LANES)" if lane in extra else None
