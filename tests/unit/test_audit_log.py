# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the durable audit log."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from light.core.types import (
    BrokerOrder,
    Exchange,
    OptionContract,
    OptionType,
    Order,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
)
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
    contract = OptionContract(
        underlying="NIFTY",
        expiry=date(2025, 2, 27),
        strike=23000.0,
        option_type=OptionType.CE,
        exchange=Exchange.NFO,
        lot_size=25,
    )
    signal = Order(
        symbol="NIFTY",
        side=Side.BUY,
        quantity=50,
        order_type=OrderType.LIMIT,
        limit_price=125.0,
        reason="signal",
        strategy_id="alpha-1",
        position_group_id="call-spread-1",
        option_contract=contract,
    )
    broker_order = BrokerOrder(
        symbol="NIFTY",
        exchange=Exchange.NFO,
        side=Side.BUY,
        quantity=50,
        order_type=OrderType.LIMIT,
        limit_price=125.0,
        strategy_id="alpha-1",
        position_group_id="call-spread-1",
        product_type=ProductType.NRML,
        status=OrderStatus.FILLED,
        filled_quantity=50,
        avg_fill_price=125.0,
        expiry=contract.expiry,
        strike=contract.strike,
        option_type=contract.option_type,
        lot_size=contract.lot_size,
    )

    assert deserialize_order(serialize_order(signal)) == signal
    restored_broker_order = deserialize_broker_order(
        serialize_broker_order(broker_order)
    )
    assert restored_broker_order.symbol == broker_order.symbol
    assert restored_broker_order.status == broker_order.status
    assert restored_broker_order.filled_quantity == broker_order.filled_quantity
    assert restored_broker_order.option_contract == contract
    assert restored_broker_order.lot_size == contract.lot_size
