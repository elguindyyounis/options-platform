"""Deterministic in-memory paper broker with conservative fills.

Buys fill at ask plus slippage, and only when the limit covers that price. Anything else rests
unfilled. It never invents a fill from a missing quote.
"""
from __future__ import annotations

import threading
from typing import Any, Iterable, Optional

from .. import fees as fee_mod
from ..models import (
    STATUS_CANCELLED,
    STATUS_FILLED,
    STATUS_SUBMITTED,
    Account,
    BrokerOrderStatus,
    Mode,
    OptionContract,
    Order,
    OrderIntent,
    Position,
    Quote,
    Side,
)
from .base import BrokerAdapter, BrokerRejected, QuoteUnavailable


class SimBroker(BrokerAdapter):
    mode = Mode.PAPER
    name = "sim"

    def __init__(self, starting_cash: float = 100_000.0, slippage_pct: float = 0.5) -> None:
        self.cash = float(starting_cash)
        self.starting_cash = float(starting_cash)
        self.slippage_pct = float(slippage_pct)
        self._quotes: dict[OptionContract, Quote] = {}
        self._orders: dict[str, dict[str, Any]] = {}
        self._by_client: dict[str, str] = {}
        self._positions: dict[OptionContract, list[float]] = {}  # contract -> [qty, avg_cost]
        self._seq = 0
        self._lock = threading.RLock()

    # ---- restart recovery ----------------------------------------------
    def restore(self, orders: Iterable[Order]) -> dict[str, Any]:
        """Rebuild cash and positions by replaying the FILLED orders saved in the database. Pass them as ``Store.list_orders`` returns them (newest first);
        they are replayed oldest first, and orders with the same timestamp keep their stored order.

        This broker keeps everything in memory, so without this a restart silently forgot open positions and reset
        cash to the starting amount, which hid real simulated losses. Anything that does not add up (a sell with
        nothing to sell, a fill with no price) is reported in ``warnings`` and skipped, never guessed. Resting
        orders are not restored: they have no fill to replay."""
        warnings: list[str] = []
        applied = 0
        with self._lock:
            for order in sorted(reversed(list(orders)), key=lambda o: o.created_at):
                if order.state.value != STATUS_FILLED:
                    continue
                intent = order.intent
                if not order.broker_order_id or not order.avg_fill_price or order.filled_qty <= 0:
                    warnings.append(f"order {order.id[:8]} is FILLED but has no broker id, price or quantity; skipped")
                    continue
                qty, avg = self._positions.get(intent.contract, [0, 0.0])
                mult = intent.contract.multiplier
                price, n = float(order.avg_fill_price), int(order.filled_qty)
                if intent.side is Side.SELL_TO_CLOSE:
                    if qty < n:
                        warnings.append(f"order {order.id[:8]} sells {n} {intent.contract.occ_symbol.strip()} but only {int(qty)} are held; skipped")
                        continue
                    self.cash += price * mult * n - fee_mod.option_fees(n, price, fee_mod.SELL, mult)
                    if qty - n > 0:
                        self._positions[intent.contract] = [qty - n, avg]
                    else:
                        self._positions.pop(intent.contract, None)
                else:
                    self.cash -= price * mult * n + fee_mod.option_fees(n, price, fee_mod.BUY, mult)
                    self._positions[intent.contract] = [qty + n, (avg * qty + price * n) / (qty + n)]
                self._orders[order.broker_order_id] = {
                    "id": order.broker_order_id, "client_id": intent.idempotency_key, "intent": intent,
                    "status": STATUS_FILLED, "filled_qty": n, "avg_fill_price": price,
                }
                self._by_client[intent.idempotency_key] = order.broker_order_id
                try:
                    self._seq = max(self._seq, int(order.broker_order_id.rsplit("-", 1)[-1]))
                except ValueError:
                    pass
                applied += 1
            if self.cash < 0:
                warnings.append(f"cash is negative after replay ({self.cash:,.2f}); the order history may be incomplete")
            return {"orders_replayed": applied, "open_positions": len(self._positions), "cash": round(self.cash, 2), "warnings": warnings}

    # ---- test / demo hooks -------------------------------------------
    def set_quote(self, quote: Quote) -> None:
        with self._lock:
            self._quotes[quote.contract] = quote
            for rec in self._orders.values():
                if rec["status"] == STATUS_SUBMITTED and rec["intent"].contract == quote.contract:
                    self._try_fill(rec, quote)

    # ---- BrokerAdapter -----------------------------------------------
    mirror_disabled_reason: Optional[str] = None  # set when IBKR mirroring was asked for but its settings are invalid

    def healthcheck(self) -> dict[str, Any]:
        out = {"connected": True, "broker": self.name, "mode": self.mode.value}
        if self.mirror_disabled_reason:
            out["ibkr_mirror"] = {"state": "disabled", "reason": self.mirror_disabled_reason}
        return out

    def get_quote(self, contract: OptionContract) -> Quote:
        with self._lock:
            quote = self._quotes.get(contract)
        if quote is None:
            raise QuoteUnavailable(f"No simulated quote for {contract.occ_symbol}")
        return quote

    def get_account(self) -> Account:
        with self._lock:
            open_premium = 0.0
            marks = 0.0
            carried = 0
            for contract, (qty, avg_cost) in self._positions.items():
                if qty <= 0:
                    continue
                open_premium += avg_cost * contract.multiplier * qty
                quote = self._quotes.get(contract)
                if quote and quote.is_valid():
                    mark = quote.bid
                else:
                    mark = avg_cost
                    carried += 1
                marks += mark * contract.multiplier * qty
            return Account(
                equity=round(self.cash + marks, 2),
                cash=round(self.cash, 2),
                open_premium=round(open_premium, 2),
                carried_at_cost=carried,
            )

    def get_positions(self) -> list[Position]:
        with self._lock:
            return [
                Position(contract=c, quantity=int(q), avg_cost=round(cost, 4))
                for c, (q, cost) in self._positions.items()
                if q > 0
            ]

    def submit_limit_order(self, intent: OrderIntent) -> BrokerOrderStatus:
        with self._lock:
            existing = self._by_client.get(intent.idempotency_key)
            if existing:
                return self._status(self._orders[existing])
            quote = self._quotes.get(intent.contract)
            if quote is None:
                raise BrokerRejected(f"No quote for {intent.contract.occ_symbol}")
            if intent.side is Side.SELL_TO_CLOSE:
                held = self._positions.get(intent.contract, [0, 0.0])[0]
                reserved = sum(
                    r["intent"].quantity - r["filled_qty"]
                    for r in self._orders.values()
                    if r["status"] == STATUS_SUBMITTED
                    and r["intent"].side is Side.SELL_TO_CLOSE
                    and r["intent"].contract == intent.contract
                )
                if held - reserved < intent.quantity:
                    raise BrokerRejected("Not enough open position to sell")
            self._seq += 1
            broker_id = f"SIM-{self._seq:06d}"
            rec = {
                "id": broker_id,
                "client_id": intent.idempotency_key,
                "intent": intent,
                "status": STATUS_SUBMITTED,
                "filled_qty": 0,
                "avg_fill_price": None,
            }
            self._orders[broker_id] = rec
            self._by_client[intent.idempotency_key] = broker_id
            self._try_fill(rec, quote)
            return self._status(rec)

    def cancel_order(self, broker_order_id: str) -> BrokerOrderStatus:
        with self._lock:
            rec = self._orders.get(broker_order_id)
            if rec is None:
                raise BrokerRejected(f"Unknown order {broker_order_id}")
            if rec["status"] == STATUS_SUBMITTED:
                rec["status"] = STATUS_CANCELLED
            return self._status(rec)

    def get_order_status(self, broker_order_id: str) -> BrokerOrderStatus:
        with self._lock:
            rec = self._orders.get(broker_order_id)
            if rec is None:
                raise BrokerRejected(f"Unknown order {broker_order_id}")
            return self._status(rec)

    def find_order_by_client_id(self, client_id: str) -> Optional[BrokerOrderStatus]:
        with self._lock:
            broker_id = self._by_client.get(client_id)
            return self._status(self._orders[broker_id]) if broker_id else None

    def get_open_orders(self) -> list[BrokerOrderStatus]:
        with self._lock:
            return [self._status(r) for r in self._orders.values() if r["status"] == STATUS_SUBMITTED]

    # ---- internals ----------------------------------------------------
    def _try_fill(self, rec: dict[str, Any], quote: Quote) -> None:
        intent: OrderIntent = rec["intent"]
        if not quote.is_valid():
            return
        mult = intent.contract.multiplier
        qty, avg = self._positions.get(intent.contract, [0, 0.0])
        if intent.side is Side.SELL_TO_CLOSE:
            # Conservative: sells fill at bid minus slippage, and only if the limit allows that price.
            fill_price = round(quote.bid * (1 - self.slippage_pct / 100), 2)
            if fill_price <= 0 or intent.limit_price - 1e-9 > fill_price or qty < intent.quantity:
                return
            fees = fee_mod.option_fees(intent.quantity, fill_price, fee_mod.SELL, mult)
            self.cash += fill_price * mult * intent.quantity - fees
            remaining = qty - intent.quantity
            if remaining > 0:
                self._positions[intent.contract] = [remaining, avg]
            else:
                self._positions.pop(intent.contract, None)
        else:
            fill_price = round(quote.ask * (1 + self.slippage_pct / 100), 2)
            fees = fee_mod.option_fees(intent.quantity, fill_price, fee_mod.BUY, mult)
            cost = fill_price * mult * intent.quantity + fees
            if intent.limit_price + 1e-9 < fill_price or cost > self.cash:
                return
            self.cash -= cost
            new_qty = qty + intent.quantity
            self._positions[intent.contract] = [new_qty, (avg * qty + fill_price * intent.quantity) / new_qty]
        rec["status"] = STATUS_FILLED
        rec["filled_qty"] = intent.quantity
        rec["avg_fill_price"] = fill_price
        rec["fees"] = fees

    @staticmethod
    def _status(rec: dict[str, Any]) -> BrokerOrderStatus:
        return BrokerOrderStatus(
            broker_order_id=rec["id"],
            client_id=rec["client_id"],
            status=rec["status"],
            filled_qty=rec["filled_qty"],
            avg_fill_price=rec["avg_fill_price"],
        )
