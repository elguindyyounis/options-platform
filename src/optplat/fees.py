"""Trading costs for every simulated fill (owner, 2026-11-30: "we need to also add fees for every single kind of trade").

One model for all of the platform's paper books: the main account (sim broker), the option lanes (including the 10x
challenge and the $1,000 account) and the share lanes. Each figure is what IBKR Pro charges a US customer, rounded
UP where it varies, so a simulated result is never kinder than a real one.

US options, IBKR Pro Tiered, up to 10,000 contracts a month (IBKR options commission page, read 2026-11-30):
  commission per contract: premium under $0.05 -> $0.25, $0.05 to under $0.10 -> $0.50, $0.10 or more -> $0.65;
  at least $1.00 per order.
  plus OCC clearing $0.025 and FINRA CAT $0.0003 per contract, both sides;
  plus the Options Regulatory Fee, which since 2026-07-01 depends on the exchange that fills (IBKR lists $0.00 to
  $0.022 per contract from 2026-11-01): the highest, $0.022, is charged on every fill;
  plus on sells only: SEC $0.0000206 x sale value and FINRA TAF $0.00329 per contract (waived Oct 1 to Dec 31 2026;
  charged anyway, to be safe).
  Exchange liquidity fees are not in this table; the IBKR paper mirror reports what IBKR really charged.

US shares, IBKR Pro Fixed: $0.005 a share, at least $1.00 and at most 1% of the trade's value; plus SEC on sells.
  (From IBKR's published Fixed schedule; re-check against IBKR's stock commission page.)

Pure functions; nothing here places or changes an order.
"""
from __future__ import annotations

OPTION_MULTIPLIER = 100
OPT_TIERS = ((0.05, 0.25), (0.10, 0.50))  # (premium below, commission per contract); otherwise OPT_STD
OPT_STD = 0.65
OPT_MIN_ORDER = 1.00
OCC_CLEARING = 0.025
CAT = 0.0003
ORF_MAX = 0.022
SEC_RATE = 0.0000206
TAF_OPTION = 0.00329
SHARE_RATE = 0.005
SHARE_MIN_ORDER = 1.00
SHARE_MAX_PCT = 1.0

BUY, SELL = "buy", "sell"
SOURCE = "IBKR Pro Tiered options / Fixed shares, read 2026-11-30; highest regulatory fee assumed"


def _commission_per_contract(premium: float) -> float:
    for below, fee in OPT_TIERS:
        if premium < below:
            return fee
    return OPT_STD


def option_fees(quantity: int, premium: float, side: str, multiplier: int = OPTION_MULTIPLIER) -> float:
    """All costs of one option order of ``quantity`` contracts at ``premium`` per share, in dollars."""
    q = int(quantity)
    if q <= 0:
        return 0.0
    commission = max(OPT_MIN_ORDER, q * _commission_per_contract(float(premium)))
    third_party = q * (OCC_CLEARING + CAT + ORF_MAX)
    if side == SELL:
        third_party += SEC_RATE * float(premium) * multiplier * q + TAF_OPTION * q
    return round(commission + third_party, 2)


def share_fees(quantity: int, price: float, side: str) -> float:
    """All costs of one share order, in dollars."""
    q = int(quantity)
    if q <= 0:
        return 0.0
    value = q * float(price)
    commission = min(max(SHARE_MIN_ORDER, q * SHARE_RATE), value * SHARE_MAX_PCT / 100) if value > 0 else SHARE_MIN_ORDER
    sec = SEC_RATE * value if side == SELL else 0.0
    return round(commission + sec, 2)


def round_trip_option(quantity: int, entry: float, exit_: float) -> float:
    return round(option_fees(quantity, entry, BUY) + option_fees(quantity, exit_, SELL), 2)
