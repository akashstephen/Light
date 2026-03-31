"""Order Manager — tracks orders through a state machine with idempotency and audit log.

Manages the lifecycle of every order from creation to terminal state.
Implements strict state transitions, idempotency via keys, and an
append-only audit log of every state change.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from light.core.errors import (
    DuplicateOrderError,
    ExecutionError,
    InvalidStateTransitionError,
)
from light.core.types import BrokerOrder, OrderStatus

# ── State Machine ────────────────────────────────────────────────────────────

_VALID_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset({OrderStatus.SUBMITTED, OrderStatus.CANCELLED}),
    OrderStatus.SUBMITTED: frozenset({OrderStatus.PLACED, OrderStatus.REJECTED}),
    OrderStatus.PLACED: frozenset({
        OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED,
        OrderStatus.CANCELLED, OrderStatus.EXPIRED,
    }),
    OrderStatus.PARTIALLY_FILLED: frozenset({
        OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED,
        OrderStatus.CANCELLED, OrderStatus.EXPIRED,
    }),
}

_TERMINAL_STATES: frozenset[OrderStatus] = frozenset({
    OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.CANCELLED,
    OrderStatus.EXPIRED, OrderStatus.ERROR,
})


# ── Audit Log Entry ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AuditEntry:
    """Immutable record of a single order state change."""

    order_id: str
    from_status: OrderStatus
    to_status: OrderStatus
    timestamp: datetime
    details: dict[str, Any] = field(default_factory=dict)


# ── Order Manager ────────────────────────────────────────────────────────────


class OrderManager:
    """Tracks orders through their lifecycle with idempotency and audit logging."""

    def __init__(self) -> None:
        self._orders: dict[str, BrokerOrder] = {}
        self._idempotency_keys: dict[str, str] = {}  # key → order_id
        self._audit_log: list[AuditEntry] = []

    # ── Public API ───────────────────────────────────────────────────────

    def submit_order(self, order: BrokerOrder) -> BrokerOrder:
        """Validate and begin tracking an order.

        Raises:
            DuplicateOrderError: if an order with the same idempotency_key exists.
            ExecutionError: if the order has no order_id or is in an unexpected state.
        """
        if not order.order_id:
            raise ExecutionError("Order must have an order_id")

        if order.order_id in self._orders:
            raise DuplicateOrderError(
                f"Order {order.order_id} is already tracked"
            )

        if order.idempotency_key:
            existing_id = self._idempotency_keys.get(order.idempotency_key)
            if existing_id is not None:
                raise DuplicateOrderError(
                    f"Duplicate idempotency key '{order.idempotency_key}' "
                    f"(existing order: {existing_id})"
                )
            self._idempotency_keys[order.idempotency_key] = order.order_id

        now = _utcnow()
        tracked_order = _clone_order(
            order,
            status=OrderStatus.CREATED,
            created_at=now,
        )

        self._orders[tracked_order.order_id] = tracked_order
        self._audit_log.append(
            AuditEntry(
                order_id=tracked_order.order_id,
                from_status=OrderStatus.CREATED,
                to_status=OrderStatus.CREATED,
                timestamp=now,
                details={"event": "order_submitted"},
            )
        )
        return _clone_order(tracked_order)

    def update_status(
        self, order_id: str, new_status: OrderStatus, **kwargs: Any
    ) -> BrokerOrder:
        """Transition an order to *new_status*, enforcing the state machine.

        Extra keyword arguments are recorded in the audit entry details and,
        for recognised fields (``filled_quantity``, ``avg_fill_price``,
        ``broker_order_id``), applied to the order itself.

        Raises:
            ExecutionError: if the order is not found.
            InvalidStateTransitionError: if the transition is not allowed.
        """
        order = self._get_or_raise(order_id)
        old_status = order.status
        self._validate_transition(order_id, old_status, new_status)

        now = _utcnow()
        updates: dict[str, Any] = {"status": new_status}

        if new_status == OrderStatus.SUBMITTED:
            updates["submitted_at"] = now
        if new_status == OrderStatus.FILLED:
            updates["filled_at"] = now

        # Apply recognised kwargs to the order
        for attr in ("filled_quantity", "avg_fill_price", "broker_order_id"):
            if attr in kwargs:
                updates[attr] = kwargs[attr]

        updated_order = _clone_order(order, **updates)
        self._orders[order_id] = updated_order

        self._audit_log.append(
            AuditEntry(
                order_id=order_id,
                from_status=old_status,
                to_status=new_status,
                timestamp=now,
                details=dict(kwargs),
            )
        )
        return _clone_order(updated_order)

    def get_order(self, order_id: str) -> BrokerOrder:
        """Return the order with the given id.

        Raises:
            ExecutionError: if the order is not found.
        """
        return _clone_order(self._get_or_raise(order_id))

    def get_orders_by_status(self, status: OrderStatus) -> list[BrokerOrder]:
        """Return all orders currently in *status*."""
        return [_clone_order(o) for o in self._orders.values() if o.status == status]

    def cancel_order(self, order_id: str) -> BrokerOrder:
        """Cancel an order if it is in a cancellable state.

        Raises:
            ExecutionError: if the order is not found.
            InvalidStateTransitionError: if the order cannot be cancelled.
        """
        return self.update_status(order_id, OrderStatus.CANCELLED)

    def get_audit_log(self, order_id: str | None = None) -> list[AuditEntry]:
        """Return audit entries, optionally filtered to a single order."""
        if order_id is None:
            return list(self._audit_log)
        return [e for e in self._audit_log if e.order_id == order_id]

    @property
    def active_orders(self) -> list[BrokerOrder]:
        """Orders that are not yet in a terminal state."""
        return [
            _clone_order(o)
            for o in self._orders.values()
            if o.status not in _TERMINAL_STATES
        ]

    # ── Internals ────────────────────────────────────────────────────────

    def _get_or_raise(self, order_id: str) -> BrokerOrder:
        try:
            return self._orders[order_id]
        except KeyError:
            raise ExecutionError(f"Order {order_id} not found") from None

    @staticmethod
    def _validate_transition(
        order_id: str,
        current: OrderStatus,
        target: OrderStatus,
    ) -> None:
        allowed = _VALID_TRANSITIONS.get(current, frozenset())
        if target not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition order {order_id} "
                f"from {current.name} to {target.name}"
            )


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _clone_order(order: BrokerOrder, **changes: Any) -> BrokerOrder:
    metadata = changes.pop("metadata", order.metadata)
    return replace(order, metadata=dict(metadata), **changes)
