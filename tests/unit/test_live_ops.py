# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-16 Live Trading Ops."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

from light.core.errors import BrokerError, ExecutionError
from light.core.types import (
    BrokerOrder,
    BrokerPosition,
    OrderStatus,
    OrderType,
    Side,
)
from light.execution.engine import ExecutionRecoveryReport
from light.execution.live_ops import (
    FillCalibrator,
    GateCheckStatus,
    GTTManager,
    LiveSessionState,
    LiveTradingSession,
    PaperToLiveGate,
    SessionRecoveryResult,
    StaleQuoteDetector,
)
from light.observability.audit import AuditEventType, DurableAuditLog

if TYPE_CHECKING:
    from pathlib import Path

# ── Fake Broker ──────────────────────────────────────────────────────────────


class FakeBroker:
    """Minimal broker for live-ops testing."""

    def __init__(self) -> None:
        self.orders_placed: list[BrokerOrder] = []
        self.cancelled: list[str] = []
        self.positions: list[BrokerPosition] = []
        self.fail_place: bool = False
        self.fail_cancel: bool = False
        self.order_statuses: dict[str, BrokerOrder] = {}

    def connect(self, credentials: dict[str, str]) -> bool:
        return True

    def supports_position_groups(self) -> bool:
        return False

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        if self.fail_place:
            raise BrokerError("Broker down")
        if order.broker_order_id is None:
            order.broker_order_id = f"BRK-{len(self.orders_placed) + 1:06d}"
        self.orders_placed.append(order)
        if order.order_type in {OrderType.SL, OrderType.SL_M}:
            order.status = OrderStatus.PLACED
        else:
            order.status = OrderStatus.FILLED
            order.filled_quantity = order.quantity
            order.avg_fill_price = 100.0
        self.order_statuses[order.broker_order_id] = order
        return order

    def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        if self.fail_cancel:
            raise BrokerError("Cancel failed")
        self.cancelled.append(broker_order_id)
        result = BrokerOrder()
        result.broker_order_id = broker_order_id
        result.status = OrderStatus.CANCELLED
        self.order_statuses[broker_order_id] = result
        return result

    def get_positions(self) -> list[BrokerPosition]:
        return self.positions

    def get_order_status(self, broker_order_id: str) -> BrokerOrder:
        return self.order_statuses.get(
            broker_order_id,
            BrokerOrder(broker_order_id=broker_order_id),
        )

    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]:
        return {"ltp": 100.0}

    def subscribe_quotes(
        self, symbols: list[str], callback: Any,
    ) -> None:
        pass

    def disconnect(self) -> None:
        pass


# ── Fake Execution Engine ────────────────────────────────────────────────────


class FakeExecutionEngine:
    """Minimal engine stub for session tests."""

    def __init__(self) -> None:
        self.reconcile_result: list[str] = []
        self.recovery_result = ExecutionRecoveryReport(
            recovered_orders=0,
            recovered_fills=0,
            recovered_risk_checks=0,
            discrepancies=(),
        )

    def reconcile(self) -> list[str]:
        return self.reconcile_result

    def recover_from_audit(
        self,
        audit_log: DurableAuditLog | None = None,
        *,
        trading_dates: list[object] | None = None,
        reconcile_with_broker: bool = True,
    ) -> ExecutionRecoveryReport:
        return self.recovery_result


# ── Fake Kill Switch ────────────────────────────────────────────────────────


class FakeKillSwitch:
    """Minimal kill switch stub."""

    def __init__(self) -> None:
        self.active = False
        self.triggered = False
        self.trigger_reason = ""

    def is_active(self) -> bool:
        return self.active

    def trigger(self, reason: str, initiated_by: str = "system") -> None:
        self.active = True
        self.triggered = True
        self.trigger_reason = reason


# ── Fake Alert Dispatcher ───────────────────────────────────────────────────


