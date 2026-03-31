"""Execution Engine — orchestrates the live/paper trading pipeline (M-15).

Signal → risk check → order submission → fill → position update → alerts.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from light.core.types import (
    BrokerOrder,
    CostBreakdown,
    InstrumentType,
    Order,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
    Trade,
)

if TYPE_CHECKING:
    from light.alerts.telegram import AlertDispatcher
    from light.core.protocols import BrokerInterfaceProtocol, CostEngineProtocol
    from light.core.types import PortfolioState
    from light.execution.order_manager import OrderManager
    from light.execution.position_tracker import PositionTracker
    from light.execution.risk_gateway import RiskGateway
    from light.safety.circuit_breaker import CircuitBreaker

logger = logging.getLogger("light.execution.engine")


# ── Execution Report ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ExecutionReport:
    """Immutable result of processing a single signal through the pipeline."""

    order: Order
    accepted: bool
    rejection_reason: str = ""
    fill_price: float | None = None
    fill_quantity: int | None = None
    cost: CostBreakdown | None = None


# ── Execution Engine ────────────────────────────────────────────────────────


class ExecutionEngine:
    """Orchestrates the full trading pipeline.

    Dependencies are injected to keep the engine broker- and mode-agnostic.
    The same engine runs against :class:`PaperBroker` or :class:`BreezeAdapter`.
    """

    def __init__(
        self,
        broker: BrokerInterfaceProtocol,
        risk_gateway: RiskGateway,
        position_tracker: PositionTracker,
        order_manager: OrderManager,
        cost_engine: CostEngineProtocol,
        alert_dispatcher: AlertDispatcher | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._broker = broker
        self._risk_gateway = risk_gateway
        self._position_tracker = position_tracker
        self._order_manager = order_manager
        self._cost_engine = cost_engine
        self._alert_dispatcher = alert_dispatcher
        self._circuit_breaker = circuit_breaker
        self._signals_processed: int = 0
        self._orders_filled: int = 0
        self._orders_rejected: int = 0

    # ── Main Pipeline ──────────────────────────────────────────────────

    def process_signals(
        self,
        signals: list[Order],
        portfolio: PortfolioState,
    ) -> list[ExecutionReport]:
        """Run every signal through risk → broker → fill → alert pipeline."""
        reports: list[ExecutionReport] = []
        for signal in signals:
            report = self._process_single(signal, portfolio)
            reports.append(report)
            self._signals_processed += 1
        return reports

    # ── Reconciliation ─────────────────────────────────────────────────

    def reconcile(self) -> list[str]:
        """Reconcile internal positions against the broker."""
        try:
            broker_positions = self._broker.get_positions()
        except Exception as exc:
            msg = f"Broker reconciliation failed: {exc}"
            logger.error(msg)
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_broker_outage(str(exc))
            return [msg]

        discrepancies = self._position_tracker.reconcile(broker_positions)

        if discrepancies and self._alert_dispatcher is not None:
            self._alert_dispatcher.on_reconciliation_mismatch(
                expected={"discrepancies": discrepancies},
                actual={"count": len(discrepancies)},
            )

        return discrepancies

    # ── Status ─────────────────────────────────────────────────────────

    def get_status(self) -> dict[str, Any]:
        """Return a snapshot of the engine's current state."""
        positions = self._position_tracker.get_all_positions()
        active_orders = self._order_manager.active_orders
        return {
            "signals_processed": self._signals_processed,
            "orders_filled": self._orders_filled,
            "orders_rejected": self._orders_rejected,
            "open_positions": len(positions),
            "active_orders": len(active_orders),
        }

    # ── Private Helpers ────────────────────────────────────────────────

    def _process_single(
        self,
        signal: Order,
        portfolio: PortfolioState,
    ) -> ExecutionReport:
        """Process one signal end-to-end."""
        # 1. Circuit breaker check
        if (
            self._circuit_breaker is not None
            and signal.side == Side.BUY
            and not self._circuit_breaker.can_open_new_position()
        ):
            self._orders_rejected += 1
            reason = f"Circuit breaker at level {self._circuit_breaker.current_level}"
            logger.warning("Order blocked by circuit breaker: %s", reason)
            return ExecutionReport(
                order=signal,
                accepted=False,
                rejection_reason=reason,
            )

        # 2. Risk check
        risk_order = self._prepare_risk_order(signal)
        risk_result = self._risk_gateway.check_order(risk_order, portfolio)
        if not risk_result.passed:
            self._orders_rejected += 1
            reason = "; ".join(risk_result.reasons)
            logger.info("Order rejected by risk gateway: %s", reason)
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_order_rejected(
                    order_id=signal.symbol, reason=reason,
                )
            return ExecutionReport(
                order=signal,
                accepted=False,
                rejection_reason=reason,
            )

        # 2. Build BrokerOrder and track in OrderManager
        broker_order = BrokerOrder(
            symbol=signal.symbol,
            side=signal.side,
            order_type=signal.order_type,
            quantity=signal.quantity,
            limit_price=signal.limit_price,
            strategy_id=signal.strategy_id,
        )
        broker_order = self._order_manager.submit_order(broker_order)

        # Advance state machine: CREATED → SUBMITTED
        if broker_order.status == OrderStatus.CREATED:
            self._order_manager.update_status(
                broker_order.order_id, OrderStatus.SUBMITTED,
            )

        # 3. Place order with broker (copy prevents broker from
        #    mutating the OrderManager's tracked reference)
        try:
            filled_order = self._broker.place_order(
                replace(broker_order, metadata=dict(broker_order.metadata)),
            )
        except Exception as exc:
            logger.error("Broker place_order failed: %s", exc)
            self._order_manager.update_status(
                broker_order.order_id, OrderStatus.REJECTED,
            )
            self._orders_rejected += 1
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_broker_outage(str(exc))
            return ExecutionReport(
                order=signal,
                accepted=False,
                rejection_reason=f"Broker error: {exc}",
            )

        cost: CostBreakdown | None = None
        if (
            filled_order.status in {OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED}
            and filled_order.filled_quantity > 0
        ):
            try:
                cost = self._compute_cost(filled_order)
            except Exception as exc:
                reason = f"Cost computation failed: {exc}"
                logger.error(reason)
                self._order_manager.update_status(
                    broker_order.order_id,
                    OrderStatus.REJECTED,
                    broker_order_id=filled_order.broker_order_id,
                )
                self._orders_rejected += 1
                if self._alert_dispatcher is not None:
                    self._alert_dispatcher.on_order_rejected(
                        order_id=signal.symbol,
                        reason=reason,
                    )
                return ExecutionReport(
                    order=signal,
                    accepted=False,
                    rejection_reason=reason,
                )

        # 4. Update OrderManager with broker response
        self._sync_order_status(broker_order.order_id, filled_order)

        # 5. Handle explicit broker rejection
        if filled_order.status == OrderStatus.REJECTED:
            self._orders_rejected += 1
            reason = filled_order.metadata.get(
                "rejection_reason",
                "Broker rejected order",
            )
            logger.info("Order rejected by broker: %s", reason)
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_order_rejected(
                    order_id=signal.symbol,
                    reason=reason,
                )
            return ExecutionReport(
                order=signal,
                accepted=False,
                rejection_reason=reason,
            )

        # 6. Handle fill (full or partial)
        if (
            filled_order.status in {OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED}
            and filled_order.filled_quantity > 0
        ):
            if filled_order.status == OrderStatus.FILLED:
                self._orders_filled += 1
            self._position_tracker.apply_fill(
                symbol=filled_order.symbol,
                side=filled_order.side,
                quantity=filled_order.filled_quantity,
                price=filled_order.avg_fill_price,
                strategy_id=signal.strategy_id,
                cost=0.0 if cost is None else cost.total,
            )
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_trade_executed(
                    symbol=filled_order.symbol,
                    side=filled_order.side.value,
                    qty=filled_order.filled_quantity,
                    price=filled_order.avg_fill_price,
                )

        return ExecutionReport(
            order=signal,
            accepted=True,
            fill_price=filled_order.avg_fill_price if filled_order.filled_quantity else None,
            fill_quantity=filled_order.filled_quantity or None,
            cost=cost,
        )

    def _sync_order_status(
        self,
        order_id: str,
        filled_order: BrokerOrder,
    ) -> None:
        """Advance the OrderManager state machine to match broker response."""
        current = self._order_manager.get_order(order_id)

        # SUBMITTED → PLACED
        if (
            current.status == OrderStatus.SUBMITTED
            and filled_order.status
            in {
                OrderStatus.PLACED,
                OrderStatus.FILLED,
                OrderStatus.PARTIALLY_FILLED,
            }
        ):
            self._order_manager.update_status(
                order_id,
                OrderStatus.PLACED,
                broker_order_id=filled_order.broker_order_id,
            )

        # PLACED → terminal
        if filled_order.status in {
            OrderStatus.FILLED,
            OrderStatus.PARTIALLY_FILLED,
        }:
            self._order_manager.update_status(
                order_id,
                filled_order.status,
                filled_quantity=filled_order.filled_quantity,
                avg_fill_price=filled_order.avg_fill_price,
            )
        elif filled_order.status == OrderStatus.REJECTED:
            self._order_manager.update_status(
                order_id, OrderStatus.REJECTED,
            )

    def _compute_cost(self, filled_order: BrokerOrder) -> CostBreakdown:
        """Compute transaction costs for a filled order."""
        trade = Trade(
            symbol=filled_order.symbol,
            side=filled_order.side,
            quantity=filled_order.filled_quantity,
            price=filled_order.avg_fill_price,
            instrument_type=self._infer_instrument_type(filled_order),
            exchange=filled_order.exchange,
        )
        return self._cost_engine.compute_costs(trade)

    def _prepare_risk_order(self, signal: Order) -> Order:
        """Augment unpriced market orders with a broker quote for risk checks."""
        if signal.limit_price is not None:
            return signal
        if signal.order_type not in {OrderType.MARKET, OrderType.SL_M}:
            return signal

        try:
            quote = self._broker.get_quote(signal.symbol, "NSE")
        except Exception:
            return signal

        price = self._extract_quote_reference(signal.side, quote)
        if price is None:
            return signal
        return replace(signal, limit_price=price)

    @staticmethod
    def _extract_quote_reference(
        side: Side,
        quote: dict[str, Any],
    ) -> float | None:
        fields = ("ask", "last", "ltp") if side is Side.BUY else ("bid", "last", "ltp")
        for field in fields:
            value = quote.get(field)
            if isinstance(value, int | float) and value > 0:
                return float(value)
        return None

    @staticmethod
    def _infer_instrument_type(order: BrokerOrder) -> InstrumentType:
        """Derive instrument type from order fields."""
        if order.option_type is not None:
            return InstrumentType.OPTIONS
        if order.expiry is not None:
            return InstrumentType.FUTURES
        if order.product_type == ProductType.MIS:
            return InstrumentType.EQUITY_INTRADAY
        return InstrumentType.EQUITY_DELIVERY
