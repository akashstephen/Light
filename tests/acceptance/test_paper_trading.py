# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Gate 3: Paper trading integration — full pipeline end-to-end."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from light.core.types import (
    Exchange,
    OptionContract,
    OptionType,
    Order,
    OrderType,
    PortfolioState,
    Position,
    Side,
)
from light.costs.engine import CostEngine
from light.execution.engine import ExecutionEngine
from light.execution.order_manager import OrderManager
from light.execution.paper_broker import PaperBroker
from light.execution.position_tracker import PositionTracker
from light.execution.risk_gateway import RiskGateway, RiskLimits
from light.observability.audit import DurableAuditLog
from light.safety.kill_switch import KillSwitch

if TYPE_CHECKING:
    from pathlib import Path


# ── Helpers ────────────────────────────────────────────────────────────────


def _portfolio(
    cash: float = 1_000_000.0,
    positions: tuple[Position, ...] = (),
) -> PortfolioState:
    """Build a PortfolioState with sensible defaults."""
    return PortfolioState(cash=cash, positions=positions)


def _pipeline(
    limits: RiskLimits | None = None,
    audit_log: DurableAuditLog | None = None,
) -> tuple[
    ExecutionEngine,
    PaperBroker,
    PositionTracker,
    OrderManager,
    RiskGateway,
]:
    """Wire up the full pipeline with real components."""
    broker = PaperBroker()
    broker.connect({})
    risk_gw = RiskGateway(limits=limits)
    tracker = PositionTracker()
    om = OrderManager(audit_log=audit_log)
    cost = CostEngine()
    engine = ExecutionEngine(
        broker=broker,
        risk_gateway=risk_gw,
        position_tracker=tracker,
        order_manager=om,
        cost_engine=cost,
        alert_dispatcher=None,
        audit_log=audit_log,
    )
    return engine, broker, tracker, om, risk_gw


# ── Tests ──────────────────────────────────────────────────────────────────


