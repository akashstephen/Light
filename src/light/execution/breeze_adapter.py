"""Breeze adapter — ICICI Direct broker integration.

Wraps breeze-connect behind BrokerInterfaceProtocol so no broker-specific
code leaks into strategy or backtest layers.
"""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from light.core.errors import BrokerConnectionError, BrokerError, OrderRejectedError
from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    Exchange,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
)
from light.observability.audit import AuditDomain, AuditEventType, DurableAuditLog


class RateLimiter:
    """Simple sliding-window rate limiter."""

    def __init__(self, max_per_second: int = 5) -> None:
        self.max_per_second = max_per_second
        self._timestamps: deque[float] = deque()

    def acquire(self) -> None:
        """Block until a request slot is available."""
        now = time.monotonic()
        while self._timestamps and now - self._timestamps[0] > 1.0:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_per_second:
            sleep_time = 1.0 - (now - self._timestamps[0])
            if sleep_time > 0:
                time.sleep(sleep_time)
        self._timestamps.append(time.monotonic())

    @property
    def current_count(self) -> int:
        """Requests in current 1-second window."""
        now = time.monotonic()
        while self._timestamps and now - self._timestamps[0] > 1.0:
            self._timestamps.popleft()
        return len(self._timestamps)


class AuditLogger:
    """Logs every broker API interaction for compliance."""

    def __init__(
        self,
        log_dir: Path | str = "logs/audit",
        durable_audit_log: DurableAuditLog | None = None,
        broker_name: str = "breeze",
    ) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.logger = logging.getLogger("light.audit")
        self._entries: list[dict[str, Any]] = []
        self._durable_audit_log = durable_audit_log
        self._broker_name = broker_name

    def log_request(self, endpoint: str, method: str, payload: dict[str, Any]) -> None:
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "type": "REQUEST",
            "endpoint": endpoint,
            "method": method,
            "payload": payload,
        }
        self._entries.append(entry)
        self.logger.info("API Request: %s %s", method, endpoint)
        if self._durable_audit_log is not None:
            self._durable_audit_log.record(
                AuditDomain.BROKER,
                AuditEventType.BROKER_REQUEST_RECORDED,
                {
                    "broker": self._broker_name,
                    "endpoint": endpoint,
                    "method": method,
                    "payload": payload,
                },
            )

    def log_response(
        self, endpoint: str, status_code: int, payload: dict[str, Any], latency_ms: float
    ) -> None:
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "type": "RESPONSE",
            "endpoint": endpoint,
            "status_code": status_code,
            "latency_ms": latency_ms,
            "payload": payload,
        }
        self._entries.append(entry)
        self.logger.info("API Response: %s %d (%.0fms)", endpoint, status_code, latency_ms)
        if self._durable_audit_log is not None:
            self._durable_audit_log.record(
                AuditDomain.BROKER,
                AuditEventType.BROKER_RESPONSE_RECORDED,
                {
                    "broker": self._broker_name,
                    "endpoint": endpoint,
                    "status_code": status_code,
                    "latency_ms": latency_ms,
                    "payload": payload,
                },
            )

    @property
    def entries(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def flush_to_file(self) -> Path:
        """Write entries to daily log file."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        path = self.log_dir / f"breeze-{today}.jsonl"
        with path.open("a") as f:
            for entry in self._entries:
                f.write(json.dumps(entry) + "\n")
        self._entries.clear()
        return path


class BreezeAdapter:
    """Concrete BrokerInterfaceProtocol using breeze-connect.

    All broker-specific logic is contained here. No breeze imports
    leak beyond this module.
    """

    def __init__(
        self,
        rate_limiter: RateLimiter | None = None,
        audit_logger: AuditLogger | None = None,
        breeze_client: Any = None,
        durable_audit_log: DurableAuditLog | None = None,
    ) -> None:
        self.rate_limiter = rate_limiter or RateLimiter()
        self.audit = audit_logger or AuditLogger(durable_audit_log=durable_audit_log)
        self._client = breeze_client
        self._connected = False
        self._subscriptions: dict[str, Any] = {}
        self.logger = logging.getLogger("light.breeze")

    def connect(self, credentials: dict[str, str]) -> bool:
        """Authenticate with ICICI Breeze.

        credentials must contain: api_key, session_token
        Raises BrokerConnectionError on failure.
        """
        self.audit.log_request("connect", "POST", {"api_key": "***"})
        start = time.monotonic()

        try:
            if self._client is None:
                try:
                    from breeze_connect import BreezeConnect  # type: ignore[import-not-found]
                    self._client = BreezeConnect(api_key=credentials["api_key"])
                except ImportError as e:
                    msg = "breeze-connect not installed"
                    raise BrokerConnectionError(msg) from e

            self._client.generate_session(
                api_secret=credentials.get("api_secret", ""),
                session_token=credentials["session_token"],
            )
            self._connected = True
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("connect", 200, {"status": "connected"}, latency)
            return True
        except BrokerConnectionError:
            raise
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("connect", 500, {"error": str(e)}, latency)
            msg = f"Connection failed: {e}"
            raise BrokerConnectionError(msg) from e

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        """Submit order to Breeze. Returns updated BrokerOrder."""
        self._ensure_connected()
        self.rate_limiter.acquire()

        payload = self._order_to_breeze_params(order)
        self.audit.log_request("place_order", "POST", payload)
        start = time.monotonic()

        try:
            response = self._client.place_order(**payload)
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("place_order", 200, response or {}, latency)

            if response and response.get("Success"):
                order.broker_order_id = str(response["Success"].get("order_id", ""))
                order.status = OrderStatus.PLACED
            else:
                error_msg = str(response.get("Error", "Unknown error"))
                order.status = OrderStatus.REJECTED
                raise OrderRejectedError(reason=error_msg, order_id=order.order_id)

            return order
        except (BrokerError, OrderRejectedError):
            raise
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("place_order", 500, {"error": str(e)}, latency)
            msg = f"Order placement failed: {e}"
            raise BrokerError(msg) from e

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        """Cancel an open order."""
        self._ensure_connected()
        self.rate_limiter.acquire()

        self.audit.log_request("cancel_order", "DELETE", {"order_id": broker_order_id})
        start = time.monotonic()

        try:
            response = self._client.cancel_order(order_id=broker_order_id)
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("cancel_order", 200, response or {}, latency)

            result = BrokerOrder()
            result.broker_order_id = broker_order_id
            result.status = OrderStatus.CANCELLED
            return result
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("cancel_order", 500, {"error": str(e)}, latency)
            msg = f"Cancel failed: {e}"
            raise BrokerError(msg) from e

    def get_positions(self) -> list[BrokerPosition]:
        """Query all open positions."""
        self._ensure_connected()
        self.rate_limiter.acquire()

        self.audit.log_request("get_positions", "GET", {})
        start = time.monotonic()

        try:
            response = self._client.get_portfolio_positions()
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response(
                "get_positions", 200, {"count": len(response or [])}, latency
            )

            positions: list[BrokerPosition] = []
            for pos in response or []:
                positions.append(
                    BrokerPosition(
                        symbol=pos.get("stock_code", ""),
                        exchange=Exchange(pos.get("exchange_code", "NSE")),
                        product_type=ProductType(pos.get("product_type", "CNC")),
                        quantity=int(pos.get("quantity", 0)),
                        avg_price=float(pos.get("average_price", 0)),
                        last_price=float(pos.get("ltp", 0)),
                        pnl=float(pos.get("unrealised_profit", 0)),
                    )
                )
            return positions
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("get_positions", 500, {"error": str(e)}, latency)
            msg = f"Position query failed: {e}"
            raise BrokerError(msg) from e

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        """Get status of a specific order."""
        self._ensure_connected()
        self.rate_limiter.acquire()

        self.audit.log_request("get_order_status", "GET", {"order_id": broker_order_id})
        start = time.monotonic()

        try:
            response = self._client.get_order_detail(order_id=broker_order_id)
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("get_order_status", 200, response or {}, latency)

            result = BrokerOrder()
            result.broker_order_id = broker_order_id
            if response and response.get("Success"):
                detail = response["Success"]
                status_map = {
                    "Ordered": OrderStatus.PLACED,
                    "Executed": OrderStatus.FILLED,
                    "Cancelled": OrderStatus.CANCELLED,
                    "Rejected": OrderStatus.REJECTED,
                }
                result.status = status_map.get(
                    detail.get("order_status", ""), OrderStatus.PLACED
                )
                result.filled_quantity = int(detail.get("filled_quantity", 0))
                result.avg_fill_price = float(detail.get("average_price", 0))
            return result
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("get_order_status", 500, {"error": str(e)}, latency)
            msg = f"Status query failed: {e}"
            raise BrokerError(msg) from e

    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]:
        """Get latest quote."""
        self._ensure_connected()
        self.rate_limiter.acquire()

        self.audit.log_request("get_quote", "GET", {"symbol": symbol, "exchange": exchange})
        start = time.monotonic()

        try:
            response = self._client.get_quotes(stock_code=symbol, exchange_code=exchange)
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("get_quote", 200, response or {}, latency)
            return response or {}
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            self.audit.log_response("get_quote", 500, {"error": str(e)}, latency)
            msg = f"Quote failed: {e}"
            raise BrokerError(msg) from e

    def subscribe_quotes(self, symbols: list[str], callback: Any) -> None:
        """Subscribe to live quotes via WebSocket."""
        self._ensure_connected()
        for symbol in symbols:
            self._subscriptions[symbol] = callback
            self.logger.info("Subscribed to quotes: %s", symbol)

    def disconnect(self) -> None:
        """Disconnect from broker."""
        self._subscriptions.clear()
        self._connected = False
        self.audit.flush_to_file()
        self.logger.info("Disconnected from Breeze")

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _ensure_connected(self) -> None:
        if not self._connected:
            msg = "Not connected to broker"
            raise BrokerConnectionError(msg)

    @staticmethod
    def _order_to_breeze_params(order: BrokerOrder) -> dict[str, Any]:
        """Convert BrokerOrder to breeze-connect API params."""
        side_map = {Side.BUY: "buy", Side.SELL: "sell"}
        type_map = {
            OrderType.MARKET: "market",
            OrderType.LIMIT: "limit",
            OrderType.SL: "stoploss",
            OrderType.SL_M: "stoploss_market",
        }
        product_map = {
            ProductType.CNC: "cash",
            ProductType.MIS: "margin",
            ProductType.NRML: "futures",
        }

        params: dict[str, Any] = {
            "stock_code": order.symbol,
            "exchange_code": order.exchange.value,
            "action": side_map.get(order.side, "buy"),
            "order_type": type_map.get(order.order_type, "market"),
            "product": product_map.get(order.product_type, "cash"),
            "quantity": str(order.quantity),
        }
        if order.limit_price is not None:
            params["price"] = str(order.limit_price)
        if order.trigger_price is not None:
            params["stoploss"] = str(order.trigger_price)
        return params