class FakeAlertDispatcher:
    """Captures alert messages using real AlertDispatcher API."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def on_broker_outage(self, error: str) -> bool:
        self.calls.append(("broker_outage", error))
        return True

    def on_reconciliation_mismatch(
        self, expected: Any, actual: Any,
    ) -> bool:
        self.calls.append(("recon_mismatch", actual))
        return True


# ═══════════════════════════════════════════════════════════════════════════
# Tests: StaleQuoteDetector
# ═══════════════════════════════════════════════════════════════════════════


class TestStaleQuoteDetector:
    def test_missing_symbol_is_stale(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=60.0)
        assert d.is_stale("RELIANCE") is True

    def test_fresh_quote_not_stale(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=60.0)
        d.update("RELIANCE", 2500.0)
        assert d.is_stale("RELIANCE") is False

    def test_expired_quote_is_stale(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=0.01)
        d.update("TCS", 3400.0)
        time.sleep(0.02)
        assert d.is_stale("TCS") is True

    def test_stale_symbols_returns_expired_only(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=0.01)
        d.update("A", 100.0)
        time.sleep(0.02)
        d.update("B", 200.0)
        stale = d.stale_symbols()
        assert "A" in stale
        assert "B" not in stale

    def test_get_quote_returns_snapshot(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=60.0)
        d.update("INFY", 1800.0)
        snap = d.get_quote("INFY")
        assert snap is not None
        assert snap.price == 1800.0

    def test_get_quote_missing_returns_none(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=60.0)
        assert d.get_quote("XYZ") is None

    def test_clear_removes_all(self) -> None:
        d = StaleQuoteDetector(max_age_seconds=60.0)
        d.update("A", 100.0)
        d.clear()
        assert d.get_quote("A") is None

    def test_invalid_max_age_raises(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            StaleQuoteDetector(max_age_seconds=0)


# ═══════════════════════════════════════════════════════════════════════════
# Tests: GTTManager
# ═══════════════════════════════════════════════════════════════════════════


class TestGTTManager:
    def test_create_stop_loss(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        gtt = mgr.create_stop_loss("RELIANCE", 2300.0, 10)
        assert gtt.symbol == "RELIANCE"
        assert gtt.trigger_price == 2300.0
        assert gtt.sell_quantity == 10
        assert gtt.broker_order_id is not None
        assert gtt.status == "ACTIVE"
        assert len(broker.orders_placed) == 1
        placed = broker.orders_placed[0]
        assert placed.side == Side.SELL
        assert placed.trigger_price == 2300.0

    def test_create_with_limit(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        gtt = mgr.create_stop_loss(
            "TCS", 3200.0, 5, limit_price=3190.0,
        )
        assert gtt.order_type == OrderType.LIMIT
        assert gtt.limit_price == 3190.0

    def test_cancel(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        gtt = mgr.create_stop_loss("INFY", 1700.0, 20)
        mgr.cancel(gtt.gtt_id)
        assert len(mgr.get_active()) == 0
        assert mgr.get(gtt.gtt_id).status == "CANCELLED"
        assert gtt.broker_order_id in broker.cancelled

    def test_cancel_nonexistent_raises(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        with pytest.raises(ExecutionError, match="not found"):
            mgr.cancel("GTT-999999")

    def test_get_by_symbol(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        mgr.create_stop_loss("RELIANCE", 2300.0, 10)
        mgr.create_stop_loss("TCS", 3200.0, 5)
        mgr.create_stop_loss("RELIANCE", 2200.0, 5)
        assert len(mgr.get_by_symbol("RELIANCE")) == 2

    def test_persist_and_load(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr1 = GTTManager(broker, state_dir=tmp_path / "gtt")
        mgr1.create_stop_loss("RELIANCE", 2300.0, 10)
        mgr1.create_stop_loss("TCS", 3200.0, 5)

        mgr2 = GTTManager(broker, state_dir=tmp_path / "gtt")
        loaded = mgr2.load_state()
        assert loaded == 2
        assert len(mgr2.get_active()) == 2
        next_gtt = mgr2.create_stop_loss("INFY", 1700.0, 1)
        assert next_gtt.gtt_id == "GTT-000003"

    def test_broker_failure_propagates(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        broker.fail_place = True
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        with pytest.raises(BrokerError):
            mgr.create_stop_loss("RELIANCE", 2300.0, 10)

    def test_load_empty_returns_zero(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        assert mgr.load_state() == 0

    def test_cancel_legacy_order_without_broker_id_raises(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        state_dir = tmp_path / "gtt"
        state_dir.mkdir(parents=True)
        (state_dir / "gtt_state.json").write_text(
            '[{"gtt_id":"GTT-000001","symbol":"RELIANCE","exchange":"NSE",'
            '"trigger_price":2300.0,"sell_quantity":10,"status":"ACTIVE"}]'
        )
        mgr = GTTManager(broker, state_dir=state_dir)
        assert mgr.load_state() == 1
        with pytest.raises(ExecutionError, match="manual broker reconciliation"):
            mgr.cancel("GTT-000001")

    def test_reconcile_with_broker_refreshes_status(self, tmp_path: Path) -> None:
        broker = FakeBroker()
        mgr = GTTManager(broker, state_dir=tmp_path / "gtt")
        gtt = mgr.create_stop_loss("RELIANCE", 2300.0, 10)
        refreshed = BrokerOrder(
            broker_order_id=gtt.broker_order_id,
            status=OrderStatus.CANCELLED,
        )
        assert gtt.broker_order_id is not None
        broker.order_statuses[gtt.broker_order_id] = refreshed

        discrepancies = mgr.reconcile_with_broker()

        assert discrepancies == []
        assert mgr.get(gtt.gtt_id).status == "CANCELLED"


# ═══════════════════════════════════════════════════════════════════════════
# Tests: FillCalibrator
# ═══════════════════════════════════════════════════════════════════════════


class TestFillCalibrator:
    def test_record_single_fill(self) -> None:
        cal = FillCalibrator()
        entry = cal.record(
            "RELIANCE", Side.BUY,
            expected_price=2500.0, actual_price=2502.5,
            expected_cost=25.0, actual_cost=26.0,
        )
        assert entry.slippage_bps == pytest.approx(10.0)
        assert entry.cost_deviation_pct == pytest.approx(4.0)

    def test_avg_slippage_empty(self) -> None:
        cal = FillCalibrator()
        assert cal.avg_slippage_bps() == 0.0

    def test_avg_cost_deviation_empty(self) -> None:
        cal = FillCalibrator()
        assert cal.avg_cost_deviation_pct() == 0.0

    def test_within_tolerance_good(self) -> None:
        cal = FillCalibrator()
        cal.record(
            "A", Side.BUY, 100.0, 100.1, 10.0, 10.5,
        )
        assert cal.within_tolerance() is True

    def test_within_tolerance_bad_slippage(self) -> None:
        cal = FillCalibrator()
        # 1% slippage = 100 bps > 50 bps threshold
        cal.record(
            "A", Side.BUY, 100.0, 101.0, 10.0, 10.0,
        )
        assert cal.within_tolerance(max_slippage_bps=50.0) is False

    def test_within_tolerance_bad_cost(self) -> None:
        cal = FillCalibrator()
        cal.record(
            "A", Side.BUY, 100.0, 100.0, 10.0, 15.0,
        )
        # 50% cost deviation > 30% threshold
        assert cal.within_tolerance(max_cost_dev_pct=30.0) is False

    def test_entries_returns_copy(self) -> None:
        cal = FillCalibrator()
        cal.record("A", Side.BUY, 100.0, 100.0, 10.0, 10.0)
        entries = cal.entries
        entries.clear()
        assert len(cal.entries) == 1

    def test_zero_expected_price(self) -> None:
        cal = FillCalibrator()
        entry = cal.record(
            "A", Side.BUY, 0.0, 100.0, 0.0, 10.0,
        )
        assert entry.slippage_bps == 0.0
        assert entry.cost_deviation_pct == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Tests: PaperToLiveGate
# ═══════════════════════════════════════════════════════════════════════════


class TestPaperToLiveGate:
    def _all_pass_kwargs(self) -> dict[str, Any]:
        return {
            "capital": 1_000_000.0,
            "paper_days": 45,
            "paper_sharpe": 1.2,
            "paper_max_dd": 0.08,
            "walk_forward_passed": True,
            "kill_switch_tested": True,
            "reconciliation_clean_days": 45,
        }

    def test_all_pass(self) -> None:
        gate = PaperToLiveGate()
        report = gate.evaluate(**self._all_pass_kwargs())
        assert report.overall_pass is True
        assert all(
            c.status == GateCheckStatus.PASS for c in report.checks
        )

    def test_insufficient_capital_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["capital"] = 100_000.0
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False
        cap_check = next(
            c for c in report.checks if c.name == "minimum_capital"
        )
        assert cap_check.status == GateCheckStatus.FAIL

    def test_insufficient_paper_days_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["paper_days"] = 10
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False

    def test_negative_sharpe_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["paper_sharpe"] = -0.5
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False

    def test_excessive_drawdown_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["paper_max_dd"] = 0.35
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False

    def test_walk_forward_not_passed_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["walk_forward_passed"] = False
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False

    def test_kill_switch_not_tested_fails(self) -> None:
        gate = PaperToLiveGate()
        kwargs = self._all_pass_kwargs()
        kwargs["kill_switch_tested"] = False
        report = gate.evaluate(**kwargs)
        assert report.overall_pass is False

    def test_report_has_7_checks(self) -> None:
        gate = PaperToLiveGate()
        report = gate.evaluate(**self._all_pass_kwargs())
        assert len(report.checks) == 7


# ═══════════════════════════════════════════════════════════════════════════
# Tests: LiveTradingSession
# ═══════════════════════════════════════════════════════════════════════════


class TestLiveTradingSession:
    def _make_session(
        self,
        tmp_path: Path,
        *,
        engine: FakeExecutionEngine | None = None,
        kill_switch: FakeKillSwitch | None = None,
        alerts: FakeAlertDispatcher | None = None,
        audit_log: DurableAuditLog | None = None,
    ) -> LiveTradingSession:
        broker = FakeBroker()
        eng = engine or FakeExecutionEngine()
        ks = kill_switch or FakeKillSwitch()
        gtt = GTTManager(broker, state_dir=tmp_path / "gtt", audit_log=audit_log)
        stale = StaleQuoteDetector(max_age_seconds=60.0, audit_log=audit_log)
        cal = FillCalibrator()
        return LiveTradingSession(
            execution_engine=eng,  # type: ignore[arg-type]
            kill_switch=ks,  # type: ignore[arg-type]
            gtt_manager=gtt,
            stale_detector=stale,
            fill_calibrator=cal,
            alert_dispatcher=alerts,  # type: ignore[arg-type]
            recon_interval_minutes=0.0001,
            state_dir=tmp_path / "live",
            audit_log=audit_log,
        )

    def test_start_sets_running(self, tmp_path: Path) -> None:
        session = self._make_session(tmp_path)
        session.start()
        assert session.state == LiveSessionState.RUNNING

    def test_start_with_active_kill_switch_raises(
        self, tmp_path: Path,
    ) -> None:
        ks = FakeKillSwitch()
        ks.active = True
        session = self._make_session(tmp_path, kill_switch=ks)
        with pytest.raises(ExecutionError, match="kill switch"):
            session.start()

    def test_pause_and_resume(self, tmp_path: Path) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session.pause("test")
        assert session.state == LiveSessionState.PAUSED
        session.resume()
        state_after = session.state
        assert state_after == LiveSessionState.RUNNING  # type: ignore[comparison-overlap]

    def test_resume_from_non_paused_raises(self, tmp_path: Path) -> None:
        session = self._make_session(tmp_path)
        session.start()
        with pytest.raises(ExecutionError, match="Cannot resume"):
            session.resume()

    def test_halt_triggers_kill_switch(self, tmp_path: Path) -> None:
        ks = FakeKillSwitch()
        session = self._make_session(tmp_path, kill_switch=ks)
        session.start()
        session.halt("emergency")
        assert ks.triggered is True
        assert session.state == LiveSessionState.KILLED

    def test_pre_trade_blocks_when_killed(self, tmp_path: Path) -> None:
        ks = FakeKillSwitch()
        ks.active = True
        session = self._make_session(tmp_path, kill_switch=ks)
        assert session.pre_trade_check(["RELIANCE"]) is False

    def test_pre_trade_blocks_when_not_running(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        # State is IDLE (not started)
        assert session.pre_trade_check(["RELIANCE"]) is False

    def test_pre_trade_blocks_on_stale_quotes(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        session.start()
        # Don't update any quotes — they'll be stale (missing)
        result = session.pre_trade_check(["RELIANCE"])
        assert result is False
        assert session.state == LiveSessionState.PAUSED

    def test_pre_trade_passes_with_fresh_quotes(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session._stale.update("RELIANCE", 2500.0)
        assert session.pre_trade_check(["RELIANCE"]) is True

    def test_reconciliation(self, tmp_path: Path) -> None:
        engine = FakeExecutionEngine()
        engine.reconcile_result = []
        session = self._make_session(tmp_path, engine=engine)
        session.start()
        result = session.force_reconcile()
        assert result.clean is True
        assert len(session.recon_history) == 1

    def test_reconciliation_with_discrepancies(
        self, tmp_path: Path,
    ) -> None:
        engine = FakeExecutionEngine()
        engine.reconcile_result = ["RELIANCE: qty mismatch"]
        alerts = FakeAlertDispatcher()
        session = self._make_session(
            tmp_path, engine=engine, alerts=alerts,
        )
        session.start()
        result = session.force_reconcile()
        assert result.clean is False
        assert len(alerts.calls) == 1
        assert session.state == LiveSessionState.PAUSED

    def test_reconciliation_can_skip_auto_pause(self, tmp_path: Path) -> None:
        engine = FakeExecutionEngine()
        engine.reconcile_result = ["RELIANCE: qty mismatch"]
        session = self._make_session(tmp_path, engine=engine)
        session.start()

        result = session.force_reconcile(auto_pause_on_mismatch=False)

        assert result.clean is False
        assert session.state == LiveSessionState.RUNNING

    def test_consecutive_loss_tracking(self, tmp_path: Path) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session._stale.update("A", 100.0)
        session.record_trade_result(-100.0)
        session.record_trade_result(-50.0)
        assert session.consecutive_losses == 2
        # 3rd loss triggers pause
        session.record_trade_result(-25.0)
        assert session.state == LiveSessionState.PAUSED
        assert session.consecutive_losses == 3

    def test_win_resets_consecutive_losses(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session.record_trade_result(-100.0)
        session.record_trade_result(-50.0)
        session.record_trade_result(200.0)  # win resets
        assert session.consecutive_losses == 0

    def test_record_fill_calibration_pauses_on_drift(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        session = self._make_session(tmp_path, audit_log=audit)
        session.start()

        entry = session.record_fill_calibration(
            symbol="RELIANCE",
            side=Side.BUY,
            expected_price=100.0,
            actual_price=102.0,
            expected_cost=10.0,
            actual_cost=20.0,
        )

        assert entry.slippage_bps == pytest.approx(200.0)
        assert session.state == LiveSessionState.PAUSED
        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.FILL_CALIBRATION_RECORDED in event_types

    def test_save_and_load_state(self, tmp_path: Path) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session.record_trade_result(-100.0)
        session.record_trade_result(-50.0)
        path = session.save_state()
        assert path.exists()

        session2 = self._make_session(tmp_path)
        loaded = session2.load_state()
        assert loaded is True
        assert session2.consecutive_losses == 2

    def test_load_missing_state_returns_false(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        assert session.load_state() is False

    def test_maybe_reconcile_skips_if_recent(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        session.start()
        # Set a large interval so it won't trigger
        session._recon_interval = 999999.0
        session._last_recon_time = time.monotonic()
        assert session.maybe_reconcile() is None

    def test_maybe_reconcile_runs_if_due(
        self, tmp_path: Path,
    ) -> None:
        session = self._make_session(tmp_path)
        session.start()
        session._recon_interval = 0.0  # always due
        session._last_recon_time = 0.0
        result = session.maybe_reconcile()
        assert result is not None
        assert result.clean is True

    def test_quote_updates_are_logged_durably(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        detector = StaleQuoteDetector(max_age_seconds=60.0, audit_log=audit)

        detector.update("RELIANCE", 2500.0)

        events = audit.read_events()
        assert len(events) == 1
        assert events[0].event_type is AuditEventType.QUOTE_UPDATED
        assert events[0].payload["symbol"] == "RELIANCE"

    def test_session_state_changes_and_snapshots_are_logged(
        self, tmp_path: Path,
    ) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        session = self._make_session(tmp_path, audit_log=audit)

        session.start()
        session.pause("manual")
        session.save_state()

        event_types = [event.event_type for event in audit.read_events()]
        assert AuditEventType.SESSION_STATE_CHANGED in event_types
        assert AuditEventType.SESSION_SNAPSHOT in event_types

    def test_recover_from_audit_pauses_on_discrepancy(self, tmp_path: Path) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        engine = FakeExecutionEngine()
        engine.recovery_result = ExecutionRecoveryReport(
            recovered_orders=1,
            recovered_fills=1,
            recovered_risk_checks=1,
            discrepancies=("RELIANCE mismatch",),
        )
        session = self._make_session(tmp_path, engine=engine, audit_log=audit)
        session.start()
        session.save_state()

        recovered = self._make_session(
            tmp_path,
            engine=engine,
            audit_log=audit,
        ).recover_from_audit()

        assert isinstance(recovered, SessionRecoveryResult)
        assert recovered.recovered_state == LiveSessionState.PAUSED
        assert recovered.resumable is False
        assert recovered.discrepancies == ("RELIANCE mismatch",)

    def test_recover_from_audit_requires_explicit_resume_after_clean_replay(
        self, tmp_path: Path,
    ) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        engine = FakeExecutionEngine()
        session = self._make_session(tmp_path, engine=engine, audit_log=audit)
        session.start()
        session.save_state()

        recovered = self._make_session(
            tmp_path,
            engine=engine,
            audit_log=audit,
        ).recover_from_audit()

        assert recovered.recovered_state == LiveSessionState.PAUSED
        assert recovered.resumable is True
