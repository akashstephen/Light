# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Order Manager module (M-10)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from light.core.errors import (
    DuplicateOrderError,
    ExecutionError,
    InvalidStateTransitionError,
)
from light.core.types import BrokerOrder, OrderStatus, OrderType, Side
from light.execution.order_manager import AuditEntry, OrderManager
from light.observability.audit import (
    AuditEventType,
    DurableAuditLog,
    deserialize_broker_order,
)

if TYPE_CHECKING:
    from pathlib import Path

# ── Helpers ──────────────────────────────────────────────────────────────────


def _make_order(**kwargs: object) -> BrokerOrder:
    """Create a BrokerOrder with sensible defaults."""
    defaults: dict[str, object] = {
        "symbol": "RELIANCE",
        "side": Side.BUY,
        "quantity": 10,
        "order_type": OrderType.MARKET,
    }
    defaults.update(kwargs)
    return BrokerOrder(**defaults)  # type: ignore[arg-type]


# ── Submit & Lookup ──────────────────────────────────────────────────────────


class TestSubmitOrder:
    def test_submit_sets_created_status(self) -> None:
        mgr = OrderManager()
        order = _make_order()
        result = mgr.submit_order(order)
        assert result.status == OrderStatus.CREATED
        assert result.created_at is not None

    def test_submit_tracks_order(self) -> None:
        mgr = OrderManager()
        order = _make_order()
        tracked = mgr.submit_order(order)
        fetched = mgr.get_order(order.order_id)
        assert fetched == tracked
        assert fetched is not tracked

    def test_submit_duplicate_order_id_raises(self) -> None:
        mgr = OrderManager()
        order = _make_order()
        mgr.submit_order(order)
        dup = _make_order()
        dup.order_id = order.order_id
        with pytest.raises(DuplicateOrderError):
            mgr.submit_order(dup)

    def test_submit_without_order_id_raises(self) -> None:
        mgr = OrderManager()
        order = _make_order()
        order.order_id = ""
        with pytest.raises(ExecutionError, match="must have an order_id"):
            mgr.submit_order(order)

    def test_external_mutation_does_not_corrupt_tracked_order(self) -> None:
        mgr = OrderManager()
        original = _make_order()
        tracked = mgr.submit_order(original)
        tracked.status = OrderStatus.FILLED
        tracked.filled_quantity = 999
        fetched = mgr.get_order(original.order_id)
        assert fetched.status == OrderStatus.CREATED
        assert fetched.filled_quantity == 0


# ── Idempotency ──────────────────────────────────────────────────────────────


class TestIdempotency:
    def test_duplicate_idempotency_key_raises(self) -> None:
        mgr = OrderManager()
        mgr.submit_order(_make_order(idempotency_key="key-1"))
        with pytest.raises(DuplicateOrderError, match="idempotency"):
            mgr.submit_order(_make_order(idempotency_key="key-1"))

    def test_different_idempotency_keys_accepted(self) -> None:
        mgr = OrderManager()
        mgr.submit_order(_make_order(idempotency_key="key-1"))
        mgr.submit_order(_make_order(idempotency_key="key-2"))
        assert len(mgr.active_orders) == 2

    def test_empty_idempotency_key_not_checked(self) -> None:
        mgr = OrderManager()
        mgr.submit_order(_make_order(idempotency_key=""))
        mgr.submit_order(_make_order(idempotency_key=""))
        assert len(mgr.active_orders) == 2


# ── State Transitions ───────────────────────────────────────────────────────


