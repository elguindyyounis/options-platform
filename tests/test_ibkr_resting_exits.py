"""Resting exits at IBKR paper (owner decision 2026-11-30): synthetic fixtures only, no connection to IBKR."""
from types import SimpleNamespace

import pytest

from helpers import CONTRACT, make_intent
from optplat.broker import BrokerRejected, ibkr
from optplat.broker.mirror import MirroredSimBroker
from optplat.models import BrokerOrderStatus, Side
from test_ibkr_conformance import ACCOUNT, FakeApi, FakeIB, run_inline


class Api(FakeApi):
    @staticmethod
    def StopLimitOrder(action, qty, lmt, stop, **kw):
        return SimpleNamespace(action=action, totalQuantity=qty, lmtPrice=lmt, auxPrice=stop, orderType="STP LMT", **kw)


class IB(FakeIB):
    def placeOrder(self, contract, order):
        if order.orderType == "STP LMT" or (order.action == "SELL" and getattr(order, "ocaGroup", "")):
            self.placed.append(order)   # resting exits rest: the stop has not triggered, the target is above the bid
            trade = SimpleNamespace(contract=contract, order=order,
                                    orderStatus=SimpleNamespace(status="Submitted", filled=0, avgFillPrice=0.0))
            self._trades.append(trade)
            return trade
        return super().placeOrder(contract, order)


def broker(ib=None):
    return ibkr.IBKRPaperBroker(ib=ib or IB(), api=Api, runner=run_inline)


@pytest.fixture(autouse=True)
def paper_env(monkeypatch):
    monkeypatch.setenv("IBKR_PAPER_ACCOUNT", ACCOUNT)
    monkeypatch.setenv("IBKR_PAPER_PORT", "7497")
    monkeypatch.delenv("IBKR_HOST", raising=False)
    monkeypatch.setattr(ibkr, "SETTLE_S", 0.0)


def bought(qty=4):
    ib = IB()
    b = broker(ib)
    b.submit_limit_order(make_intent(qty=qty, limit=2.50))     # fills at the ask, 2.00
    return ib, b


def test_exits_rest_as_one_gtc_oca_pair_of_sells_never_a_market_order():
    ib, b = bought()
    legs = b.place_resting_exits("key-00000001", CONTRACT, 4, 2.83, 1.41, 1.12)
    tp, sl = ib.placed[1], ib.placed[2]
    assert (tp.orderType, tp.action, tp.lmtPrice, tp.orderRef) == ("LMT", "SELL", 2.85, "optplat:key-00000001-tp")
    assert (sl.orderType, sl.action, sl.auxPrice, sl.lmtPrice, sl.orderRef) == ("STP LMT", "SELL", 1.40, 1.10,
                                                                                "optplat:key-00000001-sl")
    for o in (tp, sl):
        assert (o.tif, o.account, o.outsideRth, o.ocaType, o.totalQuantity) == ("GTC", ACCOUNT, False, 2, 4)
        assert o.ocaGroup == "optplat:key-00000001-exit"
    assert all(o.orderType != "MKT" for o in ib.placed)
    assert {k: v.status for k, v in legs.items()} == {"-tp": "SUBMITTED", "-sl": "SUBMITTED"}


def test_resting_exits_are_idempotent_by_key():
    ib, b = bought()
    b.place_resting_exits("key-00000001", CONTRACT, 4, 2.80, 1.40, 1.10)
    b.place_resting_exits("key-00000001", CONTRACT, 4, 2.80, 1.40, 1.10)
    assert len(ib.placed) == 3


@pytest.mark.parametrize("qty,tp,trig,lim", [(5, 2.8, 1.4, 1.1), (ibkr.MAX_CONTRACTS_PER_ORDER + 1, 2.8, 1.4, 1.1),
                                             (4, 1.4, 1.4, 1.1), (4, 2.8, 1.4, 1.5), (4, 2.8, 0.0, 0.0),
                                             (4, float("nan"), 1.4, 1.1)])
def test_refuses_more_than_held_or_prices_out_of_order(qty, tp, trig, lim):
    ib, b = bought()
    with pytest.raises(BrokerRejected):
        b.place_resting_exits("key-00000001", CONTRACT, qty, tp, trig, lim)
    assert len(ib.placed) == 1


def test_the_pair_holds_the_contracts_once_and_is_lifted_before_the_platform_sells():
    ib, b = bought()
    b.place_resting_exits("key-00000001", CONTRACT, 4, 2.80, 1.40, 1.10)
    assert b._our_net(777) == 0                                       # 4 bought, held once by the pair (not 8)
    with pytest.raises(BrokerRejected):
        b.submit_limit_order(make_intent("sell-1", qty=1, limit=1.00, side=Side.SELL_TO_CLOSE))
    lifted = b.cancel_resting_exits(CONTRACT)
    assert [s.status for s in lifted] == ["CANCELLED", "CANCELLED"]
    assert b.submit_limit_order(make_intent("sell-2", qty=4, limit=1.00, side=Side.SELL_TO_CLOSE)).status == "FILLED"


