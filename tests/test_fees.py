"""The trading-cost model every paper book uses (owner, 2026-11-30)."""
import pytest

from optplat.fees import BUY, SELL, option_fees, round_trip_option, share_fees


def test_option_commission_follows_the_ibkr_premium_tiers_and_order_minimum():
    third = 0.025 + 0.0003 + 0.022  # OCC + CAT + the highest ORF, per contract
    assert option_fees(1, 2.00, BUY) == round(1.00 + third, 2)            # 0.65 < the $1 minimum
    assert option_fees(10, 2.00, BUY) == round(6.50 + 10 * third, 2)
    assert option_fees(10, 0.07, BUY) == round(5.00 + 10 * third, 2)      # $0.05 to $0.10: $0.50
    assert option_fees(10, 0.03, BUY) == round(2.50 + 10 * third, 2)      # under $0.05: $0.25
    assert option_fees(0, 2.00, BUY) == 0.0


def test_sells_also_pay_the_sec_and_taf_fees():
    assert option_fees(10, 2.00, SELL) > option_fees(10, 2.00, BUY)
    assert option_fees(10, 2.00, SELL) - option_fees(10, 2.00, BUY) == pytest.approx(0.0000206 * 2000 + 0.00329 * 10, abs=0.011)


def test_a_one_contract_cheap_option_pays_a_large_share_in_fees():
    # The $1,000 account buys contracts of $1.00 or less: one contract at $0.50 costs $50, the round trip about $2.10.
    rt = round_trip_option(1, 0.50, 0.50)
    assert 2.0 <= rt <= 2.2 and rt / 50 > 0.04


def test_share_fees_have_a_minimum_and_a_cap():
    assert share_fees(100, 50.0, BUY) == 1.00                      # 100 x $0.005 = $0.50, minimum $1
    assert share_fees(1000, 50.0, BUY) == 5.00
    assert share_fees(1, 5.0, BUY) == 0.05                         # capped at 1% of a $5 trade
    assert share_fees(1000, 50.0, SELL) == pytest.approx(5.00 + 0.0000206 * 50_000, abs=0.01)