class TestStateTransitions:
    def test_created_to_submitted(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        result = mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        assert result.status == OrderStatus.SUBMITTED
        assert result.submitted_at is not None

    def test_submitted_to_placed(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        result = mgr.update_status(order.order_id, OrderStatus.PLACED)
        assert result.status == OrderStatus.PLACED

    def test_placed_to_filled(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        result = mgr.update_status(
            order.order_id,
            OrderStatus.FILLED,
            filled_quantity=10,
            avg_fill_price=2500.0,
        )
        assert result.status == OrderStatus.FILLED
        assert result.filled_quantity == 10
        assert result.avg_fill_price == 2500.0
        assert result.filled_at is not None

    def test_placed_to_partially_filled(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        result = mgr.update_status(
            order.order_id,
            OrderStatus.PARTIALLY_FILLED,
            filled_quantity=5,
        )
        assert result.status == OrderStatus.PARTIALLY_FILLED
        assert result.filled_quantity == 5

    def test_partially_filled_to_partially_filled(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        mgr.update_status(
            order.order_id, OrderStatus.PARTIALLY_FILLED, filled_quantity=3
        )
        result = mgr.update_status(
            order.order_id, OrderStatus.PARTIALLY_FILLED, filled_quantity=7
        )
        assert result.filled_quantity == 7

    def test_partially_filled_to_filled(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        mgr.update_status(
            order.order_id, OrderStatus.PARTIALLY_FILLED, filled_quantity=5
        )
        result = mgr.update_status(
            order.order_id, OrderStatus.FILLED, filled_quantity=10
        )
        assert result.status == OrderStatus.FILLED

    def test_submitted_to_rejected(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        result = mgr.update_status(order.order_id, OrderStatus.REJECTED)
        assert result.status == OrderStatus.REJECTED


# ── Invalid Transitions ─────────────────────────────────────────────────────


class TestInvalidTransitions:
    def test_created_to_filled_raises(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        with pytest.raises(InvalidStateTransitionError, match=r"CREATED.*FILLED"):
            mgr.update_status(order.order_id, OrderStatus.FILLED)

    def test_filled_to_cancelled_raises(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        mgr.update_status(order.order_id, OrderStatus.FILLED)
        with pytest.raises(InvalidStateTransitionError, match=r"FILLED.*CANCELLED"):
            mgr.update_status(order.order_id, OrderStatus.CANCELLED)

    def test_rejected_is_terminal(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.REJECTED)
        with pytest.raises(InvalidStateTransitionError):
            mgr.update_status(order.order_id, OrderStatus.SUBMITTED)

    def test_cancelled_is_terminal(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.CANCELLED)
        with pytest.raises(InvalidStateTransitionError):
            mgr.update_status(order.order_id, OrderStatus.SUBMITTED)


# ── Cancel Order ─────────────────────────────────────────────────────────────


class TestCancelOrder:
    def test_cancel_from_created(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        result = mgr.cancel_order(order.order_id)
        assert result.status == OrderStatus.CANCELLED

    def test_cancel_from_placed(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        result = mgr.cancel_order(order.order_id)
        assert result.status == OrderStatus.CANCELLED

    def test_cancel_from_submitted_raises(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        with pytest.raises(InvalidStateTransitionError):
            mgr.cancel_order(order.order_id)

    def test_cancel_nonexistent_raises(self) -> None:
        mgr = OrderManager()
        with pytest.raises(ExecutionError, match="not found"):
            mgr.cancel_order("nonexistent")


# ── Query Methods ────────────────────────────────────────────────────────────


class TestQueries:
    def test_get_orders_by_status(self) -> None:
        mgr = OrderManager()
        o1 = mgr.submit_order(_make_order())
        mgr.submit_order(_make_order())
        mgr.update_status(o1.order_id, OrderStatus.SUBMITTED)
        submitted = mgr.get_orders_by_status(OrderStatus.SUBMITTED)
        created = mgr.get_orders_by_status(OrderStatus.CREATED)
        assert len(submitted) == 1
        assert len(created) == 1
        assert submitted[0].order_id == o1.order_id

    def test_get_order_not_found_raises(self) -> None:
        mgr = OrderManager()
        with pytest.raises(ExecutionError, match="not found"):
            mgr.get_order("nonexistent")

    def test_active_orders_excludes_terminal(self) -> None:
        mgr = OrderManager()
        o1 = mgr.submit_order(_make_order())
        o2 = mgr.submit_order(_make_order())
        mgr.update_status(o1.order_id, OrderStatus.CANCELLED)
        active = mgr.active_orders
        assert len(active) == 1
        assert active[0].order_id == o2.order_id


# ── Audit Log ────────────────────────────────────────────────────────────────


class TestAuditLog:
    def test_submit_creates_audit_entry(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        log = mgr.get_audit_log(order.order_id)
        assert len(log) == 1
        assert log[0].to_status == OrderStatus.CREATED
        assert log[0].timestamp is not None

    def test_transitions_accumulate_audit_entries(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        mgr.update_status(order.order_id, OrderStatus.FILLED)
        log = mgr.get_audit_log(order.order_id)
        assert len(log) == 4
        assert log[1].from_status == OrderStatus.CREATED
        assert log[1].to_status == OrderStatus.SUBMITTED
        assert log[2].from_status == OrderStatus.SUBMITTED
        assert log[2].to_status == OrderStatus.PLACED
        assert log[3].from_status == OrderStatus.PLACED
        assert log[3].to_status == OrderStatus.FILLED

    def test_audit_log_kwargs_in_details(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)
        mgr.update_status(order.order_id, OrderStatus.PLACED)
        mgr.update_status(
            order.order_id, OrderStatus.FILLED, filled_quantity=10, avg_fill_price=100.0
        )
        log = mgr.get_audit_log(order.order_id)
        assert log[-1].details["filled_quantity"] == 10
        assert log[-1].details["avg_fill_price"] == 100.0

    def test_full_audit_log_across_orders(self) -> None:
        mgr = OrderManager()
        mgr.submit_order(_make_order())
        mgr.submit_order(_make_order())
        full_log = mgr.get_audit_log()
        assert len(full_log) == 2

    def test_audit_entry_is_frozen(self) -> None:
        mgr = OrderManager()
        order = mgr.submit_order(_make_order())
        entry = mgr.get_audit_log(order.order_id)[0]
        assert isinstance(entry, AuditEntry)
        with pytest.raises(AttributeError):
            entry.order_id = "tampered"  # type: ignore[misc]

    def test_durable_audit_records_order_snapshots(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        mgr = OrderManager(audit_log=audit)
        order = mgr.submit_order(_make_order())
        mgr.update_status(order.order_id, OrderStatus.SUBMITTED)

        events = audit.read_events()
        order_events = [
            event for event in events
            if event.event_type is AuditEventType.ORDER_STATE_RECORDED
        ]
        assert len(order_events) == 2
        restored = deserialize_broker_order(order_events[-1].payload["order"])
        assert restored.order_id == order.order_id
        assert restored.status == OrderStatus.SUBMITTED
