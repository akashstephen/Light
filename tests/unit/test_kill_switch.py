# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for kill switch and circuit breaker modules."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

import light.kill as kill_cli
from light.core.config import RiskConfig
from light.core.errors import BrokerError
from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    Exchange,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
)
from light.observability.audit import AuditEventType, DurableAuditLog
from light.safety.circuit_breaker import CircuitBreaker, CircuitBreakerLevel
from light.safety.kill_switch import KillSwitch

if TYPE_CHECKING:
    from pathlib import Path


# ── Test Double ──────────────────────────────────────────────────────────────


class FakeBroker:
    """Test double implementing BrokerInterfaceProtocol."""

    def __init__(self) -> None:
        self.orders: list[BrokerOrder] = []
        self.positions: list[BrokerPosition] = []
        self.cancelled_orders: list[str] = []
        self.placed_orders: list[BrokerOrder] = []
        self.fail_on_place_order: bool = False
        self.fail_on_cancel_order: bool = False

    def connect(self, credentials: dict[str, str]) -> bool:
        return True

    def supports_position_groups(self) -> bool:
        return False

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        if self.fail_on_place_order:
            raise BrokerError("Simulated broker error on place_order")
        order.status = OrderStatus.FILLED
        order.filled_quantity = order.quantity
        self.placed_orders.append(order)
        return order

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        if self.fail_on_cancel_order:
            raise BrokerError("Simulated broker error on cancel_order")
        self.cancelled_orders.append(broker_order_id)
        return BrokerOrder(
            broker_order_id=broker_order_id, status=OrderStatus.CANCELLED
        )

    def get_positions(self) -> list[BrokerPosition]:
        return self.positions

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        return BrokerOrder(broker_order_id=broker_order_id)

    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]:
        return {"ltp": 100.0}

    def subscribe_quotes(self, symbols: list[str], callback: Any) -> None:
        pass

    def disconnect(self) -> None:
        pass


class _FakeOrderManager:
    """Minimal fake for testing kill switch order cancellation."""

    def __init__(self, active: list[BrokerOrder] | None = None) -> None:
        self._active = active or []

    @property
    def active_orders(self) -> list[BrokerOrder]:
        return self._active


# ── KillSwitch Tests ─────────────────────────────────────────────────────────


