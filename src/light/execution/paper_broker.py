"""Paper broker — simulated broker for testing and paper trading."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from light.core.errors import BrokerConnectionError
from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    OrderStatus,
    Side,
)


class PaperBroker:
    """Simulated broker implementing BrokerInterfaceProtocol.

    All orders fill immediately at the specified price.
    Used for unit tests and paper trading.
    """

    def __init__(self) -> None:
        self._connected = False
        self._orders: dict[str, BrokerOrder] = {}
        self._positions: dict[str, BrokerPosition] = {}
        self.logger = logging.getLogger("light.paper_broker")

    def connect(self, credentials: dict[str, str]) -> bool:
        self._connected = True
        return True

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)

        order.broker_order_id = str(uuid.uuid4())
        order.status = OrderStatus.FILLED
        order.filled_quantity = order.quantity
        order.avg_fill_price = order.limit_price or 100.0
        self._orders[order.broker_order_id] = order

        self._update_position(order)
        return order

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        if broker_order_id in self._orders:
            order = self._orders[broker_order_id]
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
        return list(self._positions.values())

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        if broker_order_id in self._orders:
            return self._orders[broker_order_id]
        result = BrokerOrder()
        result.broker_order_id = broker_order_id
        return result

    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)
        return {"symbol": symbol, "exchange": exchange, "last": 100.0, "bid": 99.9, "ask": 100.1}

    def subscribe_quotes(self, symbols: list[str], callback: Any) -> None:
        if not self._connected:
            msg = "Not connected"
            raise BrokerConnectionError(msg)

    def disconnect(self) -> None:
        self._connected = False
        self._orders.clear()

    def _update_position(self, order: BrokerOrder) -> None:
        """Update paper positions based on filled order."""
        key = f"{order.symbol}:{order.exchange.value}"
        current = self._positions.get(key)
        price = order.avg_fill_price or order.limit_price or 100.0

        if order.side == Side.BUY:
            new_qty = (current.quantity if current else 0) + order.filled_quantity
        else:
            new_qty = (current.quantity if current else 0) - order.filled_quantity

        if new_qty == 0 and key in self._positions:
            del self._positions[key]
        elif new_qty != 0:
            self._positions[key] = BrokerPosition(
                symbol=order.symbol,
                exchange=order.exchange,
                product_type=order.product_type,
                quantity=new_qty,
                avg_price=price,
                last_price=price,
                pnl=0.0,
            )
