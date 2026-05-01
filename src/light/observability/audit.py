# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Durable append-only audit log for live execution and recovery."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import UTC, date, datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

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
    coerce_date,
    coerce_exchange,
    coerce_option_type,
)

if TYPE_CHECKING:
    from collections.abc import Iterable


class AuditDomain(Enum):
    """Top-level domain for a durable audit event."""

    EXECUTION = "execution"
    RISK = "risk"
    SESSION = "session"
    RECONCILIATION = "reconciliation"
    QUOTE = "quote"
    KILL_SWITCH = "kill_switch"
    BROKER = "broker"
    SHADOW = "shadow"


class AuditEventType(Enum):
    """Canonical durable event kinds used by live execution recovery."""

    SIGNAL_RECEIVED = "signal_received"
    RISK_CHECK_COMPLETED = "risk_check_completed"
    ORDER_STATE_RECORDED = "order_state_recorded"
    FILL_APPLIED = "fill_applied"
    RECONCILIATION_COMPLETED = "reconciliation_completed"
    SESSION_STATE_CHANGED = "session_state_changed"
    SESSION_SNAPSHOT = "session_snapshot"
    QUOTE_UPDATED = "quote_updated"
    KILL_SWITCH_TRIGGERED = "kill_switch_triggered"
    KILL_SWITCH_DEACTIVATED = "kill_switch_deactivated"
    BROKER_REQUEST_RECORDED = "broker_request_recorded"
    BROKER_RESPONSE_RECORDED = "broker_response_recorded"
    PROTECTIVE_ORDER_STATE_RECORDED = "protective_order_state_recorded"
    SHADOW_ORDER_RECORDED = "shadow_order_recorded"
    SHADOW_COMPARISON_RECORDED = "shadow_comparison_recorded"
    FILL_CALIBRATION_RECORDED = "fill_calibration_recorded"


@dataclass(frozen=True)
class AuditEvent:
    """Single append-only audit event."""

    event_id: str
    domain: AuditDomain
    event_type: AuditEventType
    recorded_at: datetime
    payload: dict[str, Any] = field(default_factory=dict)


