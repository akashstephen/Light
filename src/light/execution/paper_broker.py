# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Paper broker — simulated broker for testing and paper trading."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError, BrokerConnectionError
from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    Exchange,
    OptionContract,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
    make_instrument_key,
)


@dataclass(frozen=True)
class _PaperQuote:
    """Last known paper quote snapshot."""

    symbol: str
    exchange: Exchange
    option_contract: OptionContract | None
    last: float
    bid: float
    ask: float
    timestamp: datetime


class PaperBroker:
    """Simulated broker implementing BrokerInterfaceProtocol.

    Uses quote-aware fills, supports configurable partial fills, and tracks
    broker-side inventory through the shared portfolio ledger.
    """

    def __init__(self, latency_ms: int = 0) -> None:
        if latency_ms < 0:
            msg = f"latency_ms must be non-negative, got {latency_ms}"
            raise ValueError(msg)
        self._connected = False
        self._latency_ms = latency_ms
        self._orders: dict[str, BrokerOrder] = {}
        self._ledger = PortfolioLedger(allow_short_positions=True)
        self._quotes: dict[str, _PaperQuote] = {}
        self._available_quantities: dict[str, int] = {}
        self._position_meta: dict[str, tuple[Exchange, ProductType]] = {}
        self.logger = logging.getLogger("light.paper_broker")

    def connect(self, credentials: dict[str, str]) -> bool:
        self._connected = True
        return True

    def supports_position_groups(self) -> bool:
        return True

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)

        now = datetime.now(UTC)
        if order.created_at is None:
            order.created_at = now
        order.submitted_at = now
        order.broker_order_id = str(uuid.uuid4())
        decision = self._decide_fill(order)
        order.status = decision["status"]
        order.filled_quantity = decision["filled_quantity"]
        order.avg_fill_price = decision["avg_fill_price"]
        order.filled_at = (
            now + timedelta(milliseconds=self._latency_ms)
            if order.status in {OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED}
            else None
        )
        rejection_reason = decision["rejection_reason"]
        if rejection_reason:
            order.metadata = {
                **order.metadata,
                "rejection_reason": rejection_reason,
            }
        self._orders[order.broker_order_id] = order

        if order.filled_quantity > 0:
            self._apply_fill(order)
        return order

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        if broker_order_id in self._orders:
            order = self._orders[broker_order_id]
            if order.status not in {
                OrderStatus.FILLED,
                OrderStatus.PARTIALLY_FILLED,
                OrderStatus.REJECTED,
                OrderStatus.CANCELLED,
            }:
                order.status = OrderStatus.CANCELLED
            return order
        result = BrokerOrder()
        result.broker_order_id = broker_order_id
        result.status = OrderStatus.CANCELLED
        return result

    def get_positions(self) -> list[BrokerPosition]:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        positions: list[BrokerPosition] = []
        for position in self._ledger.get_all_positions():
            exchange, product_type = self._position_meta.get(
                position.position_key,
                (Exchange.NSE, ProductType.CNC),
            )
            positions.append(
                BrokerPosition(
                    symbol=position.symbol,
                    exchange=exchange,
                    product_type=product_type,
                    quantity=position.quantity,
                    avg_price=position.avg_price,
                    last_price=position.current_price,
                    pnl=position.unrealized_pnl,
                    expiry=(
                        position.option_contract.expiry
                        if position.option_contract is not None
                        else None
                    ),
                    strike=(
                        position.option_contract.strike
                        if position.option_contract is not None
                        else None
                    ),
                    option_type=(
                        position.option_contract.option_type
                        if position.option_contract is not None
                        else None
                    ),
                    lot_size=(
                        position.option_contract.lot_size
                        if position.option_contract is not None
                        else 1
                    ),
                    position_group_id=position.position_group_id,
                )
            )
        return positions

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        if broker_order_id in self._orders:
            return self._orders[broker_order_id]
        result = BrokerOrder()
        result.broker_order_id = broker_order_id
        return result

    def get_quote(
        self,
        symbol: str,
        exchange: str,
        option_contract: OptionContract | None = None,
    ) -> dict[str, Any]:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        quote = self._lookup_quote(
            symbol,
            self._coerce_exchange(exchange),
            option_contract,
        )
        if quote is None:
            msg = f"No quote available for {symbol} on {exchange}"
            raise LookupError(msg)
        payload = {
            "symbol": quote.symbol,
            "exchange": quote.exchange.value,
            "last": quote.last,
            "bid": quote.bid,
            "ask": quote.ask,
            "timestamp": quote.timestamp,
        }
        if quote.option_contract is not None:
            payload.update(
                {
                    "expiry_date": quote.option_contract.expiry.isoformat(),
                    "strike_price": quote.option_contract.strike,
                    "right": quote.option_contract.option_type.value,
                }
            )
        return payload

    def subscribe_quotes(self, symbols: list[str], callback: Any) -> None:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)

    def disconnect(self) -> None:
        self._connected = False
        self._orders.clear()
        self._ledger = PortfolioLedger(allow_short_positions=True)
        self._quotes.clear()
        self._available_quantities.clear()
        self._position_meta.clear()

    def set_quote(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        option_contract: OptionContract | None = None,
        last: float,
        bid: float | None = None,
        ask: float | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        """Seed a paper quote used for market and marketable limit fills."""
        if last < 0:
            msg = f"last must be non-negative, got {last}"
            raise ValueError(msg)
        if bid is not None and bid < 0:
            msg = f"bid must be non-negative, got {bid}"
            raise ValueError(msg)
        if ask is not None and ask < 0:
            msg = f"ask must be non-negative, got {ask}"
            raise ValueError(msg)

        quote = _PaperQuote(
            symbol=symbol,
            exchange=exchange,
            option_contract=option_contract,
            last=last,
            bid=last if bid is None else bid,
            ask=last if ask is None else ask,
            timestamp=timestamp or datetime.now(UTC),
        )
        self._quotes[self._key(symbol, exchange, option_contract)] = quote
        self._ledger.mark_prices(
            {make_instrument_key(symbol, option_contract): quote.last}
        )

    def set_available_quantity(
        self,
        symbol: str,
        exchange: Exchange,
        quantity: int,
        option_contract: OptionContract | None = None,
    ) -> None:
        """Cap immediately available liquidity for partial-fill simulations."""
        if quantity < 0:
            msg = f"quantity must be non-negative, got {quantity}"
            raise ValueError(msg)
        self._available_quantities[
            self._key(symbol, exchange, option_contract)
        ] = quantity

    def _apply_fill(self, order: BrokerOrder) -> None:
        try:
            self._validate_supported_short(order)
            self._ledger.apply_fill(
                order.symbol,
                order.side,
                order.filled_quantity,
                order.avg_fill_price,
                strategy_id=order.strategy_id,
                option_contract=order.option_contract,
                position_group_id=order.position_group_id,
            )
        except AccountingError as exc:
            order.status = OrderStatus.REJECTED
            order.filled_quantity = 0
            order.avg_fill_price = 0.0
            order.metadata = {
                **order.metadata,
                "rejection_reason": str(exc),
            }
            return

        self._consume_available_quantity(order)
        self._position_meta[order.position_key] = (order.exchange, order.product_type)
        self.set_quote(
            order.symbol,
            order.exchange,
            option_contract=order.option_contract,
            last=order.avg_fill_price,
            bid=order.avg_fill_price,
            ask=order.avg_fill_price,
        )

    def _decide_fill(self, order: BrokerOrder) -> dict[str, Any]:
        fill_price = self._resolve_fill_price(order)
        if fill_price is None:
            if order.order_type is OrderType.LIMIT and order.limit_price is not None:
                return {
                    "status": OrderStatus.PLACED,
                    "filled_quantity": 0,
                    "avg_fill_price": 0.0,
                    "rejection_reason": "",
                }
            return {
                "status": OrderStatus.REJECTED,
                "filled_quantity": 0,
                "avg_fill_price": 0.0,
                "rejection_reason": "No price reference available for paper execution",
            }

        fill_quantity = self._resolve_fill_quantity(order)
        if fill_quantity == 0:
            return {
                "status": OrderStatus.REJECTED,
                "filled_quantity": 0,
                "avg_fill_price": 0.0,
                "rejection_reason": "No paper liquidity available",
            }

        status = (
            OrderStatus.FILLED
            if fill_quantity == order.quantity
            else OrderStatus.PARTIALLY_FILLED
        )
        return {
            "status": status,
            "filled_quantity": fill_quantity,
            "avg_fill_price": fill_price,
            "rejection_reason": "",
        }

    def _resolve_fill_price(self, order: BrokerOrder) -> float | None:
        quote = self._lookup_quote(order.symbol, order.exchange, order.option_contract)
        if order.order_type in {OrderType.LIMIT, OrderType.SL}:
            if order.limit_price is None:
                return None
            if quote is None:
                return None
            if order.side is Side.BUY and quote.ask <= order.limit_price:
                return quote.ask
            if order.side is Side.SELL and quote.bid >= order.limit_price:
                return quote.bid
            return None

        if quote is not None:
            return quote.ask if order.side is Side.BUY else quote.bid
        if order.limit_price is not None:
            return order.limit_price

        current_position = self._ledger.get_position(order.symbol, order.option_contract)
        if current_position is not None:
            return current_position.current_price
        return None

    def _resolve_fill_quantity(self, order: BrokerOrder) -> int:
        key = self._key(order.symbol, order.exchange, order.option_contract)
        available = self._available_quantities.get(key)
        if available is None:
            return order.quantity

        return min(order.quantity, available)

    def _consume_available_quantity(self, order: BrokerOrder) -> None:
        key = self._key(order.symbol, order.exchange, order.option_contract)
        available = self._available_quantities.get(key)
        if available is None:
            return
        self._available_quantities[key] = max(available - order.filled_quantity, 0)

    def _lookup_quote(
        self,
        symbol: str,
        exchange: Exchange,
        option_contract: OptionContract | None = None,
    ) -> _PaperQuote | None:
        quote = self._quotes.get(self._key(symbol, exchange, option_contract))
        if quote is not None:
            return quote

        current_position = self._ledger.get_position(symbol, option_contract)
        if current_position is None:
            current_position = next(
                (
                    position
                    for position in self._ledger.get_all_positions()
                    if position.instrument_key == make_instrument_key(symbol, option_contract)
                ),
                None,
            )
        if current_position is None:
            return None

        return _PaperQuote(
            symbol=symbol,
            exchange=exchange,
            option_contract=option_contract or current_position.option_contract,
            last=current_position.current_price,
            bid=current_position.current_price,
            ask=current_position.current_price,
            timestamp=datetime.now(UTC),
        )

    @staticmethod
    def _coerce_exchange(exchange: Exchange | str) -> Exchange:
        if isinstance(exchange, Exchange):
            return exchange
        return Exchange(exchange)

    @classmethod
    def _key(
        cls,
        symbol: str,
        exchange: Exchange | str,
        option_contract: OptionContract | None = None,
    ) -> str:
        exchange_value = cls._coerce_exchange(exchange).value
        return f"{make_instrument_key(symbol, option_contract)}:{exchange_value}"

    def _validate_supported_short(self, order: BrokerOrder) -> None:
        if order.side is not Side.SELL:
            return

        current = self._ledger.get_position(
            order.symbol,
            order.option_contract,
            order.position_group_id,
        )
        held_quantity = 0 if current is None else max(current.quantity, 0)
        if order.filled_quantity <= held_quantity:
            return

        if order.option_contract is None:
            msg = (
                f"Cannot sell {order.filled_quantity} of {order.symbol}: "
                f"only {held_quantity} held"
            )
            raise AccountingError(msg)
        if not order.position_group_id:
            msg = "Opening short option positions requires position_group_id"
            raise AccountingError(msg)
