# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Shadow execution tooling for broker onboarding and calibration."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from light.core.errors import ExecutionError
from light.core.types import (
    BrokerOrder,
    CostBreakdown,
    Exchange,
    Order,
    OrderStatus,
    PortfolioState,
)
from light.costs.calibrator import CostObservation, OnlineCostCalibrator, classify_time_bucket
from light.execution.live_ops import FillCalibrationEntry, FillCalibrator
from light.observability.audit import (
    AuditDomain,
    AuditEventType,
    DurableAuditLog,
    serialize_broker_order,
    serialize_order,
)

if TYPE_CHECKING:
    from light.execution.engine import ExecutionEngine
    from light.execution.paper_broker import PaperBroker


@dataclass(frozen=True)
class ShadowQuoteSnapshot:
    """Quote snapshot used to seed shadow execution."""

    symbol: str
    exchange: Exchange
    last: float
    bid: float
    ask: float
    timestamp: datetime


@dataclass(frozen=True)
class ShadowOrderRecord:
    """Predicted execution captured during shadow mode."""

    shadow_order_id: str
    order: Order
    broker_order: BrokerOrder
    expected_cost: CostBreakdown | None
    quote: ShadowQuoteSnapshot | None
    recorded_at: datetime


@dataclass(frozen=True)
class ShadowComparisonResult:
    """Observed-vs-predicted execution comparison."""

    shadow_order_id: str
    expected_status: OrderStatus
    actual_status: OrderStatus
    status_match: bool
    actual_broker_order: BrokerOrder
    actual_cost: float
    calibration: FillCalibrationEntry | None
    within_tolerance: bool
    recorded_at: datetime


