# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for shadow execution onboarding flow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from light.core.errors import ExecutionError
from light.core.types import (
    BrokerOrder,
    CostBreakdown,
    Exchange,
    Order,
    OrderStatus,
    PortfolioState,
    Side,
)
from light.costs.calibrator import CostCalibrationConfig, OnlineCostCalibrator
from light.execution.engine import ExecutionEngine
from light.execution.order_manager import OrderManager
from light.execution.paper_broker import PaperBroker
from light.execution.position_tracker import PositionTracker
from light.execution.risk_gateway import RiskGateway, RiskLimits
from light.execution.shadow_executor import ShadowExecutor
from light.observability.audit import AuditEventType, DurableAuditLog

if TYPE_CHECKING:
    from pathlib import Path


class FixedCostEngine:
    """Minimal cost engine for shadow-execution tests."""

    def __init__(self, total_cost: float = 5.0) -> None:
        self._cost = CostBreakdown(
            brokerage=total_cost,
            stt=0.0,
            exchange_txn_fee=0.0,
            gst=0.0,
            stamp_duty=0.0,
            sebi_fee=0.0,
        )

    def compute_costs(self, trade: object) -> CostBreakdown:
        return self._cost

    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: str,
    ) -> CostBreakdown:
        return self._cost


def _build_shadow(
    tmp_path: Path,
) -> tuple[ShadowExecutor, PaperBroker, OnlineCostCalibrator, DurableAuditLog]:
    audit = DurableAuditLog(tmp_path / "audit")
    broker = PaperBroker()
    broker.connect({})
    calibrator = OnlineCostCalibrator(
        CostCalibrationConfig(min_observations_for_calibrated=1)
    )
    engine = ExecutionEngine(
        broker=broker,
        risk_gateway=RiskGateway(limits=RiskLimits(max_position_pct=0.50)),
        position_tracker=PositionTracker(),
        order_manager=OrderManager(audit_log=audit),
        cost_engine=FixedCostEngine(),
        audit_log=audit,
    )
    shadow = ShadowExecutor(
        engine,
        broker,
        cost_calibrator=calibrator,
        audit_log=audit,
    )
    return shadow, broker, calibrator, audit


def _portfolio() -> PortfolioState:
    return PortfolioState(cash=1_000_000.0, positions=())


class TestShadowExecutor:
    def test_seed_quote_updates_shadow_broker(self, tmp_path: Path) -> None:
        shadow, broker, _, audit = _build_shadow(tmp_path)

        snapshot = shadow.seed_quote(
            "RELIANCE",
            Exchange.NSE,
            last=2500.0,
            bid=2499.0,
            ask=2501.0,
            available_quantity=7,
        )

        quote = broker.get_quote("RELIANCE", "NSE")
        assert snapshot.ask == 2501.0
        assert quote["ask"] == 2501.0
        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.QUOTE_UPDATED in event_types

    def test_simulate_records_shadow_order(self, tmp_path: Path) -> None:
        shadow, _, _, audit = _build_shadow(tmp_path)
        shadow.seed_quote(
            "RELIANCE",
            Exchange.NSE,
            last=2500.0,
            bid=2499.0,
            ask=2501.0,
            available_quantity=7,
        )

        records = shadow.simulate(
            [Order(symbol="RELIANCE", side=Side.BUY, quantity=10)],
            _portfolio(),
        )

        assert len(records) == 1
        record = records[0]
        assert record.broker_order.status is OrderStatus.PARTIALLY_FILLED
        assert record.broker_order.filled_quantity == 7
        assert record.expected_cost is not None
        assert record.expected_cost.total == pytest.approx(5.0)
        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.SHADOW_ORDER_RECORDED in event_types

    def test_record_live_fill_updates_calibration_and_cost_model(
        self, tmp_path: Path
    ) -> None:
        shadow, _, calibrator, audit = _build_shadow(tmp_path)
        shadow.seed_quote(
            "RELIANCE",
            Exchange.NSE,
            last=2500.0,
            bid=2499.0,
            ask=2501.0,
            available_quantity=7,
        )
        record = shadow.simulate(
            [Order(symbol="RELIANCE", side=Side.BUY, quantity=10)],
            _portfolio(),
        )[0]
        submitted_at = datetime.now(UTC)
        actual_order = BrokerOrder(
            symbol="RELIANCE",
            exchange=Exchange.NSE,
            side=Side.BUY,
            quantity=10,
            broker_order_id="BRK-LIVE-1",
            status=OrderStatus.PARTIALLY_FILLED,
            filled_quantity=7,
            avg_fill_price=2502.0,
            submitted_at=submitted_at,
            filled_at=submitted_at + timedelta(milliseconds=250),
        )

        comparison = shadow.record_live_fill(
            record.shadow_order_id,
            actual_order,
            actual_cost=6.0,
            order_size_pct_adv=0.01,
        )

        assert comparison.calibration is not None
        assert comparison.within_tolerance is True
        assert len(calibrator.observations) == 1
        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.FILL_CALIBRATION_RECORDED in event_types
        assert AuditEventType.SHADOW_COMPARISON_RECORDED in event_types

    def test_record_live_fill_requires_known_shadow_order(self, tmp_path: Path) -> None:
        shadow, _, _, _ = _build_shadow(tmp_path)
        with pytest.raises(ExecutionError, match="not found"):
            shadow.record_live_fill(
                "missing-shadow-order",
                BrokerOrder(status=OrderStatus.FILLED),
            )
