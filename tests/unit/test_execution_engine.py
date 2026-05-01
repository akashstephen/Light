# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Execution Engine module (M-15)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

import pytest

from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    CostBreakdown,
    Exchange,
    OptionContract,
    OptionType,
    Order,
    OrderStatus,
    PortfolioState,
    Position,
    ProductType,
    Side,
    Trade,
)
from light.execution.engine import (
    ExecutionEngine,
    ExecutionRecoveryReport,
    ExecutionReport,
)
from light.execution.order_manager import OrderManager
from light.execution.position_tracker import PositionTracker
from light.execution.risk_gateway import RiskCheckResult, RiskGateway, RiskLimits
from light.observability.audit import AuditEventType, DurableAuditLog

if TYPE_CHECKING:
    from pathlib import Path

# ── Fakes ────────────────────────────────────────────────────────────────────


class FakeBroker:
    """Simulates broker: fills every order immediately at limit or fixed price."""

    def __init__(self, fill_price: float = 100.0) -> None:
        self.fill_price = fill_price
        self.placed_orders: list[BrokerOrder] = []
        self._positions: list[BrokerPosition] = []
        self.should_fail: bool = False
        self.available_quantity: int | None = None
        self.reject_reason: str | None = None
        self.supports_position_groups_result: bool = False

    def connect(self, credentials: dict[str, str]) -> bool:
        return True

    def supports_position_groups(self) -> bool:
        return self.supports_position_groups_result

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        if self.should_fail:
            msg = "Broker unavailable"
            raise RuntimeError(msg)
        order.broker_order_id = f"BRK-{order.order_id[:8]}"
        if self.reject_reason is not None:
            order.status = OrderStatus.REJECTED
            order.metadata["rejection_reason"] = self.reject_reason
            self.placed_orders.append(order)
            return order

        filled_quantity = (
            order.quantity
            if self.available_quantity is None
            else min(order.quantity, self.available_quantity)
        )
        if filled_quantity == 0:
            order.status = OrderStatus.REJECTED
            order.metadata["rejection_reason"] = "No liquidity"
            self.placed_orders.append(order)
            return order

        order.status = (
            OrderStatus.FILLED
            if filled_quantity == order.quantity
            else OrderStatus.PARTIALLY_FILLED
        )
        order.filled_quantity = filled_quantity
        order.avg_fill_price = order.limit_price or self.fill_price
        self.placed_orders.append(order)
        return order

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        return BrokerOrder(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def get_positions(self) -> list[BrokerPosition]:
        return self._positions

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        return BrokerOrder(broker_order_id=broker_order_id, status=OrderStatus.FILLED)

    def get_quote(
        self,
        symbol: str,
        exchange: str,
        option_contract: OptionContract | None = None,
    ) -> dict[str, object]:
        return {"ltp": self.fill_price, "symbol": symbol}

    def subscribe_quotes(self, symbols: list[str], callback: object) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def set_positions(self, positions: list[BrokerPosition]) -> None:
        self._positions = positions


class FakeRiskGateway:
    """Always passes unless configured to reject."""

    def __init__(self) -> None:
        self.reject_symbols: set[str] = set()
        self.reject_reason: str = "blocked"
        self.checked_orders: list[Order] = []
        self._daily_order_count = 0
        self._daily_turnover = 0.0
        self._last_reset_date: str | None = None

    def check_order(
        self,
        order: Order,
        portfolio: PortfolioState,
        current_date: date | None = None,
    ) -> RiskCheckResult:
        self.checked_orders.append(order)
        if order.symbol in self.reject_symbols:
            return RiskCheckResult(
                passed=False,
                reasons=(self.reject_reason,),
                order=order,
            )
        self._daily_order_count += 1
        self._daily_turnover += float(order.quantity * (order.limit_price or 0.0))
        self._last_reset_date = (current_date or portfolio.date or date.today()).isoformat()
        return RiskCheckResult(passed=True, reasons=(), order=order)

    def get_risk_report(self) -> dict[str, object]:
        return {
            "daily_order_count": self._daily_order_count,
            "daily_turnover": self._daily_turnover,
            "last_reset_date": self._last_reset_date,
        }

    def restore_state(
        self,
        *,
        daily_order_count: int,
        daily_turnover: float,
        last_reset_date: date | None,
    ) -> None:
        self._daily_order_count = daily_order_count
        self._daily_turnover = daily_turnover
        self._last_reset_date = (
            last_reset_date.isoformat() if last_reset_date is not None else None
        )


class FakePositionTracker:
    """Tracks positions in a simple dict."""

    def __init__(self) -> None:
        self._positions: dict[str, Position] = {}
        self._reconcile_result: list[str] = []
        self._aggregated_reconcile_result: list[str] | None = None
        self.last_reconcile_mode: str | None = None

    def apply_fill(
        self,
        symbol: str,
        side: Side,
        quantity: int,
        price: float,
        strategy_id: str = "",
        cost: float = 0.0,
        option_contract: OptionContract | None = None,
        position_group_id: str = "",
    ) -> Position:
        pos = Position(
            symbol=symbol,
            quantity=quantity,
            avg_price=price,
            current_price=price,
            strategy_id=strategy_id,
            option_contract=option_contract,
            position_group_id=position_group_id,
        )
        self._positions[pos.position_key] = pos
        return pos

    def get_position(
        self,
        symbol: str,
        option_contract: OptionContract | None = None,
        position_group_id: str = "",
    ) -> Position | None:
        base_key = option_contract.contract_key if option_contract is not None else symbol
        key = (
            f"{base_key}::{position_group_id}"
            if position_group_id
            else base_key
        )
        return self._positions.get(key)

    def get_all_positions(self) -> list[Position]:
        return list(self._positions.values())

    def reconcile(self, broker_positions: list[BrokerPosition]) -> list[str]:
        self.last_reconcile_mode = "exact"
        return self._reconcile_result

    def reconcile_aggregated_by_instrument(
        self,
        broker_positions: list[BrokerPosition],
    ) -> list[str]:
        self.last_reconcile_mode = "aggregated"
        if self._aggregated_reconcile_result is not None:
            return self._aggregated_reconcile_result
        return self._reconcile_result

    def set_reconcile_result(self, result: list[str]) -> None:
        self._reconcile_result = result

    def set_aggregated_reconcile_result(self, result: list[str]) -> None:
        self._aggregated_reconcile_result = result


class FakeOrderManager:
    """Tracks orders through state machine without validation."""

    def __init__(self) -> None:
        self._orders: dict[str, BrokerOrder] = {}

    def submit_order(self, order: BrokerOrder) -> BrokerOrder:
        order.status = OrderStatus.SUBMITTED
        self._orders[order.order_id] = order
        return order

    def update_status(
        self, order_id: str, new_status: OrderStatus, **kwargs: object,
    ) -> BrokerOrder:
        order = self._orders[order_id]
        order.status = new_status
        if "filled_quantity" in kwargs:
            order.filled_quantity = int(kwargs["filled_quantity"])  # type: ignore[arg-type]
        if "avg_fill_price" in kwargs:
            order.avg_fill_price = float(kwargs["avg_fill_price"])  # type: ignore[arg-type]
        if "broker_order_id" in kwargs:
            order.broker_order_id = str(kwargs["broker_order_id"])
        return order

    def get_order(self, order_id: str) -> BrokerOrder:
        return self._orders[order_id]

    def get_orders_by_status(self, status: OrderStatus) -> list[BrokerOrder]:
        return [o for o in self._orders.values() if o.status == status]

    @property
    def active_orders(self) -> list[BrokerOrder]:
        terminal = {OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.CANCELLED}
        return [o for o in self._orders.values() if o.status not in terminal]


_ZERO_COST = CostBreakdown(
    brokerage=0.0,
    stt=0.0,
    exchange_txn_fee=0.0,
    gst=0.0,
    stamp_duty=0.0,
    sebi_fee=0.0,
)


class FakeCostEngine:
    """Returns a fixed cost breakdown."""

    def __init__(self, cost: CostBreakdown | None = None) -> None:
        self._cost = cost or _ZERO_COST
        self.should_fail: bool = False

    def compute_costs(self, trade: Trade) -> CostBreakdown:
        if self.should_fail:
            msg = "Cost computation error"
            raise RuntimeError(msg)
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


@dataclass
class FakeAlertDispatcher:
    """Records all alert calls."""

    trade_alerts: list[dict[str, object]] = field(default_factory=list)
    rejection_alerts: list[dict[str, object]] = field(default_factory=list)
    outage_alerts: list[str] = field(default_factory=list)
    reconciliation_alerts: list[dict[str, object]] = field(default_factory=list)

    def on_kill_switch(self, reason: str, positions_closed: int) -> bool:
        return True

    def on_broker_outage(self, error: str) -> bool:
        self.outage_alerts.append(error)
        return True

    def on_order_rejected(self, order_id: str, reason: str) -> bool:
        self.rejection_alerts.append({"order_id": order_id, "reason": reason})
        return True

    def on_risk_limit_breached(self, rule: str, current: float, limit: float) -> bool:
        return True

    def on_reconciliation_mismatch(
        self, expected: dict[str, object], actual: dict[str, object],
    ) -> bool:
        self.reconciliation_alerts.append({"expected": expected, "actual": actual})
        return True

    def on_daily_pnl(self, pnl: float, return_pct: float) -> bool:
        return True

    def on_trade_executed(self, symbol: str, side: str, qty: int, price: float) -> bool:
        self.trade_alerts.append(
            {"symbol": symbol, "side": side, "qty": qty, "price": price},
        )
        return True


# ── Fixtures ─────────────────────────────────────────────────────────────────


def _make_order(**kwargs: object) -> Order:
    defaults: dict[str, object] = {
        "symbol": "RELIANCE",
        "side": Side.BUY,
        "quantity": 10,
        "limit_price": 2500.0,
    }
    defaults.update(kwargs)
    return Order(**defaults)  # type: ignore[arg-type]


def _make_portfolio(
    cash: float = 1_000_000.0,
    positions: tuple[Position, ...] = (),
) -> PortfolioState:
    return PortfolioState(cash=cash, positions=positions)


def _build_engine(
    *,
    broker: FakeBroker | None = None,
    risk: FakeRiskGateway | None = None,
    tracker: FakePositionTracker | None = None,
    orders: FakeOrderManager | None = None,
    costs: FakeCostEngine | None = None,
    alerts: FakeAlertDispatcher | None = None,
) -> tuple[
    ExecutionEngine,
    FakeBroker,
    FakeRiskGateway,
    FakePositionTracker,
    FakeOrderManager,
    FakeCostEngine,
    FakeAlertDispatcher,
]:
    b = broker or FakeBroker()
    r = risk or FakeRiskGateway()
    t = tracker or FakePositionTracker()
    o = orders or FakeOrderManager()
    c = costs or FakeCostEngine()
    a = alerts or FakeAlertDispatcher()
    engine = ExecutionEngine(
        broker=b,
        risk_gateway=r,
        position_tracker=t,
        order_manager=o,
        cost_engine=c,
        alert_dispatcher=a,
    )
    return engine, b, r, t, o, c, a


# ── ExecutionReport Tests ────────────────────────────────────────────────────


class TestExecutionReport:
    def test_is_frozen(self) -> None:
        order = _make_order()
        report = ExecutionReport(order=order, accepted=True)
        with pytest.raises(AttributeError):
            report.accepted = False  # type: ignore[misc]

    def test_defaults(self) -> None:
        order = _make_order()
        report = ExecutionReport(order=order, accepted=True)
        assert report.rejection_reason == ""
        assert report.fill_price is None
        assert report.fill_quantity is None
        assert report.cost is None
        assert report.broker_order is None


# ── Happy Path Tests ─────────────────────────────────────────────────────────


class TestHappyPath:
    def test_single_order_fills(self) -> None:
        engine, _broker, *_ = _build_engine()
        orders = [_make_order()]
        reports = engine.process_signals(orders, _make_portfolio())

        assert len(reports) == 1
        r = reports[0]
        assert r.accepted is True
        assert r.fill_price == 2500.0
        assert r.fill_quantity == 10
        assert r.rejection_reason == ""
        assert r.broker_order is not None
        assert r.broker_order.status is OrderStatus.FILLED

    def test_multiple_orders_all_fill(self) -> None:
        engine, *_ = _build_engine()
        orders = [
            _make_order(symbol="RELIANCE"),
            _make_order(symbol="TCS", limit_price=3500.0),
            _make_order(symbol="INFY", limit_price=1500.0),
        ]
        reports = engine.process_signals(orders, _make_portfolio())

        assert len(reports) == 3
        assert all(r.accepted for r in reports)
        assert reports[1].fill_price == 3500.0

    def test_position_updated_on_fill(self) -> None:
        engine, _, _, tracker, *_ = _build_engine()
        engine.process_signals([_make_order()], _make_portfolio())

        pos = tracker.get_position("RELIANCE")
        assert pos is not None
        assert pos.quantity == 10
        assert pos.avg_price == 2500.0

    def test_option_order_maps_contract_fields_to_broker(self) -> None:
        engine, broker, _, tracker, *_ = _build_engine()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        report = engine.process_signals(
            [
                _make_order(
                    symbol="NIFTY",
                    quantity=50,
                    limit_price=120.0,
                    option_contract=contract,
                    position_group_id="call-spread-1",
                )
            ],
            _make_portfolio(),
        )[0]

        assert report.accepted is True
        broker_order = broker.placed_orders[0]
        assert broker_order.exchange is Exchange.NFO
        assert broker_order.product_type is ProductType.NRML
        assert broker_order.expiry == contract.expiry
        assert broker_order.strike == contract.strike
        assert broker_order.option_type is contract.option_type
        assert broker_order.position_group_id == "call-spread-1"
        assert report.broker_order is not None
        assert report.broker_order.position_group_id == "call-spread-1"
        position = tracker.get_position("NIFTY", contract, "call-spread-1")
        assert position is not None
        assert position.option_contract == contract
        assert position.position_group_id == "call-spread-1"

    def test_cost_computed_on_fill(self) -> None:
        cost = CostBreakdown(
            brokerage=20.0, stt=2.5, exchange_txn_fee=0.86,
            gst=3.75, stamp_duty=0.38, sebi_fee=0.03,
        )
        engine, *_ = _build_engine(costs=FakeCostEngine(cost))
        reports = engine.process_signals([_make_order()], _make_portfolio())

        assert reports[0].cost is not None
        assert reports[0].cost.total == pytest.approx(27.52)

    def test_trade_alert_sent_on_fill(self) -> None:
        engine, _, _, _, _, _, alerts = _build_engine()
        engine.process_signals([_make_order()], _make_portfolio())

        assert len(alerts.trade_alerts) == 1
        assert alerts.trade_alerts[0]["symbol"] == "RELIANCE"
        assert alerts.trade_alerts[0]["side"] == "BUY"

    def test_order_tracked_in_manager(self) -> None:
        engine, _, _, _, order_mgr, *_ = _build_engine()
        engine.process_signals([_make_order()], _make_portfolio())

        filled = order_mgr.get_orders_by_status(OrderStatus.FILLED)
        assert len(filled) == 1
        assert filled[0].symbol == "RELIANCE"

    def test_process_signal_writes_durable_audit(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        broker = FakeBroker(fill_price=101.0)
        risk = FakeRiskGateway()
        tracker = PositionTracker()
        order_manager = OrderManager(audit_log=audit)
        engine = ExecutionEngine(
            broker=broker,
            risk_gateway=risk,  # type: ignore[arg-type]
            position_tracker=tracker,
            order_manager=order_manager,
            cost_engine=FakeCostEngine(),
            alert_dispatcher=FakeAlertDispatcher(),
            audit_log=audit,
        )

        report = engine.process_signals(
            [_make_order(limit_price=101.0)],
            _make_portfolio(),
        )[0]

        assert report.accepted is True
        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.SIGNAL_RECEIVED in event_types
        assert AuditEventType.RISK_CHECK_COMPLETED in event_types
        assert AuditEventType.ORDER_STATE_RECORDED in event_types
        assert AuditEventType.FILL_APPLIED in event_types


class TestRecovery:
    def test_recover_from_audit_rebuilds_internal_state(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        broker = FakeBroker(fill_price=100.0)
        risk = RiskGateway(limits=RiskLimits(max_position_pct=0.50))
        engine = ExecutionEngine(
            broker=broker,
            risk_gateway=risk,
            position_tracker=PositionTracker(),
            order_manager=OrderManager(audit_log=audit),
            cost_engine=FakeCostEngine(),
            audit_log=audit,
        )

        report = engine.process_signals(
            [_make_order(limit_price=100.0)],
            _make_portfolio(),
        )[0]
        assert report.accepted is True
        broker.set_positions(
            [
                BrokerPosition(
                    symbol="RELIANCE",
                    exchange=Exchange.NSE,
                    product_type=ProductType.CNC,
                    quantity=10,
                    avg_price=100.0,
                    last_price=100.0,
                    pnl=0.0,
                )
            ]
        )

        recovered_engine = ExecutionEngine(
            broker=broker,
            risk_gateway=RiskGateway(limits=RiskLimits(max_position_pct=0.50)),
            position_tracker=PositionTracker(),
            order_manager=OrderManager(audit_log=audit),
            cost_engine=FakeCostEngine(),
            audit_log=audit,
        )

        recovery = recovered_engine.recover_from_audit()

        assert isinstance(recovery, ExecutionRecoveryReport)
        assert recovery.recovered_orders == 1
        assert recovery.recovered_fills == 1
        assert recovery.recovered_risk_checks == 1
        assert recovery.discrepancies == ()
        restored_position = recovered_engine._position_tracker.get_position("RELIANCE")
        assert restored_position is not None
        assert restored_position.quantity == 10
        risk_report = recovered_engine._risk_gateway.get_risk_report()
        assert risk_report["daily_order_count"] == 1


# ── Risk Rejection Tests ────────────────────────────────────────────────────


class TestRiskRejection:
    def test_rejected_order_not_sent_to_broker(self) -> None:
        risk = FakeRiskGateway()
        risk.reject_symbols.add("RELIANCE")
        engine, broker, *_ = _build_engine(risk=risk)

        reports = engine.process_signals([_make_order()], _make_portfolio())

        assert len(reports) == 1
        assert reports[0].accepted is False
        assert "blocked" in reports[0].rejection_reason
        assert len(broker.placed_orders) == 0

    def test_risk_rejection_sends_alert(self) -> None:
        risk = FakeRiskGateway()
        risk.reject_symbols.add("RELIANCE")
        engine, _, _, _, _, _, alerts = _build_engine(risk=risk)

        engine.process_signals([_make_order()], _make_portfolio())

        assert len(alerts.rejection_alerts) == 1
        assert alerts.rejection_alerts[0]["order_id"] == "RELIANCE"

    def test_mixed_pass_and_reject(self) -> None:
        risk = FakeRiskGateway()
        risk.reject_symbols.add("TCS")
        engine, *_ = _build_engine(risk=risk)

        orders = [
            _make_order(symbol="RELIANCE"),
            _make_order(symbol="TCS"),
            _make_order(symbol="INFY"),
        ]
        reports = engine.process_signals(orders, _make_portfolio())

        assert reports[0].accepted is True
        assert reports[1].accepted is False
        assert reports[2].accepted is True

    def test_no_position_update_on_rejection(self) -> None:
        risk = FakeRiskGateway()
        risk.reject_symbols.add("RELIANCE")
        engine, _, _, tracker, *_ = _build_engine(risk=risk)

        engine.process_signals([_make_order()], _make_portfolio())

        assert tracker.get_position("RELIANCE") is None


# ── Broker Failure Tests ─────────────────────────────────────────────────────


class TestBrokerFailure:
    def test_broker_error_returns_rejected_report(self) -> None:
        broker = FakeBroker()
        broker.should_fail = True
        engine, *_ = _build_engine(broker=broker)

        reports = engine.process_signals([_make_order()], _make_portfolio())

        assert len(reports) == 1
        assert reports[0].accepted is False
        assert "Broker error" in reports[0].rejection_reason

    def test_broker_error_sends_outage_alert(self) -> None:
        broker = FakeBroker()
        broker.should_fail = True
        engine, _, _, _, _, _, alerts = _build_engine(broker=broker)

        engine.process_signals([_make_order()], _make_portfolio())

        assert len(alerts.outage_alerts) == 1

    def test_broker_error_no_position_update(self) -> None:
        broker = FakeBroker()
        broker.should_fail = True
        engine, _, _, tracker, *_ = _build_engine(broker=broker)

        engine.process_signals([_make_order()], _make_portfolio())

        assert tracker.get_all_positions() == []


# ── Reconciliation Tests ─────────────────────────────────────────────────────


class TestReconciliation:
    def test_reconcile_returns_discrepancies(self) -> None:
        tracker = FakePositionTracker()
        tracker.set_reconcile_result(["RELIANCE: expected 100, got 90"])
        engine, *_ = _build_engine(tracker=tracker)

        result = engine.reconcile()

        assert len(result) == 1
        assert "RELIANCE" in result[0]

    def test_reconcile_no_discrepancies(self) -> None:
        engine, *_ = _build_engine()
        result = engine.reconcile()
        assert result == []

    def test_reconcile_uses_exact_matching_for_group_aware_broker(self) -> None:
        tracker = FakePositionTracker()
        tracker.set_reconcile_result(["exact"])
        broker = FakeBroker()
        broker.supports_position_groups_result = True
        engine, _, _, _, _, _, _ = _build_engine(broker=broker, tracker=tracker)

        result = engine.reconcile()

        assert result == ["exact"]
        assert tracker.last_reconcile_mode == "exact"

    def test_reconcile_uses_aggregated_matching_for_live_broker(self) -> None:
        tracker = FakePositionTracker()
        tracker.set_reconcile_result(["exact"])
        tracker.set_aggregated_reconcile_result(["aggregated"])
        broker = FakeBroker()
        engine, _, _, _, _, _, _ = _build_engine(broker=broker, tracker=tracker)

        result = engine.reconcile()

        assert result == ["aggregated"]
        assert tracker.last_reconcile_mode == "aggregated"

    def test_reconcile_sends_alert_on_mismatch(self) -> None:
        tracker = FakePositionTracker()
        tracker.set_reconcile_result(["mismatch"])
        engine, _, _, _, _, _, alerts = _build_engine(tracker=tracker)

        engine.reconcile()

        assert len(alerts.reconciliation_alerts) == 1

    def test_reconcile_broker_failure(self) -> None:
        broker = FakeBroker()
        broker.should_fail = True
        # Override get_positions to raise

        def failing_get_positions() -> list[BrokerPosition]:
            msg = "Connection lost"
            raise RuntimeError(msg)

        broker.get_positions = failing_get_positions  # type: ignore[assignment]
        engine, _, _, _, _, _, alerts = _build_engine(broker=broker)

        result = engine.reconcile()

        assert len(result) == 1
        assert "failed" in result[0].lower()
        assert len(alerts.outage_alerts) == 1


# ── Status Tests ─────────────────────────────────────────────────────────────


class TestGetStatus:
    def test_initial_status(self) -> None:
        engine, *_ = _build_engine()
        status = engine.get_status()

        assert status["signals_processed"] == 0
        assert status["orders_filled"] == 0
        assert status["orders_rejected"] == 0
        assert status["open_positions"] == 0
        assert status["active_orders"] == 0

    def test_status_after_processing(self) -> None:
        risk = FakeRiskGateway()
        risk.reject_symbols.add("TCS")
        engine, *_ = _build_engine(risk=risk)

        orders = [_make_order(symbol="RELIANCE"), _make_order(symbol="TCS")]
        engine.process_signals(orders, _make_portfolio())

        status = engine.get_status()
        assert status["signals_processed"] == 2
        assert status["orders_filled"] == 1
        assert status["orders_rejected"] == 1
        assert status["open_positions"] == 1


# ── Edge Cases ───────────────────────────────────────────────────────────────


class TestEdgeCases:
    def test_empty_signals_list(self) -> None:
        engine, *_ = _build_engine()
        reports = engine.process_signals([], _make_portfolio())
        assert reports == []

    def test_no_alert_dispatcher(self) -> None:
        """Engine works without an alert dispatcher."""
        b = FakeBroker()
        r = FakeRiskGateway()
        t = FakePositionTracker()
        o = FakeOrderManager()
        c = FakeCostEngine()
        engine = ExecutionEngine(
            broker=b, risk_gateway=r, position_tracker=t,
            order_manager=o, cost_engine=c, alert_dispatcher=None,
        )
        reports = engine.process_signals([_make_order()], _make_portfolio())
        assert len(reports) == 1
        assert reports[0].accepted is True

    def test_cost_engine_failure_rejects_and_skips_position_update(self) -> None:
        """A cost computation failure should reject the order and skip tracking."""
        costs = FakeCostEngine()
        costs.should_fail = True
        engine, _, _, tracker, order_mgr, *_ = _build_engine(costs=costs)

        reports = engine.process_signals([_make_order()], _make_portfolio())

        assert reports[0].accepted is False
        assert "Cost computation failed" in reports[0].rejection_reason
        assert reports[0].cost is None
        assert tracker.get_position("RELIANCE") is None
        rejected = order_mgr.get_orders_by_status(OrderStatus.REJECTED)
        assert len(rejected) == 1

    def test_sell_order_fills(self) -> None:
        engine, _, _, tracker, *_ = _build_engine()
        order = _make_order(side=Side.SELL, symbol="INFY", limit_price=1800.0)
        reports = engine.process_signals([order], _make_portfolio())

        assert reports[0].accepted is True
        pos = tracker.get_position("INFY")
        assert pos is not None

    def test_market_order_uses_broker_price(self) -> None:
        broker = FakeBroker(fill_price=2600.0)
        engine, *_ = _build_engine(broker=broker)
        order = _make_order(limit_price=None)
        reports = engine.process_signals([order], _make_portfolio())

        assert reports[0].fill_price == 2600.0

    def test_partial_fill_updates_position_with_filled_quantity(self) -> None:
        broker = FakeBroker(fill_price=2600.0)
        broker.available_quantity = 4
        engine, _, _, tracker, *_ = _build_engine(broker=broker)
        order = _make_order(limit_price=None)

        reports = engine.process_signals([order], _make_portfolio())

        assert reports[0].accepted is True
        assert reports[0].fill_price == 2600.0
        assert reports[0].fill_quantity == 4
        pos = tracker.get_position("RELIANCE")
        assert pos is not None
        assert pos.quantity == 4

    def test_broker_rejection_returns_rejected_report(self) -> None:
        broker = FakeBroker()
        broker.reject_reason = "Paper liquidity unavailable"
        engine, _, _, tracker, order_mgr, _, alerts = _build_engine(broker=broker)

        reports = engine.process_signals([_make_order()], _make_portfolio())

        assert reports[0].accepted is False
        assert "Paper liquidity unavailable" in reports[0].rejection_reason
        assert tracker.get_position("RELIANCE") is None
        rejected = order_mgr.get_orders_by_status(OrderStatus.REJECTED)
        assert len(rejected) == 1
        assert len(alerts.rejection_alerts) == 1