class ShadowExecutor:
    """Runs the execution stack in shadow mode against live-seeded paper quotes."""

    def __init__(
        self,
        execution_engine: ExecutionEngine,
        paper_broker: PaperBroker,
        *,
        fill_calibrator: FillCalibrator | None = None,
        cost_calibrator: OnlineCostCalibrator | None = None,
        audit_log: DurableAuditLog | None = None,
    ) -> None:
        self._engine = execution_engine
        self._paper_broker = paper_broker
        self._fill_calibrator = fill_calibrator or FillCalibrator()
        self._cost_calibrator = cost_calibrator
        self._audit_log = audit_log
        self._quotes: dict[str, ShadowQuoteSnapshot] = {}
        self._records: dict[str, ShadowOrderRecord] = {}
        self._comparisons: list[ShadowComparisonResult] = []

    def seed_quote(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        last: float,
        bid: float | None = None,
        ask: float | None = None,
        timestamp: datetime | None = None,
        available_quantity: int | None = None,
    ) -> ShadowQuoteSnapshot:
        """Seed the paper broker with the current live quote."""
        recorded_at = _ensure_utc(timestamp)
        snapshot = ShadowQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last=last,
            bid=last if bid is None else bid,
            ask=last if ask is None else ask,
            timestamp=recorded_at,
        )
        self._quotes[_quote_key(symbol, exchange)] = snapshot
        self._paper_broker.set_quote(
            symbol,
            exchange,
            last=snapshot.last,
            bid=snapshot.bid,
            ask=snapshot.ask,
            timestamp=snapshot.timestamp,
        )
        if available_quantity is not None:
            self._paper_broker.set_available_quantity(symbol, exchange, available_quantity)
        if self._audit_log is not None:
            self._audit_log.record(
                AuditDomain.SHADOW,
                AuditEventType.QUOTE_UPDATED,
                {"quote": _serialize_quote(snapshot)},
                recorded_at=recorded_at,
            )
        return snapshot

    def simulate(
        self,
        signals: list[Order],
        portfolio: PortfolioState,
    ) -> list[ShadowOrderRecord]:
        """Process strategy signals through the shadow execution stack."""
        reports = self._engine.process_signals(signals, portfolio)
        records: list[ShadowOrderRecord] = []
        for report in reports:
            if report.broker_order is None:
                continue
            record = ShadowOrderRecord(
                shadow_order_id=report.broker_order.order_id,
                order=report.order,
                broker_order=_clone_broker_order(report.broker_order),
                expected_cost=report.cost,
                quote=self._quotes.get(
                    _quote_key(report.broker_order.symbol, report.broker_order.exchange)
                ),
                recorded_at=_broker_recorded_at(report.broker_order),
            )
            self._records[record.shadow_order_id] = record
            records.append(record)
            if self._audit_log is not None:
                self._audit_log.record(
                    AuditDomain.SHADOW,
                    AuditEventType.SHADOW_ORDER_RECORDED,
                    {
                        "shadow_order_id": record.shadow_order_id,
                        "order": serialize_order(record.order),
                        "broker_order": serialize_broker_order(record.broker_order),
                        "expected_cost": (
                            record.expected_cost.total if record.expected_cost is not None else None
                        ),
                        "quote": (
                            _serialize_quote(record.quote)
                            if record.quote is not None
                            else None
                        ),
                    },
                    recorded_at=record.recorded_at,
                )
        return records

    def record_live_fill(
        self,
        shadow_order_id: str,
        actual_broker_order: BrokerOrder,
        *,
        actual_cost: float = 0.0,
        instrument: str | None = None,
        order_size_pct_adv: float = 0.0,
        order_size_lots: int | None = None,
        is_expiry_day: bool = False,
    ) -> ShadowComparisonResult:
        """Compare a shadow prediction against an observed broker outcome."""
        try:
            record = self._records[shadow_order_id]
        except KeyError:
            raise ExecutionError(f"Shadow order {shadow_order_id} not found") from None

        calibration: FillCalibrationEntry | None = None
        if (
            record.broker_order.status in _FILLED_STATUSES
            and actual_broker_order.status in _FILLED_STATUSES
            and record.broker_order.filled_quantity > 0
            and actual_broker_order.filled_quantity > 0
        ):
            calibration = self._fill_calibrator.record(
                record.order.symbol,
                record.order.side,
                record.broker_order.avg_fill_price,
                actual_broker_order.avg_fill_price,
                0.0 if record.expected_cost is None else record.expected_cost.total,
                actual_cost,
            )
            if self._audit_log is not None:
                self._audit_log.record(
                    AuditDomain.EXECUTION,
                    AuditEventType.FILL_CALIBRATION_RECORDED,
                    {
                        "shadow_order_id": shadow_order_id,
                        "entry": calibration,
                        "actual_cost": actual_cost,
                    },
                    recorded_at=_broker_recorded_at(actual_broker_order),
                )
            if self._cost_calibrator is not None:
                self._cost_calibrator.observe(
                    _build_cost_observation(
                        record,
                        actual_broker_order,
                        actual_cost=actual_cost,
                        instrument=instrument or record.order.symbol,
                        order_size_pct_adv=order_size_pct_adv,
                        order_size_lots=(
                            actual_broker_order.filled_quantity
                            if order_size_lots is None
                            else order_size_lots
                        ),
                        is_expiry_day=is_expiry_day,
                    )
                )

        comparison = ShadowComparisonResult(
            shadow_order_id=shadow_order_id,
            expected_status=record.broker_order.status,
            actual_status=actual_broker_order.status,
            status_match=record.broker_order.status is actual_broker_order.status,
            actual_broker_order=_clone_broker_order(actual_broker_order),
            actual_cost=actual_cost,
            calibration=calibration,
            within_tolerance=self._fill_calibrator.within_tolerance(),
            recorded_at=_broker_recorded_at(actual_broker_order),
        )
        self._comparisons.append(comparison)
        if self._audit_log is not None:
            self._audit_log.record(
                AuditDomain.SHADOW,
                AuditEventType.SHADOW_COMPARISON_RECORDED,
                {
                    "shadow_order_id": shadow_order_id,
                    "expected_status": comparison.expected_status.name,
                    "actual_status": comparison.actual_status.name,
                    "status_match": comparison.status_match,
                    "actual_cost": actual_cost,
                    "within_tolerance": comparison.within_tolerance,
                    "actual_broker_order": serialize_broker_order(comparison.actual_broker_order),
                    "calibration": comparison.calibration,
                },
                recorded_at=comparison.recorded_at,
            )
        return comparison

    @property
    def records(self) -> list[ShadowOrderRecord]:
        """Return all recorded shadow orders."""
        return list(self._records.values())

    @property
    def comparisons(self) -> list[ShadowComparisonResult]:
        """Return all recorded shadow comparisons."""
        return list(self._comparisons)

    def get_record(self, shadow_order_id: str) -> ShadowOrderRecord:
        """Return a single recorded shadow order."""
        try:
            return self._records[shadow_order_id]
        except KeyError:
            raise ExecutionError(f"Shadow order {shadow_order_id} not found") from None

    def within_tolerance(self) -> bool:
        """Return whether observed drift remains within configured tolerance."""
        return self._fill_calibrator.within_tolerance()