class DurableAuditLog:
    """Writes and reads a durable append-only audit stream.

    Events are stored as JSON lines under ``{base_dir}/{YYYY-MM-DD}/events.jsonl``.
    A single ordered stream per trading day preserves replay order while the
    ``domain`` field keeps filtering modular.
    """

    def __init__(self, base_dir: Path | str = "data/audit") -> None:
        self._base_dir = Path(base_dir)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def record(
        self,
        domain: AuditDomain,
        event_type: AuditEventType,
        payload: dict[str, Any],
        *,
        recorded_at: datetime | None = None,
    ) -> AuditEvent:
        """Append one event and fsync it for crash-safe recovery."""
        event = AuditEvent(
            event_id=str(uuid.uuid4()),
            domain=domain,
            event_type=event_type,
            recorded_at=_ensure_utc(recorded_at),
            payload=_json_safe(payload),
        )
        path = self._path_for_day(event.recorded_at.date())
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(_event_to_dict(event), sort_keys=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        return event

    def read_events(
        self,
        *,
        trading_dates: Iterable[date] | None = None,
    ) -> list[AuditEvent]:
        """Read events in durable append order across one or more trading days."""
        if trading_dates is None:
            days = sorted(
                date.fromisoformat(path.name)
                for path in self._base_dir.iterdir()
                if path.is_dir() and _looks_like_iso_date(path.name)
            ) if self._base_dir.exists() else []
        else:
            days = sorted(set(trading_dates))

        events: list[AuditEvent] = []
        for trading_day in days:
            path = self._path_for_day(trading_day)
            if not path.exists():
                continue
            with path.open(encoding="utf-8") as handle:
                for raw_line in handle:
                    line = raw_line.strip()
                    if not line:
                        continue
                    payload = json.loads(line)
                    events.append(_dict_to_event(payload))
        return events

    def _path_for_day(self, trading_day: date) -> Path:
        return self._base_dir / trading_day.isoformat() / "events.jsonl"


def serialize_order(order: Order) -> dict[str, Any]:
    """Convert an immutable strategy order into JSON-safe primitives."""
    return {
        "symbol": order.symbol,
        "side": order.side.name,
        "quantity": order.quantity,
        "order_type": order.order_type.name,
        "limit_price": order.limit_price,
        "reason": order.reason,
        "strategy_id": order.strategy_id,
        "position_group_id": order.position_group_id,
        "option_contract": serialize_option_contract(order.option_contract),
    }


def deserialize_order(payload: dict[str, Any]) -> Order:
    """Rebuild an :class:`Order` from a durable audit payload."""
    return Order(
        symbol=str(payload["symbol"]),
        side=Side[str(payload["side"])],
        quantity=int(payload["quantity"]),
        order_type=OrderType[str(payload.get("order_type", OrderType.MARKET.name))],
        limit_price=_optional_float(payload.get("limit_price")),
        reason=str(payload.get("reason", "")),
        strategy_id=str(payload.get("strategy_id", "")),
        position_group_id=str(payload.get("position_group_id", "")),
        option_contract=deserialize_option_contract(payload.get("option_contract")),
    )


def serialize_broker_order(order: BrokerOrder) -> dict[str, Any]:
    """Convert a broker-tracked order into JSON-safe primitives."""
    return {
        "order_id": order.order_id,
        "broker_order_id": order.broker_order_id,
        "symbol": order.symbol,
        "exchange": order.exchange.name,
        "side": order.side.name,
        "order_type": order.order_type.name,
        "product_type": order.product_type.name,
        "quantity": order.quantity,
        "limit_price": order.limit_price,
        "trigger_price": order.trigger_price,
        "status": order.status.name,
        "filled_quantity": order.filled_quantity,
        "avg_fill_price": order.avg_fill_price,
        "idempotency_key": order.idempotency_key,
        "strategy_id": order.strategy_id,
        "metadata": dict(order.metadata),
        "position_group_id": order.position_group_id,
        "expiry": order.expiry.isoformat() if order.expiry is not None else None,
        "strike": order.strike,
        "option_type": (
            order.option_type.name if order.option_type is not None else None
        ),
        "lot_size": order.lot_size,
        "created_at": (
            _ensure_utc(order.created_at).isoformat()
            if order.created_at is not None
            else None
        ),
        "submitted_at": (
            _ensure_utc(order.submitted_at).isoformat()
            if order.submitted_at is not None
            else None
        ),
        "filled_at": (
            _ensure_utc(order.filled_at).isoformat()
            if order.filled_at is not None
            else None
        ),
    }


def deserialize_broker_order(payload: dict[str, Any]) -> BrokerOrder:
    """Rebuild a :class:`BrokerOrder` from a durable audit payload."""
    metadata = payload.get("metadata", {})
    return BrokerOrder(
        order_id=str(payload.get("order_id", "")),
        broker_order_id=_optional_str(payload.get("broker_order_id")),
        symbol=str(payload.get("symbol", "")),
        exchange=Exchange[str(payload.get("exchange", Exchange.NSE.name))],
        side=Side[str(payload.get("side", Side.BUY.name))],
        order_type=OrderType[str(payload.get("order_type", OrderType.MARKET.name))],
        product_type=ProductType[
            str(payload.get("product_type", ProductType.CNC.name))
        ],
        quantity=int(payload.get("quantity", 0)),
        limit_price=_optional_float(payload.get("limit_price")),
        trigger_price=_optional_float(payload.get("trigger_price")),
        status=OrderStatus[str(payload.get("status", OrderStatus.CREATED.name))],
        filled_quantity=int(payload.get("filled_quantity", 0)),
        avg_fill_price=float(payload.get("avg_fill_price", 0.0)),
        idempotency_key=str(payload.get("idempotency_key", "")),
        strategy_id=str(payload.get("strategy_id", "")),
        metadata={str(key): str(value) for key, value in dict(metadata).items()},
        position_group_id=str(payload.get("position_group_id", "")),
        expiry=(
            date.fromisoformat(str(payload["expiry"]))
            if payload.get("expiry")
            else None
        ),
        strike=_optional_float(payload.get("strike")),
        option_type=(
            OptionType[str(payload["option_type"])]
            if payload.get("option_type")
            else None
        ),
        lot_size=int(payload.get("lot_size", 1)),
        created_at=_optional_datetime(payload.get("created_at")),
        submitted_at=_optional_datetime(payload.get("submitted_at")),
        filled_at=_optional_datetime(payload.get("filled_at")),
    )


def serialize_option_contract(contract: OptionContract | None) -> dict[str, Any] | None:
    """Convert an option contract identity into JSON-safe primitives."""
    if contract is None:
        return None
    return {
        "underlying": contract.underlying,
        "expiry": contract.expiry.isoformat(),
        "strike": contract.strike,
        "option_type": contract.option_type.name,
        "exchange": contract.exchange.name,
        "lot_size": contract.lot_size,
    }


def deserialize_option_contract(payload: Any) -> OptionContract | None:
    """Rebuild an :class:`OptionContract` from a JSON-safe payload."""
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise ValueError("option_contract payload must be a dict or None")

    underlying = str(payload.get("underlying", "")).strip()
    expiry = coerce_date(payload.get("expiry"))
    option_type = coerce_option_type(payload.get("option_type"))
    exchange = coerce_exchange(payload.get("exchange")) or Exchange.NFO
    strike = _optional_float(payload.get("strike"))
    lot_size = int(payload.get("lot_size", 1))
    if not underlying or expiry is None or option_type is None or strike is None:
        return None
    return OptionContract(
        underlying=underlying,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        exchange=exchange,
        lot_size=lot_size,
    )


def _event_to_dict(event: AuditEvent) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "domain": event.domain.value,
        "event_type": event.event_type.value,
        "recorded_at": _ensure_utc(event.recorded_at).isoformat(),
        "payload": event.payload,
    }


def _dict_to_event(payload: dict[str, Any]) -> AuditEvent:
    return AuditEvent(
        event_id=str(payload["event_id"]),
        domain=AuditDomain(str(payload["domain"])),
        event_type=AuditEventType(str(payload["event_type"])),
        recorded_at=datetime.fromisoformat(str(payload["recorded_at"])),
        payload=dict(payload.get("payload", {})),
    )


def _ensure_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Enum):
        return value.name
    if isinstance(value, datetime):
        return _ensure_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return _json_safe(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_json_safe(item) for item in value]
    return str(value)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _optional_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(str(value))


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _looks_like_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


__all__ = [
    "AuditDomain",
    "AuditEvent",
    "AuditEventType",
    "DurableAuditLog",
    "deserialize_broker_order",
    "deserialize_option_contract",
    "deserialize_order",
    "serialize_broker_order",
    "serialize_option_contract",
    "serialize_order",
]