class TestKillSwitch:
    def test_trigger_cancels_all_orders(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        orders = [
            BrokerOrder(order_id=f"order-{i}", symbol="X", status=OrderStatus.PLACED)
            for i in range(1, 4)
        ]
        om = _FakeOrderManager(active=orders)
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret", order_manager=om)

        ks.trigger("test reason")

        assert broker.cancelled_orders == ["order-1", "order-2", "order-3"]

    def test_trigger_closes_all_positions(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        broker.positions = [
            BrokerPosition(
                "RELIANCE", Exchange.NSE, ProductType.CNC, 100, 2500.0, 2400.0, -10000.0
            ),
            BrokerPosition(
                "TCS", Exchange.NSE, ProductType.CNC, -50, 3500.0, 3600.0, -5000.0
            ),
        ]
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        ks.trigger("emergency")

        assert len(broker.placed_orders) == 2
        # Long RELIANCE → sell to close
        assert broker.placed_orders[0].symbol == "RELIANCE"
        assert broker.placed_orders[0].side == Side.SELL
        assert broker.placed_orders[0].quantity == 100
        assert broker.placed_orders[0].order_type == OrderType.MARKET
        # Short TCS → buy to close
        assert broker.placed_orders[1].symbol == "TCS"
        assert broker.placed_orders[1].side == Side.BUY
        assert broker.placed_orders[1].quantity == 50

    def test_trigger_returns_result_summary(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        broker.positions = [
            BrokerPosition(
                "INFY", Exchange.NSE, ProductType.CNC, 200, 1500.0, 1450.0, -10000.0
            ),
        ]
        om = _FakeOrderManager(active=[
            BrokerOrder(order_id="order-1", symbol="X", status=OrderStatus.PLACED),
        ])
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret", order_manager=om)

        result = ks.trigger("drawdown exceeded", initiated_by="risk_manager")

        assert result.status == "ACTIVATED"
        assert result.reason == "drawdown exceeded"
        assert result.initiated_by == "risk_manager"
        assert result.orders_cancelled == 1
        assert result.positions_closed == 1
        assert result.errors == []
        assert result.timestamp is not None

    def test_trigger_persists_state_to_disk(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        ks.trigger("test persist")

        state_file = tmp_path / "kill_switch_state.json"
        assert state_file.exists()
        state = json.loads(state_file.read_text())
        assert state["active"] is True
        assert state["reason"] == "test persist"

    def test_is_active_reads_from_disk(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        assert ks.is_active() is False
        ks.trigger("activate")
        assert ks.is_active() is True

    def test_is_active_false_when_no_state_file(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path / "nonexistent", override_secret="test-secret")

        assert ks.is_active() is False

    def test_double_trigger_retries_successfully(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        result1 = ks.trigger("first")
        assert result1.status == "ACTIVATED"

        # Re-trigger should succeed (for retry after partial failure)
        result2 = ks.trigger("second")
        assert result2.status == "ACTIVATED"
        assert ks.is_active()

    def test_deactivate_with_correct_code(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")
        ks.trigger("test")

        code = ks.generate_override_code()
        ks.deactivate(code)

        assert ks.is_active() is False

    def test_deactivate_with_wrong_code_raises(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")
        ks.trigger("test")

        with pytest.raises(ValueError, match="Invalid override code"):
            ks.deactivate("wrong-code-12345")

    def test_state_survives_new_instance(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks1 = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")
        ks1.trigger("persist test")

        # New instance pointing at the same state directory
        ks2 = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")
        assert ks2.is_active() is True

    def test_trigger_with_broker_error_still_reports(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        broker.positions = [
            BrokerPosition(
                "SBIN", Exchange.NSE, ProductType.CNC, 100, 600.0, 580.0, -2000.0
            ),
        ]
        broker.fail_on_place_order = True
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        result = ks.trigger("error test")

        assert result.status == "ACTIVATED"
        assert result.positions_closed == 0
        assert len(result.errors) == 1
        assert "Failed to close position SBIN" in result.errors[0]

    def test_trigger_handles_empty_portfolio(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        ks = KillSwitch(broker, state_dir=tmp_path, override_secret="test-secret")

        result = ks.trigger("empty portfolio")

        assert result.status == "ACTIVATED"
        assert result.orders_cancelled == 0
        assert result.positions_closed == 0
        assert result.errors == []

    def test_trigger_and_deactivate_write_durable_audit(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        audit = DurableAuditLog(tmp_path / "audit")
        ks = KillSwitch(
            broker,
            state_dir=tmp_path / "state",
            override_secret="test-secret",
            audit_log=audit,
        )

        ks.trigger("audit test")
        ks.deactivate(ks.generate_override_code())

        events = audit.read_events()
        assert [event.event_type for event in events] == [
            AuditEventType.KILL_SWITCH_TRIGGERED,
            AuditEventType.KILL_SWITCH_DEACTIVATED,
        ]


class TestKillSwitchCLI:
    def test_trigger_command_writes_state_and_json(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        exit_code = kill_cli.main(
            [
                "trigger",
                "--reason",
                "phase0 drill",
                "--state-dir",
                str(tmp_path / "state"),
                "--audit-dir",
                str(tmp_path / "audit"),
                "--override-secret",
                "test-secret",
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 0
        assert payload["ok"] is True
        assert payload["status"] == "ACTIVATED"
        assert json.loads(
            (tmp_path / "state" / "kill_switch_state.json").read_text()
        )["active"] is True

    def test_status_command_reports_inactive_without_state_file(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        exit_code = kill_cli.main(
            [
                "status",
                "--state-dir",
                str(tmp_path / "state"),
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 0
        assert payload["ok"] is True
        assert payload["state"]["active"] is False

    def test_generate_override_code_and_deactivate_round_trip(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        generate_exit = kill_cli.main(
            [
                "generate-override-code",
                "--override-secret",
                "test-secret",
                "--json",
            ]
        )
        generated = json.loads(capsys.readouterr().out)

        trigger_exit = kill_cli.main(
            [
                "trigger",
                "--reason",
                "round trip",
                "--state-dir",
                str(tmp_path / "state"),
                "--audit-dir",
                str(tmp_path / "audit"),
                "--override-secret",
                "test-secret",
                "--json",
            ]
        )
        _ = capsys.readouterr()

        deactivate_exit = kill_cli.main(
            [
                "deactivate",
                "--override-code",
                generated["override_code"],
                "--state-dir",
                str(tmp_path / "state"),
                "--audit-dir",
                str(tmp_path / "audit"),
                "--override-secret",
                "test-secret",
                "--json",
            ]
        )

        payload = json.loads(capsys.readouterr().out)
        assert generate_exit == 0
        assert trigger_exit == 0
        assert deactivate_exit == 0
        assert payload["ok"] is True
        assert payload["state"]["active"] is False

    def test_trigger_command_requires_override_secret(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        exit_code = kill_cli.main(
            [
                "trigger",
                "--reason",
                "missing secret",
                "--state-dir",
                str(tmp_path / "state"),
                "--audit-dir",
                str(tmp_path / "audit"),
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 1
        assert payload["ok"] is False
        assert "Missing kill-switch override secret" in payload["error"]


# ── CircuitBreaker Tests ─────────────────────────────────────────────────────


class TestCircuitBreaker:
    def test_normal_state_initially(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        state = cb.get_state()

        assert state.level == CircuitBreakerLevel.NORMAL
        assert state.drawdown_pct == 0.0

    def test_level_1_triggered_on_drawdown(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)  # establish peak
        state = cb.update(90_000.0)  # 10% drawdown

        assert state.level == CircuitBreakerLevel.LEVEL_1
        assert state.drawdown_pct == pytest.approx(10.0)

    def test_level_2_triggered_on_deeper_drawdown(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        state = cb.update(85_000.0)  # 15% drawdown

        assert state.level == CircuitBreakerLevel.LEVEL_2
        assert state.drawdown_pct == pytest.approx(15.0)

    def test_kill_level_triggered(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        state = cb.update(75_000.0)  # 25% drawdown

        assert state.level == CircuitBreakerLevel.KILL
        assert state.drawdown_pct == pytest.approx(25.0)

    def test_can_open_position_false_at_level_2(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        cb.update(85_000.0)

        assert cb.can_open_new_position() is False

    def test_position_size_multiplier_at_level_1(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        cb.update(90_000.0)

        assert cb.position_size_multiplier() == 0.5

    def test_peak_equity_tracks_high_water_mark(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(80_000.0)
        cb.update(100_000.0)
        cb.update(95_000.0)

        assert cb.peak_equity == 100_000.0

    def test_recovery_returns_to_normal(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        state = cb.update(90_000.0)  # Level 1
        assert state.level == CircuitBreakerLevel.LEVEL_1

        # Recovery to 91k → 9% drawdown → below 10% threshold → NORMAL
        state = cb.update(91_000.0)
        assert state.level == CircuitBreakerLevel.NORMAL

    def test_reset_clears_state(self) -> None:
        cb = CircuitBreaker(RiskConfig())
        cb.update(100_000.0)
        cb.update(85_000.0)
        assert cb.current_level == CircuitBreakerLevel.LEVEL_2

        cb.reset(new_peak=100_000.0)

        assert cb.current_level == CircuitBreakerLevel.NORMAL
        assert cb.peak_equity == 100_000.0
        state = cb.get_state()
        assert state.level == CircuitBreakerLevel.NORMAL
