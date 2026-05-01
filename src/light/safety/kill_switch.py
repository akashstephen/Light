# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Kill switch — emergency position flattening within 30 seconds."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import BrokerError, ExecutionError
from light.core.types import BrokerOrder, OrderType, Side
from light.observability.audit import AuditDomain, AuditEventType

if TYPE_CHECKING:
    from light.core.protocols import BrokerInterfaceProtocol
    from light.observability.audit import DurableAuditLog


@dataclass(frozen=True)
class KillSwitchResult:
    """Result of kill switch activation."""

    status: str  # "ACTIVATED" or "FAILED"
    timestamp: datetime
    reason: str
    initiated_by: str
    orders_cancelled: int
    positions_closed: int
    errors: list[str]


class KillSwitch:
    """Emergency mechanism to flatten all positions.

    State persists to disk so it survives process restarts.
    Once activated, the system cannot trade until explicitly deactivated
    with an override code.
    """

    def __init__(
        self,
        broker: BrokerInterfaceProtocol,
        state_dir: Path | None = None,
        override_secret: str | None = None,
        order_manager: Any | None = None,
        audit_log: DurableAuditLog | None = None,
    ) -> None:
        if override_secret is None:
            raise ValueError("override_secret must be explicitly provided")
        self.broker = broker
        self.state_dir = state_dir or Path("data")
        self.state_file = self.state_dir / "kill_switch_state.json"
        self.override_secret = override_secret
        self.logger = logging.getLogger("light.kill_switch")
        self._order_manager = order_manager
        self._audit_log = audit_log

    def trigger(self, reason: str, initiated_by: str = "system") -> KillSwitchResult:
        """Activate kill switch: cancel all orders, close all positions.

        Steps:
        1. Check if already active (raise if so)
        2. Cancel all open orders
        3. Get all positions
        4. Place MARKET close orders for each position (opposite side)
        5. Persist state to disk
        6. Log everything

        Returns KillSwitchResult with summary.
        """
        if self.is_active():
            self.logger.warning("Kill switch re-triggered (already active): %s", reason)

        now = datetime.now(UTC)
        errors: list[str] = []
        orders_cancelled = 0
        positions_closed = 0

        # Cancel all tracked open orders
        open_ids: list[str] = []
        if self._order_manager is not None:
            open_ids = [o.order_id for o in self._order_manager.active_orders]
        for order_id in open_ids:
            try:
                self.broker.cancel_order(order_id)
                orders_cancelled += 1
            except (BrokerError, ExecutionError) as exc:
                errors.append(f"Failed to cancel order {order_id}: {exc}")

        # Get all positions
        try:
            positions = self.broker.get_positions()
        except (BrokerError, ExecutionError) as exc:
            errors.append(f"Failed to get positions: {exc}")
            positions = []

        # Close each position with an opposite-side market order
        for pos in positions:
            if pos.quantity == 0:
                continue
            close_side = Side.SELL if pos.quantity > 0 else Side.BUY
            close_order = BrokerOrder(
                symbol=pos.symbol,
                exchange=pos.exchange,
                side=close_side,
                order_type=OrderType.MARKET,
                product_type=pos.product_type,
                quantity=abs(pos.quantity),
                metadata={"reason": "kill_switch", "kill_reason": reason},
                expiry=pos.expiry,
                strike=pos.strike,
                option_type=pos.option_type,
                lot_size=pos.lot_size,
            )
            try:
                self.broker.place_order(close_order)
                positions_closed += 1
            except (BrokerError, ExecutionError) as exc:
                errors.append(f"Failed to close position {pos.symbol}: {exc}")

        # Persist state
        state: dict[str, Any] = {
            "active": True,
            "activated_at": now.isoformat(),
            "reason": reason,
            "initiated_by": initiated_by,
            "orders_cancelled": orders_cancelled,
            "positions_closed": positions_closed,
            "errors": errors,
        }
        self._save_state(state)

        self.logger.critical(
            "Kill switch ACTIVATED: reason=%s, initiated_by=%s, "
            "orders_cancelled=%d, positions_closed=%d, errors=%d",
            reason,
            initiated_by,
            orders_cancelled,
            positions_closed,
            len(errors),
        )
        self._record_audit_event(
            AuditEventType.KILL_SWITCH_TRIGGERED,
            {
                "status": "ACTIVATED",
                "reason": reason,
                "initiated_by": initiated_by,
                "orders_cancelled": orders_cancelled,
                "positions_closed": positions_closed,
                "errors": errors,
            },
            timestamp=now,
        )

        return KillSwitchResult(
            status="ACTIVATED",
            timestamp=now,
            reason=reason,
            initiated_by=initiated_by,
            orders_cancelled=orders_cancelled,
            positions_closed=positions_closed,
            errors=errors,
        )

    def is_active(self) -> bool:
        """Check if kill switch is currently active (reads from disk)."""
        state = self._load_state()
        return bool(state.get("active", False))

    def deactivate(self, override_code: str) -> None:
        """Deactivate kill switch. Requires valid override code.

        Override code = sha256(override_secret + date in YYYY-MM-DD format).hex()[:16]
        This means the code changes daily for security.

        Raises ValueError if code is wrong.
        """
        expected = self.generate_override_code()
        if override_code != expected:
            raise ValueError("Invalid override code")

        state = self._load_state()
        state["active"] = False
        deactivated_at = datetime.now(UTC)
        state["deactivated_at"] = deactivated_at.isoformat()
        self._save_state(state)
        self._record_audit_event(
            AuditEventType.KILL_SWITCH_DEACTIVATED,
            {"override_code_used": True},
            timestamp=deactivated_at,
        )
        self.logger.info("Kill switch deactivated")

    def generate_override_code(self) -> str:
        """Generate today's override code. For admin use only."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        raw = self.override_secret + today
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def get_state(self) -> dict[str, Any]:
        """Get current state from disk."""
        return self._load_state()

    def _save_state(self, state: dict[str, Any]) -> None:
        """Persist state to JSON file."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(state, indent=2))

    def _load_state(self) -> dict[str, Any]:
        """Load state from disk. Returns default inactive state if no file."""
        if not self.state_file.exists():
            return {"active": False}
        try:
            data: dict[str, Any] = json.loads(self.state_file.read_text())
        except (json.JSONDecodeError, OSError) as exc:
            self.logger.critical(
                "Kill switch state file corrupted — defaulting to ACTIVE: %s", exc,
            )
            return {"active": True}
        return data

    def _record_audit_event(
        self,
        event_type: AuditEventType,
        payload: dict[str, Any],
        *,
        timestamp: datetime,
    ) -> None:
        if self._audit_log is None:
            return
        self._audit_log.record(
            AuditDomain.KILL_SWITCH,
            event_type,
            payload,
            recorded_at=timestamp,
        )