class TestPaperTradingPipeline:
    """End-to-end paper trading tests using real (non-mock) components."""

    # 1 ── Happy path single trade ──────────────────────────────────

    def test_happy_path_single_buy(self) -> None:
        """BUY → filled → position → costs → recon clean."""
        engine, _, tracker, _, _ = _pipeline()
        port = _portfolio()

        signal = Order(
            symbol="RELIANCE",
            side=Side.BUY,
            quantity=100,
            order_type=OrderType.MARKET,
            limit_price=150.0,
            reason="momentum_entry",
            strategy_id="test",
        )

        reports = engine.process_signals(
            signals=[signal], portfolio=port,
        )

        assert len(reports) == 1
        r = reports[0]
        assert r.accepted is True
        assert r.fill_price == 150.0
        assert r.fill_quantity == 100
        assert r.cost is not None
        assert r.cost.total > 0

        pos = tracker.get_position("RELIANCE")
        assert pos is not None
        assert pos.quantity == 100
        assert pos.avg_price == 150.0

        assert engine.reconcile() == []

    # 2 ── Multi-signal batch ───────────────────────────────────────

    def test_multi_signal_batch(self) -> None:
        """Three signals → all filled → all positions tracked."""
        engine, _, tracker, _, _ = _pipeline()
        port = _portfolio()

        signals = [
            Order(
                symbol="RELIANCE",
                side=Side.BUY,
                quantity=50,
                limit_price=200.0,
            ),
            Order(
                symbol="TCS",
                side=Side.BUY,
                quantity=30,
                limit_price=350.0,
            ),
            Order(
                symbol="INFY",
                side=Side.BUY,
                quantity=80,
                limit_price=120.0,
            ),
        ]

        reports = engine.process_signals(
            signals=signals, portfolio=port,
        )

        assert len(reports) == 3
        assert all(r.accepted for r in reports)
        assert all(r.fill_price is not None for r in reports)
        assert all(r.cost is not None for r in reports)

        assert len(tracker.get_all_positions()) == 3
        for sym in ("RELIANCE", "TCS", "INFY"):
            assert tracker.get_position(sym) is not None

    # 3 ── Risk rejection ───────────────────────────────────────────

    def test_risk_rejection_blocks_oversized_order(self) -> None:
        """Order exceeding max_order_value → rejected."""
        limits = RiskLimits(max_order_value=1_000.0)
        engine, _, tracker, _, _ = _pipeline(limits=limits)
        port = _portfolio()

        signal = Order(
            symbol="HDFCBANK",
            side=Side.BUY,
            quantity=100,
            limit_price=150.0,
        )

        reports = engine.process_signals(
            signals=[signal], portfolio=port,
        )

        assert reports[0].accepted is False
        reason = reports[0].rejection_reason.lower()
        assert "exceeds max" in reason
        assert tracker.get_position("HDFCBANK") is None

    # 4 ── Round-trip trade ─────────────────────────────────────────

    def test_round_trip_flat_position_with_costs(self) -> None:
        """BUY then SELL → flat position, costs on both legs."""
        engine, _, tracker, _, _ = _pipeline()
        port = _portfolio()

        buy = Order(
            symbol="SBIN",
            side=Side.BUY,
            quantity=200,
            limit_price=500.0,
        )
        buy_reps = engine.process_signals(
            signals=[buy], portfolio=port,
        )
        assert buy_reps[0].accepted
        buy_cost = buy_reps[0].cost
        assert buy_cost is not None

        pos = tracker.get_position("SBIN")
        assert pos is not None
        port_after = _portfolio(
            cash=port.cash - 200 * 500.0 - buy_cost.total,
            positions=(pos,),
        )

        sell = Order(
            symbol="SBIN",
            side=Side.SELL,
            quantity=200,
            limit_price=500.0,
        )
        sell_reps = engine.process_signals(
            signals=[sell], portfolio=port_after,
        )
        assert sell_reps[0].accepted
        sell_cost = sell_reps[0].cost
        assert sell_cost is not None

        flat = tracker.get_position("SBIN")
        assert flat is None or flat.quantity == 0

        assert buy_cost.total > 0
        assert sell_cost.total > 0

    # 5 ── Kill switch ──────────────────────────────────────────────

    def test_kill_switch_flattens_positions(
        self, tmp_path: Path,
    ) -> None:
        """Kill switch → all broker positions closed."""
        engine, broker, _, _, _ = _pipeline()
        port = _portfolio()

        signals = [
            Order(
                symbol="RELIANCE",
                side=Side.BUY,
                quantity=100,
                limit_price=200.0,
            ),
            Order(
                symbol="TCS",
                side=Side.BUY,
                quantity=50,
                limit_price=300.0,
            ),
        ]
        engine.process_signals(signals=signals, portfolio=port)
        assert len(broker.get_positions()) == 2

        ks = KillSwitch(broker=broker, state_dir=tmp_path, override_secret="test-secret")
        result = ks.trigger(
            reason="test_emergency", initiated_by="test",
        )

        assert result.status == "ACTIVATED"
        assert result.positions_closed == 2
        assert ks.is_active()
        assert len(broker.get_positions()) == 0

    # 6 ── Reconciliation clean ─────────────────────────────────────

    def test_reconciliation_clean_after_trades(self) -> None:
        """Internal positions match broker after fills."""
        engine, _, _, _, _ = _pipeline()
        port = _portfolio()

        signals = [
            Order(
                symbol="RELIANCE",
                side=Side.BUY,
                quantity=40,
                limit_price=250.0,
            ),
            Order(
                symbol="INFY",
                side=Side.BUY,
                quantity=60,
                limit_price=180.0,
            ),
        ]
        engine.process_signals(signals=signals, portfolio=port)

        discrepancies = engine.reconcile()
        assert discrepancies == [], (
            f"Unexpected discrepancies: {discrepancies}"
        )

    # 7 ── Portfolio accounting identity ────────────────────────────

    def test_portfolio_accounting_identity(self) -> None:
        """cash + position_value = initial_equity - total_costs."""
        engine, _, tracker, _, _ = _pipeline()
        initial_cash = 1_000_000.0
        port = _portfolio(cash=initial_cash)
        total_costs = 0.0
        cash = initial_cash

        signals = [
            Order(
                symbol="RELIANCE",
                side=Side.BUY,
                quantity=50,
                limit_price=200.0,
            ),
            Order(
                symbol="TCS",
                side=Side.BUY,
                quantity=30,
                limit_price=350.0,
            ),
        ]

        for sig in signals:
            reports = engine.process_signals(
                signals=[sig], portfolio=port,
            )
            r = reports[0]
            assert r.accepted
            assert r.cost is not None
            assert r.fill_price is not None
            assert r.fill_quantity is not None

            fill_val = r.fill_quantity * r.fill_price
            cash -= fill_val + r.cost.total
            total_costs += r.cost.total

            prices = {
                p.symbol: p.avg_price
                for p in tracker.get_all_positions()
            }
            pos_val = tracker.get_portfolio_value(prices)
            equity = cash + pos_val
            expected = initial_cash - total_costs

            assert abs(equity - expected) < 0.01, (
                f"Identity violated: "
                f"{equity:.2f} != {expected:.2f}"
            )

            positions = tuple(tracker.get_all_positions())
            port = _portfolio(cash=cash, positions=positions)

    # 8 ── Blocked symbol rejection ─────────────────────────────────

    def test_blocked_symbol_rejected(self) -> None:
        """Blocked symbol → rejected by risk gateway."""
        engine, _, tracker, _, risk_gw = _pipeline()
        risk_gw.add_blocked_symbol("BLOCKED")
        port = _portfolio()

        signal = Order(
            symbol="BLOCKED",
            side=Side.BUY,
            quantity=10,
            limit_price=100.0,
        )

        reports = engine.process_signals(
            signals=[signal], portfolio=port,
        )

        assert reports[0].accepted is False
        reason = reports[0].rejection_reason.lower()
        assert "block" in reason
        assert tracker.get_position("BLOCKED") is None

    # 9 ── Engine status tracking ───────────────────────────────────

    def test_engine_status_tracks_counts(self) -> None:
        """Engine status reflects fill/reject counts."""
        limits = RiskLimits(max_order_value=5_000.0)
        engine, _, _, _, _ = _pipeline(limits=limits)
        port = _portfolio()

        signals = [
            Order(
                symbol="RELIANCE",
                side=Side.BUY,
                quantity=10,
                limit_price=100.0,
            ),
            Order(
                symbol="TCS",
                side=Side.BUY,
                quantity=10,
                limit_price=100.0,
            ),
            Order(
                symbol="INFY",
                side=Side.BUY,
                quantity=100,
                limit_price=200.0,
            ),
        ]
        engine.process_signals(signals=signals, portfolio=port)

        status = engine.get_status()
        assert status["signals_processed"] == 3
        assert status["orders_filled"] == 2
        assert status["orders_rejected"] == 1
        assert status["open_positions"] == 2

    def test_market_order_without_price_reference_is_rejected(self) -> None:
        """Unpriced market orders should fail fast before paper execution."""
        engine, _, tracker, _, _ = _pipeline()
        port = _portfolio()

        signal = Order(
            symbol="RELIANCE",
            side=Side.BUY,
            quantity=100,
            order_type=OrderType.MARKET,
            limit_price=None,
        )

        reports = engine.process_signals(signals=[signal], portfolio=port)

        assert reports[0].accepted is False
        assert "no price reference" in reports[0].rejection_reason.lower()
        assert tracker.get_position("RELIANCE") is None

    def test_partial_fill_uses_quote_and_tracks_filled_quantity(self) -> None:
        """Paper fills can be quote-driven and partial when liquidity is capped."""
        engine, broker, tracker, _, _ = _pipeline()
        broker.set_quote(
            "RELIANCE",
            Exchange.NSE,
            last=150.0,
            bid=149.5,
            ask=150.5,
        )
        broker.set_available_quantity("RELIANCE", Exchange.NSE, 40)
        port = _portfolio()

        signal = Order(
            symbol="RELIANCE",
            side=Side.BUY,
            quantity=100,
            order_type=OrderType.MARKET,
            limit_price=None,
            strategy_id="test",
        )

        reports = engine.process_signals(signals=[signal], portfolio=port)

        assert reports[0].accepted is True
        assert reports[0].fill_quantity == 40
        assert reports[0].fill_price == 150.5
        assert reports[0].cost is not None

        pos = tracker.get_position("RELIANCE")
        assert pos is not None
        assert pos.quantity == 40
        assert pos.avg_price == 150.5

    def test_grouped_option_call_spread_round_trips_in_paper_pipeline(self) -> None:
        """A real grouped call spread should preserve contract/group identity."""
        engine, broker, tracker, _, _ = _pipeline()
        expiry = date(2025, 2, 27)
        long_call = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        short_call = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23100.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=long_call,
            last=100.0,
            bid=99.0,
            ask=101.0,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=short_call,
            last=80.0,
            bid=79.0,
            ask=81.0,
        )

        reports = engine.process_signals(
            signals=[
                Order(
                    symbol="NIFTY",
                    side=Side.BUY,
                    quantity=25,
                    order_type=OrderType.MARKET,
                    option_contract=long_call,
                    position_group_id="call-spread-1",
                    strategy_id="spread",
                ),
                Order(
                    symbol="NIFTY",
                    side=Side.SELL,
                    quantity=25,
                    order_type=OrderType.MARKET,
                    option_contract=short_call,
                    position_group_id="call-spread-1",
                    strategy_id="spread",
                ),
            ],
            portfolio=_portfolio(),
        )

        assert [report.accepted for report in reports] == [True, True]

        long_position = tracker.get_position("NIFTY", long_call, "call-spread-1")
        short_position = tracker.get_position("NIFTY", short_call, "call-spread-1")
        assert long_position is not None
        assert long_position.quantity == 25
        assert short_position is not None
        assert short_position.quantity == -25

        broker_positions = broker.get_positions()
        assert sorted(
            (position.instrument_key, position.position_group_id, position.quantity)
            for position in broker_positions
        ) == [
            (long_call.contract_key, "call-spread-1", 25),
            (short_call.contract_key, "call-spread-1", -25),
        ]
        assert engine.reconcile() == []

    def test_grouped_option_call_spread_recovers_cleanly_from_audit(
        self,
        tmp_path: Path,
    ) -> None:
        audit = DurableAuditLog(tmp_path / "audit")
        engine, broker, tracker, _, _ = _pipeline(audit_log=audit)
        expiry = date(2025, 2, 27)
        long_call = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        short_call = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23100.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=long_call,
            last=100.0,
            bid=99.0,
            ask=101.0,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=short_call,
            last=80.0,
            bid=79.0,
            ask=81.0,
        )

        reports = engine.process_signals(
            signals=[
                Order(
                    symbol="NIFTY",
                    side=Side.BUY,
                    quantity=25,
                    order_type=OrderType.MARKET,
                    option_contract=long_call,
                    position_group_id="call-spread-1",
                    strategy_id="spread",
                ),
                Order(
                    symbol="NIFTY",
                    side=Side.SELL,
                    quantity=25,
                    order_type=OrderType.MARKET,
                    option_contract=short_call,
                    position_group_id="call-spread-1",
                    strategy_id="spread",
                ),
            ],
            portfolio=_portfolio(),
        )

        assert [report.accepted for report in reports] == [True, True]

        tracker.reset()
        recovery = engine.recover_from_audit(reconcile_with_broker=True)

        assert recovery.recovered_orders == 2
        assert recovery.recovered_fills == 2
        assert recovery.recovered_risk_checks == 2
        assert recovery.discrepancies == ()
        restored_long = tracker.get_position("NIFTY", long_call, "call-spread-1")
        restored_short = tracker.get_position("NIFTY", short_call, "call-spread-1")
        assert restored_long is not None
        assert restored_long.quantity == 25
        assert restored_short is not None
        assert restored_short.quantity == -25
