# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Execution Engine — orchestrates the live/paper trading pipeline (M-15).

Signal → risk check → order submission → fill → position update → alerts.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any

from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    CostBreakdown,
    Exchange,
    InstrumentType,
    Order,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
    Trade,
)
from light.observability.audit import (
    AuditDomain,
    AuditEventType,
    DurableAuditLog,
    deserialize_broker_order,
    deserialize_option_contract,
    serialize_option_contract,
    serialize_order,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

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
    broker_order: BrokerOrder | None = None


@dataclass(frozen=True)
class ExecutionRecoveryReport:
    """Summary of restoring execution state from the durable audit stream."""

    recovered_orders: int
    recovered_fills: int
    recovered_risk_checks: int
    discrepancies: tuple[str, ...]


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
        audit_log: DurableAuditLog | None = None,
    ) -> None:
        self._broker = broker
        self._risk_gateway = risk_gateway
        self._position_tracker = position_tracker
        self._order_manager = order_manager
        self._cost_engine = cost_engine
        self._alert_dispatcher = alert_dispatcher
        self._circuit_breaker = circuit_breaker
        self._audit_log = audit_log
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
        started = time.monotonic()
        try:
            broker_positions = self._broker.get_positions()
        except Exception as exc:
            msg = f"Broker reconciliation failed: {exc}"
            logger.error(msg)
            if self._alert_dispatcher is not None:
                self._alert_dispatcher.on_broker_outage(str(exc))
            discrepancies = [msg]
            self._record_audit_event(
                AuditDomain.RECONCILIATION,
                AuditEventType.RECONCILIATION_COMPLETED,
                {
                    "clean": False,
                    "discrepancies": discrepancies,
                    "duration_ms": (time.monotonic() - started) * 1000,
                },
            )
            return discrepancies

        discrepancies = self._reconcile_broker_positions(broker_positions)
        self._record_audit_event(
            AuditDomain.RECONCILIATION,
            AuditEventType.RECONCILIATION_COMPLETED,
            {
                "clean": len(discrepancies) == 0,
                "discrepancies": discrepancies,
                "duration_ms": (time.monotonic() - started) * 1000,
            },
        )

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

    def recover_from_audit(
        self,
        audit_log: DurableAuditLog | None = None,
        *,
        trading_dates: Iterable[date] | None = None,
        reconcile_with_broker: bool = True,
    ) -> ExecutionRecoveryReport:
        """Rebuild in-memory state from the durable audit stream."""
        source = audit_log or self._audit_log
        if source is None:
            raise RuntimeError("Execution recovery requires a durable audit log")

        events = source.read_events(trading_dates=trading_dates)
        self._order_manager.reset()
        self._position_tracker.reset()
        self._signals_processed = 0
        self._orders_filled = 0
        self._orders_rejected = 0

        recovered_order_snapshots: dict[str, BrokerOrder] = {}
        last_risk_report: dict[str, Any] | None = None
        recovered_fills = 0
        recovered_risk_checks = 0

        for event in events:
            if event.event_type is AuditEventType.SIGNAL_RECEIVED:
                self._signals_processed += 1
                continue
            if event.event_type is AuditEventType.RISK_CHECK_COMPLETED:
                if bool(event.payload.get("passed")):
                    report = event.payload.get("risk_report")
                    if isinstance(report, dict):
                        last_risk_report = report
                    recovered_risk_checks += 1
                continue
            if event.event_type is AuditEventType.ORDER_STATE_RECORDED:
                order_payload = event.payload.get("order")
                if isinstance(order_payload, dict):
                    order = deserialize_broker_order(order_payload)
                    recovered_order_snapshots[order.order_id] = order
                continue
            if event.event_type is AuditEventType.FILL_APPLIED:
                option_contract = deserialize_option_contract(
                    event.payload.get("option_contract")
                )
                symbol = str(event.payload["symbol"])
                side = Side[str(event.payload["side"])]
                quantity = int(event.payload["quantity"])
                price = float(event.payload["price"])
                strategy_id = str(event.payload.get("strategy_id", ""))
                fill_cost = float(event.payload.get("cost", 0.0))
                position_group_id = str(event.payload.get("position_group_id", ""))
                if option_contract is not None:
                    self._position_tracker.apply_fill(
                        symbol=symbol,
                        side=side,
                        quantity=quantity,
                        price=price,
                        strategy_id=strategy_id,
                        cost=fill_cost,
                        option_contract=option_contract,
                        position_group_id=position_group_id,
                    )
                else:
                    self._position_tracker.apply_fill(
                        symbol=symbol,
                        side=side,
                        quantity=quantity,
                        price=price,
                        strategy_id=strategy_id,
                        cost=fill_cost,
                        position_group_id=position_group_id,
                    )
                recovered_fills += 1

        self._order_manager.load_orders(list(recovered_order_snapshots.values()))
        self._orders_filled = sum(
            order.status is OrderStatus.FILLED
            for order in recovered_order_snapshots.values()
        )
        self._orders_rejected = sum(
            order.status is OrderStatus.REJECTED
            for order in recovered_order_snapshots.values()
        )

        if last_risk_report is not None:
            self._restore_risk_state(last_risk_report)

        discrepancies: tuple[str, ...] = ()
        if reconcile_with_broker:
            try:
                broker_positions = self._broker.get_positions()
            except Exception as exc:
                discrepancies = (f"Broker reconciliation failed during recovery: {exc}",)
            else:
                discrepancies = tuple(self._reconcile_broker_positions(broker_positions))

        return ExecutionRecoveryReport(
            recovered_orders=len(recovered_order_snapshots),
            recovered_fills=recovered_fills,
            recovered_risk_checks=recovered_risk_checks,
            discrepancies=discrepancies,
        )

    def _reconcile_broker_positions(
        self,
        broker_positions: list[BrokerPosition],
    ) -> list[str]:
        if self._broker.supports_position_groups():
            return self._position_tracker.reconcile(broker_positions)
        return self._position_tracker.reconcile_aggregated_by_instrument(
            broker_positions,
        )

    # ── Private Helpers ────────────────────────────────────────────────

    def _process_single(
        self,
        signal: Order,
        portfolio: PortfolioState,
    ) -> ExecutionReport:
        """Process one signal end-to-end."""
        self._record_audit_event(
            AuditDomain.EXECUTION,
            AuditEventType.SIGNAL_RECEIVED,
            {"order": serialize_order(signal)},
        )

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
        risk_result = self._risk_gateway.check_order(
            risk_order,
            portfolio,
            current_date=portfolio.date,
        )
        self._record_audit_event(
            AuditDomain.RISK,
            AuditEventType.RISK_CHECK_COMPLETED,
            {
                "order": serialize_order(risk_result.order),
                "passed": risk_result.passed,
                "reasons": list(risk_result.reasons),
                "risk_report": self._risk_gateway.get_risk_report(),
            },
        )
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
            exchange=(
                signal.option_contract.exchange
                if signal.option_contract is not None
                else Exchange.NSE
            ),
            side=signal.side,
            order_type=signal.order_type,
            product_type=(
                ProductType.NRML
                if signal.option_contract is not None
                else ProductType.CNC
            ),
            quantity=signal.quantity,
            limit_price=signal.limit_price,
            strategy_id=signal.strategy_id,
            position_group_id=signal.position_group_id,
            expiry=(
                signal.option_contract.expiry
                if signal.option_contract is not None
                else None
            ),
            strike=(
                signal.option_contract.strike
                if signal.option_contract is not None
                else None
            ),
            option_type=(
                signal.option_contract.option_type
                if signal.option_contract is not None
                else None
            ),
            lot_size=(
                signal.option_contract.lot_size
                if signal.option_contract is not None
                else 1
            ),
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
                broker_order=self._tracked_order_snapshot(broker_order.order_id),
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
                    broker_order=self._tracked_order_snapshot(broker_order.order_id),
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
                broker_order=self._tracked_order_snapshot(broker_order.order_id),
            )

        # 6. Handle fill (full or partial)
        if (
            filled_order.status in {OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED}
            and filled_order.filled_quantity > 0
        ):
            if filled_order.status == OrderStatus.FILLED:
                self._orders_filled += 1
            option_contract = filled_order.option_contract or signal.option_contract
            symbol = filled_order.symbol
            side = filled_order.side
            quantity = filled_order.filled_quantity
            price = filled_order.avg_fill_price
            strategy_id = signal.strategy_id
            fill_cost = 0.0 if cost is None else cost.total
            if option_contract is not None:
                self._position_tracker.apply_fill(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    price=price,
                    strategy_id=strategy_id,
                    cost=fill_cost,
                    option_contract=option_contract,
                    position_group_id=signal.position_group_id,
                )
            else:
                self._position_tracker.apply_fill(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    price=price,
                    strategy_id=strategy_id,
                    cost=fill_cost,
                    position_group_id=signal.position_group_id,
                )
            self._record_audit_event(
                AuditDomain.EXECUTION,
                AuditEventType.FILL_APPLIED,
                {
                    "order_id": filled_order.order_id,
                    "symbol": filled_order.symbol,
                    "side": filled_order.side.name,
                    "quantity": filled_order.filled_quantity,
                    "price": filled_order.avg_fill_price,
                    "strategy_id": signal.strategy_id,
                    "cost": 0.0 if cost is None else cost.total,
                    "position_group_id": signal.position_group_id,
                    "option_contract": serialize_option_contract(option_contract),
                },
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
            broker_order=self._tracked_order_snapshot(broker_order.order_id),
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
            option_contract=filled_order.option_contract,
        )
        return self._cost_engine.compute_costs(trade)

    def _prepare_risk_order(self, signal: Order) -> Order:
        """Augment unpriced market orders with a broker quote for risk checks."""
        if signal.limit_price is not None:
            return signal
        if signal.order_type not in {OrderType.MARKET, OrderType.SL_M}:
            return signal

        try:
            if signal.option_contract is not None:
                quote = self._broker.get_quote(
                    signal.symbol,
                    signal.option_contract.exchange.value,
                    signal.option_contract,
                )
            else:
                quote = self._broker.get_quote(signal.symbol, Exchange.NSE.value)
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

    def _record_audit_event(
        self,
        domain: AuditDomain,
        event_type: AuditEventType,
        payload: dict[str, Any],
    ) -> None:
        if self._audit_log is None:
            return
        self._audit_log.record(domain, event_type, payload)

    def _tracked_order_snapshot(self, order_id: str) -> BrokerOrder:
        return self._order_manager.get_order(order_id)

    def _restore_risk_state(self, risk_report: dict[str, Any]) -> None:
        last_reset_date = risk_report.get("last_reset_date")
        self._risk_gateway.restore_state(
            daily_order_count=int(risk_report.get("daily_order_count", 0)),
            daily_turnover=float(risk_report.get("daily_turnover", 0.0)),
            last_reset_date=(
                date.fromisoformat(str(last_reset_date))
                if last_reset_date
                else None
            ),
        )