_FILLED_STATUSES = frozenset({OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED})


def _clone_broker_order(order: BrokerOrder) -> BrokerOrder:
    return replace(order, metadata=dict(order.metadata))


def _quote_key(symbol: str, exchange: Exchange) -> str:
    return f"{symbol}:{exchange.value}"


def _ensure_utc(timestamp: datetime | None) -> datetime:
    if timestamp is None:
        return datetime.now(UTC)
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def _broker_recorded_at(order: BrokerOrder) -> datetime:
    for timestamp in (order.filled_at, order.submitted_at, order.created_at):
        if timestamp is not None:
            return _ensure_utc(timestamp)
    return datetime.now(UTC)


def _serialize_quote(snapshot: ShadowQuoteSnapshot) -> dict[str, Any]:
    return {
        "symbol": snapshot.symbol,
        "exchange": snapshot.exchange.name,
        "last": snapshot.last,
        "bid": snapshot.bid,
        "ask": snapshot.ask,
        "timestamp": snapshot.timestamp.isoformat(),
    }


def _build_cost_observation(
    record: ShadowOrderRecord,
    actual_broker_order: BrokerOrder,
    *,
    actual_cost: float,
    instrument: str,
    order_size_pct_adv: float,
    order_size_lots: int,
    is_expiry_day: bool,
) -> CostObservation:
    timestamp = _broker_recorded_at(actual_broker_order)
    quote = record.quote
    quoted_spread_bps = 0.0
    if quote is not None:
        quoted_spread_bps = ((quote.ask - quote.bid) / max(abs(quote.last), 0.05)) * 10_000
    expected_price = record.broker_order.avg_fill_price
    order_price = record.order.limit_price
    if order_price is None or order_price <= 0:
        order_price = expected_price
    fill_latency_ms = 0.0
    if actual_broker_order.filled_at is not None and actual_broker_order.submitted_at is not None:
        fill_latency_ms = (
            _ensure_utc(actual_broker_order.filled_at)
            - _ensure_utc(actual_broker_order.submitted_at)
        ).total_seconds() * 1000
    return CostObservation(
        instrument=instrument,
        timestamp=timestamp,
        time_bucket=classify_time_bucket(timestamp, is_expiry_day=is_expiry_day),
        side=record.order.side.name,
        order_size_lots=max(order_size_lots, 1),
        order_size_pct_adv=order_size_pct_adv,
        expected_price=expected_price,
        order_price=order_price,
        fill_price=actual_broker_order.avg_fill_price,
        quoted_spread_bps=quoted_spread_bps,
        fill_latency_ms=fill_latency_ms,
        was_partial=actual_broker_order.status is OrderStatus.PARTIALLY_FILLED,
        was_rejected=actual_broker_order.status is OrderStatus.REJECTED,
        is_expiry_day=is_expiry_day,
    )