def test_a_target_over_the_premium_ceiling_is_left_out_but_the_stop_still_rests():
    ib, b = bought()
    legs = b.place_resting_exits("key-00000001", CONTRACT, 4, 13.00, 1.40, 1.10)    # 4 x 13 x 100 > $5,000
    assert legs["-tp"] is None and legs["-sl"].status == "SUBMITTED" and len(ib.placed) == 2


# ---- the mirror rests the main account's own levels once a buy has filled ---------------------------------------------

class FakeMirror:
    def __init__(self, status="FILLED"):
        self.calls, self.status, self.next = [], status, None

    def submit_limit_order(self, intent):
        self.calls.append(("submit", intent.idempotency_key, intent.side))
        filled = intent.quantity if self.status == "FILLED" else 0
        return BrokerOrderStatus("ibkr:" + intent.idempotency_key, intent.idempotency_key, self.status, filled,
                                 2.00 if filled else None)

    def get_order_status(self, broker_order_id):
        return self.next

    def place_resting_exits(self, key, contract, qty, target, trigger, limit):
        self.calls.append(("exits", key, qty, target, trigger, limit))
        return {"-tp": BrokerOrderStatus("ibkr:x", key + "-tp", "SUBMITTED", 0, None),
                "-sl": BrokerOrderStatus("ibkr:y", key + "-sl", "SUBMITTED", 0, None)}

    def cancel_resting_exits(self, contract):
        self.calls.append(("lift", contract))
        return []


def mirrored(m, pcts=(40.0, 30.0)):
    from helpers import make_quote
    b = MirroredSimBroker(m, background=False)
    events = []
    b.attach_audit(lambda kind, oid, payload: events.append((kind, payload)))
    b.set_quote(make_quote())
    b.exit_pcts = (lambda: pcts) if pcts else None
    return b, events


def test_a_filled_mirrored_buy_rests_the_main_accounts_take_profit_and_stop():
    m = FakeMirror()
    b, events = mirrored(m)
    b.submit_limit_order(make_intent(limit=2.50))
    assert m.calls[1] == ("exits", "key-00000001", 4, 2.8, 1.4, 1.12)   # entry 2.00: +40%, -30%, stop limit 20% lower
    assert events[-1][0] == "ibkr_mirror_exits" and events[-1][1]["legs"] == {"-tp": "SUBMITTED", "-sl": "SUBMITTED"}


def test_a_mirrored_sell_lifts_the_exits_first():
    m = FakeMirror()
    b, _ = mirrored(m)
    b.submit_limit_order(make_intent(limit=2.50))
    b.submit_limit_order(make_intent("sell-1", qty=4, limit=1.00, side=Side.SELL_TO_CLOSE))
    assert [c[0] for c in m.calls] == ["submit", "exits", "lift", "submit"]


def test_a_working_buy_gets_its_exits_when_the_read_back_sees_the_fill():
    m = FakeMirror(status="SUBMITTED")
    b, _ = mirrored(m)
    b.submit_limit_order(make_intent(limit=2.50))
    assert [c[0] for c in m.calls] == ["submit"]
    m.next = BrokerOrderStatus("ibkr:key-00000001", "key-00000001", "FILLED", 3, 2.10)
    b.poll_working()
    assert m.calls[-1][:3] == ("exits", "key-00000001", 3) and m.calls[-1][3] == pytest.approx(2.94)
    b.poll_working()
    assert sum(1 for c in m.calls if c[0] == "exits") == 1


def test_no_exits_without_levels_or_when_switched_off(monkeypatch):
    m = FakeMirror()
    b, _ = mirrored(m, pcts=None)
    b.submit_limit_order(make_intent(limit=2.50))
    monkeypatch.setenv("OPTPLAT_IBKR_RESTING_EXITS", "0")
    b2, _ = mirrored(m)
    b2.submit_limit_order(make_intent("key-2", limit=2.50))
    assert [c[0] for c in m.calls] == ["submit", "submit"]


def test_a_refused_or_failed_exit_is_audited_and_never_touches_the_simulator():
    class Refusing(FakeMirror):
        def place_resting_exits(self, *a):
            raise BrokerRejected("holds 0")
    b, events = mirrored(Refusing())
    s = b.submit_limit_order(make_intent(limit=2.50))
    assert s.status == "FILLED" and b.get_positions()[0].quantity == 4
    assert events[-1][0] == "ibkr_mirror_exits_rejected"


def test_main_gives_the_mirror_the_main_accounts_exit_levels():
    import inspect
    from optplat import __main__ as entry
    assert "broker.exit_pcts = lambda: (engine.config().take_profit_pct, engine.config().stop_loss_pct)" in \
        inspect.getsource(entry)
