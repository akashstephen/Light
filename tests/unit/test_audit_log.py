"""Tests for the durable audit log."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from light.core.types import BrokerOrder, Order, OrderStatus, OrderType, Side
from light.observability.audit import (
    AuditDomain,
    AuditEventType,
    DurableAuditLog,
    deserialize_broker_order,
    deserialize_order,
    serialize_broker_order,
    serialize_order,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_record_and_read_events_preserves_append_order(tmp_path: Path) -> None:
    audit = DurableAuditLog(tmp_path / "audit")
    trading_day = date(2026, 3, 31)
    opened = datetime(2026, 3, 31, 9, 15, tzinfo=UTC)
    filled = opened + timedelta(seconds=1)

    audit.record(
        AuditDomain.EXECUTION,
        AuditEventType.SIGNAL_RECEIVED,
        {"sequence": 1},
        recorded_at=opened,
    )
    audit.record(
        AuditDomain.EXECUTION,
        AuditEventType.FILL_APPLIED,
        {"sequence": 2},
        recorded_at=filled,
    )

    events = audit.read_events(trading_dates=[trading_day])
    assert [event.payload["sequence"] for event in events] == [1, 2]


def test_order_and_broker_order_round_trip() -> None:
    signal = Order(
        symbol="RELIANCE",
        side=Side.BUY,
        quantity=10,
        order_type=OrderType.LIMIT,
        limit_price=2500.0,
        reason="signal",
        strategy_id="alpha-1",
    )
    broker_order = BrokerOrder(
        symbol="RELIANCE",
        side=Side.BUY,
        quantity=10,
        order_type=OrderType.LIMIT,
        limit_price=2500.0,
        strategy_id="alpha-1",
        status=OrderStatus.FILLED,
        filled_quantity=10,
        avg_fill_price=2500.0,
    )

    assert deserialize_order(serialize_order(signal)) == signal
    restored_broker_order = deserialize_broker_order(
        serialize_broker_order(broker_order)
    )
    assert restored_broker_order.symbol == broker_order.symbol
    assert restored_broker_order.status == broker_order.status
    assert restored_broker_order.filled_quantity == broker_order.filled_quantity
