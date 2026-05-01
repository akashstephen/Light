# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Risk Gateway module (M-13)."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.types import (
    Exchange,
    OptionContract,
    OptionType,
    Order,
    PortfolioState,
    Position,
    Side,
)
from light.execution.risk_gateway import RiskCheckResult, RiskGateway, RiskLimits

# ── Helpers ──────────────────────────────────────────────────────────────────


def _make_order(**kwargs: object) -> Order:
    """Create an Order with sensible defaults."""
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
    trading_date: date | None = None,
) -> PortfolioState:
    """Create a PortfolioState with sensible defaults."""
    return PortfolioState(cash=cash, positions=positions, date=trading_date)


def _make_position(**kwargs: object) -> Position:
    """Create a Position with sensible defaults."""
    defaults: dict[str, object] = {
        "symbol": "RELIANCE",
        "quantity": 100,
        "avg_price": 2400.0,
        "current_price": 2500.0,
    }
    defaults.update(kwargs)
    return Position(**defaults)  # type: ignore[arg-type]


# ── RiskCheckResult ──────────────────────────────────────────────────────────


class TestRiskCheckResult:
    def test_is_frozen(self) -> None:
        order = _make_order()
        result = RiskCheckResult(passed=True, reasons=(), order=order)
        with pytest.raises(AttributeError):
            result.passed = False  # type: ignore[misc]

    def test_passed_result_has_no_reasons(self) -> None:
        order = _make_order()
        result = RiskCheckResult(passed=True, reasons=(), order=order)
        assert result.passed is True
        assert result.reasons == ()


# ── Order value check ────────────────────────────────────────────────────────


class TestOrderValueCheck:
    def test_order_within_limit_passes(self) -> None:
        gw = RiskGateway()
        order = _make_order(quantity=10, limit_price=2500.0)
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True

    def test_order_exceeding_limit_fails(self) -> None:
        limits = RiskLimits(max_order_value=10_000.0)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)  # 25_000
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is False
        assert any("Order value" in r for r in result.reasons)

    def test_order_exactly_at_limit_passes(self) -> None:
        limits = RiskLimits(max_order_value=25_000.0)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True


# ── Position concentration check ─────────────────────────────────────────────


class TestPositionConcentration:
    def test_within_concentration_limit_passes(self) -> None:
        limits = RiskLimits(max_position_pct=0.10)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=1000.0)  # 10_000
        portfolio = _make_portfolio(cash=1_000_000.0)  # equity = 1M
        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_exceeding_concentration_limit_fails(self) -> None:
        limits = RiskLimits(max_position_pct=0.05)
        gw = RiskGateway(limits=limits)
        # existing position 250k + new order 100k = 350k, equity ~1.25M => 28%
        pos = _make_position(symbol="RELIANCE", quantity=100, current_price=2500.0)
        order = _make_order(symbol="RELIANCE", quantity=40, limit_price=2500.0)
        portfolio = _make_portfolio(cash=1_000_000.0, positions=(pos,))
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("concentration" in r.lower() for r in result.reasons)

    def test_sell_reduces_concentration(self) -> None:
        limits = RiskLimits(max_position_pct=0.50)
        gw = RiskGateway(limits=limits)
        pos = _make_position(symbol="RELIANCE", quantity=100, current_price=2500.0)
        order = _make_order(
            symbol="RELIANCE", side=Side.SELL, quantity=50, limit_price=2500.0
        )
        portfolio = _make_portfolio(cash=500_000.0, positions=(pos,))
        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_non_positive_equity_rejects_order(self) -> None:
        limits = RiskLimits(max_position_pct=0.50)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=1, limit_price=100.0)
        portfolio = _make_portfolio(cash=0.0)
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("non-positive" in r.lower() for r in result.reasons)


# ── Daily order count check ──────────────────────────────────────────────────


class TestDailyOrderCount:
    def test_within_daily_limit_passes(self) -> None:
        limits = RiskLimits(max_daily_orders=5)
        gw = RiskGateway(limits=limits)
        order = _make_order()
        for _ in range(5):
            result = gw.check_order(order, _make_portfolio())
            assert result.passed is True

    def test_exceeding_daily_limit_fails(self) -> None:
        limits = RiskLimits(max_daily_orders=2)
        gw = RiskGateway(limits=limits)
        order = _make_order()
        gw.check_order(order, _make_portfolio())
        gw.check_order(order, _make_portfolio())
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is False
        assert any("order count" in r.lower() for r in result.reasons)


# ── Daily turnover check ─────────────────────────────────────────────────────


class TestDailyTurnover:
    def test_within_turnover_limit_passes(self) -> None:
        gw = RiskGateway()
        order = _make_order(quantity=10, limit_price=100.0)
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True

    def test_exceeding_turnover_limit_fails(self) -> None:
        limits = RiskLimits(max_daily_turnover=20_000.0)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)  # 25_000 each
        gw.check_order(order, _make_portfolio())  # first passes (25k < 20k? fails)
        # Actually 25k > 20k so first already fails. Adjust:
        order_small = _make_order(quantity=5, limit_price=2000.0)  # 10_000 each
        gw2 = RiskGateway(limits=limits)
        gw2.check_order(order_small, _make_portfolio())  # 10k, passes
        gw2.check_order(order_small, _make_portfolio())  # 20k cumulative, passes
        result = gw2.check_order(order_small, _make_portfolio())  # 30k, fails
        assert result.passed is False
        assert any("turnover" in r.lower() for r in result.reasons)


# ── Open positions check ─────────────────────────────────────────────────────


class TestOpenPositions:
    def test_within_limit_passes(self) -> None:
        limits = RiskLimits(max_open_positions=5)
        gw = RiskGateway(limits=limits)
        order = _make_order(symbol="NEWSTOCK", limit_price=100.0)
        positions = tuple(
            _make_position(symbol=f"STOCK{i}", current_price=100.0)
            for i in range(4)
        )
        portfolio = _make_portfolio(positions=positions)
        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_exceeding_limit_fails(self) -> None:
        limits = RiskLimits(max_open_positions=3)
        gw = RiskGateway(limits=limits)
        order = _make_order(symbol="NEWSTOCK", limit_price=100.0)
        positions = tuple(
            _make_position(symbol=f"STOCK{i}", current_price=100.0)
            for i in range(3)
        )
        portfolio = _make_portfolio(positions=positions)
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("open positions" in r.lower() for r in result.reasons)

    def test_adding_to_existing_position_does_not_count(self) -> None:
        limits = RiskLimits(max_open_positions=2, max_position_pct=0.50)
        gw = RiskGateway(limits=limits)
        pos = _make_position(symbol="RELIANCE", current_price=2500.0)
        pos2 = _make_position(symbol="TCS", current_price=3000.0)
        order = _make_order(symbol="RELIANCE", quantity=10, limit_price=2500.0)
        portfolio = _make_portfolio(positions=(pos, pos2))
        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_unsupported_short_sell_is_rejected(self) -> None:
        limits = RiskLimits(max_open_positions=1)
        gw = RiskGateway(limits=limits)
        pos = _make_position(symbol="RELIANCE", current_price=2500.0)
        pos2 = _make_position(symbol="TCS", current_price=3000.0)
        order = _make_order(
            symbol="INFY", side=Side.SELL, quantity=5, limit_price=1500.0
        )
        portfolio = _make_portfolio(positions=(pos, pos2))
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("short selling" in r.lower() for r in result.reasons)

    def test_different_option_contract_counts_as_new_open_position(self) -> None:
        limits = RiskLimits(max_open_positions=1, max_position_pct=1.0)
        gw = RiskGateway(limits=limits)
        near = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23500.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        portfolio = _make_portfolio(
            positions=(
                _make_position(
                    symbol="NIFTY",
                    quantity=25,
                    current_price=100.0,
                    option_contract=near,
                ),
            )
        )

        result = gw.check_order(
            _make_order(
                symbol="NIFTY",
                quantity=25,
                limit_price=90.0,
                option_contract=far,
            ),
            portfolio,
        )

        assert result.passed is False
        assert any("open positions" in r.lower() for r in result.reasons)


# ── Blocked symbol check ─────────────────────────────────────────────────────


class TestBlockedSymbol:
    def test_blocked_symbol_rejected(self) -> None:
        gw = RiskGateway()
        gw.add_blocked_symbol("YESBANK")
        order = _make_order(symbol="YESBANK")
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is False
        assert any("block list" in r.lower() for r in result.reasons)

    def test_unblocked_symbol_allowed(self) -> None:
        gw = RiskGateway()
        gw.add_blocked_symbol("YESBANK")
        gw.remove_blocked_symbol("YESBANK")
        order = _make_order(symbol="YESBANK")
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True

    def test_remove_nonexistent_symbol_is_noop(self) -> None:
        gw = RiskGateway()
        gw.remove_blocked_symbol("DOESNOTEXIST")  # should not raise

    def test_blocked_option_contract_key_rejected(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        gw = RiskGateway()
        gw.add_blocked_symbol(contract.contract_key)
        result = gw.check_order(
            _make_order(
                symbol="NIFTY",
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
            ),
            _make_portfolio(),
        )
        assert result.passed is False
        assert any("block list" in r.lower() for r in result.reasons)


# ── Reset daily counters ─────────────────────────────────────────────────────


class TestResetDailyCounters:
    def test_reset_clears_order_count(self) -> None:
        limits = RiskLimits(max_daily_orders=2)
        gw = RiskGateway(limits=limits)
        order = _make_order()
        gw.check_order(order, _make_portfolio())
        gw.check_order(order, _make_portfolio())
        gw.reset_daily_counters()
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True

    def test_check_order_auto_resets_using_today_when_date_omitted(self) -> None:
        limits = RiskLimits(max_daily_orders=2)
        gw = RiskGateway(limits=limits)
        gw._daily_order_count = 2
        gw._daily_turnover = 1000.0
        gw._last_reset_date = date(2000, 1, 1)
        result = gw.check_order(_make_order(), _make_portfolio())
        assert result.passed is True
        report = gw.get_risk_report()
        assert report["daily_order_count"] == 1
        assert report["daily_turnover"] == 25_000.0

    def test_reset_clears_turnover(self) -> None:
        limits = RiskLimits(max_daily_turnover=30_000.0)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)  # 25_000
        gw.check_order(order, _make_portfolio())
        gw.reset_daily_counters()
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is True


# ── Risk report ──────────────────────────────────────────────────────────────


class TestRiskReport:
    def test_report_contains_expected_keys(self) -> None:
        gw = RiskGateway()
        report = gw.get_risk_report()
        expected_keys = {
            "daily_order_count",
            "daily_turnover",
            "last_reset_date",
            "max_daily_orders",
            "max_daily_turnover",
            "max_order_value",
            "max_position_pct",
            "max_open_positions",
            "blocked_symbols",
        }
        assert set(report.keys()) == expected_keys

    def test_report_reflects_state(self) -> None:
        gw = RiskGateway()
        gw.add_blocked_symbol("YESBANK")
        order = _make_order()
        gw.check_order(order, _make_portfolio())
        report = gw.get_risk_report()
        assert report["daily_order_count"] == 1
        assert "YESBANK" in report["blocked_symbols"]

    def test_restore_state_sets_counters(self) -> None:
        gw = RiskGateway()
        reset_day = date(2026, 3, 31)
        gw.restore_state(
            daily_order_count=3,
            daily_turnover=123_456.0,
            last_reset_date=reset_day,
        )
        report = gw.get_risk_report()
        assert report["daily_order_count"] == 3
        assert report["daily_turnover"] == pytest.approx(123_456.0)
        assert report["last_reset_date"] == reset_day.isoformat()
        assert report["daily_turnover"] > 0


# ── Edge cases ───────────────────────────────────────────────────────────────


class TestEdgeCases:
    def test_market_order_with_no_price_info_is_rejected(self) -> None:
        gw = RiskGateway()
        order = Order(
            symbol="UNKNOWN", side=Side.BUY, quantity=10, limit_price=None
        )
        portfolio = _make_portfolio()
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("no price reference" in reason.lower() for reason in result.reasons)

    def test_market_order_with_existing_position_price_passes(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        order = Order(
            symbol="RELIANCE", side=Side.BUY, quantity=10, limit_price=None
        )
        portfolio = _make_portfolio(
            positions=(_make_position(symbol="RELIANCE", current_price=2500.0),)
        )
        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_option_market_order_uses_matching_contract_price_reference(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        order = Order(
            symbol="NIFTY",
            side=Side.BUY,
            quantity=25,
            limit_price=None,
            option_contract=contract,
        )
        portfolio = _make_portfolio(
            positions=(
                _make_position(
                    symbol="NIFTY",
                    quantity=25,
                    current_price=100.0,
                    option_contract=contract,
                ),
            )
        )

        result = gw.check_order(order, portfolio)
        assert result.passed is True

    def test_grouped_short_option_is_allowed_before_expiry(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        result = gw.check_order(
            Order(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
                position_group_id="call-spread-1",
            ),
            _make_portfolio(trading_date=date(2025, 2, 20)),
        )
        assert result.passed is True

    def test_ungrouped_short_option_is_rejected(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        result = gw.check_order(
            Order(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
            ),
            _make_portfolio(trading_date=date(2025, 2, 20)),
        )
        assert result.passed is False
        assert any("requires position_group_id" in reason for reason in result.reasons)

    def test_short_option_on_expiry_day_is_rejected(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        result = gw.check_order(
            Order(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
                position_group_id="call-spread-1",
            ),
            _make_portfolio(trading_date=contract.expiry),
        )
        assert result.passed is False
        assert any("closed before expiry" in reason.lower() for reason in result.reasons)

    def test_expired_option_contract_is_rejected(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=1.0))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        result = gw.check_order(
            Order(
                symbol="NIFTY",
                side=Side.BUY,
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
                position_group_id="call-spread-1",
            ),
            _make_portfolio(trading_date=date(2025, 2, 28)),
        )
        assert result.passed is False
        assert any("expired on" in reason.lower() for reason in result.reasons)

    def test_short_option_counts_in_concentration_limit(self) -> None:
        gw = RiskGateway(limits=RiskLimits(max_position_pct=0.001))
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        result = gw.check_order(
            Order(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                limit_price=100.0,
                option_contract=contract,
                position_group_id="call-spread-1",
            ),
            _make_portfolio(trading_date=date(2025, 2, 20)),
        )
        assert result.passed is False
        assert any("concentration" in reason.lower() for reason in result.reasons)

    def test_multiple_failures_reported(self) -> None:
        limits = RiskLimits(
            max_order_value=1_000.0,
            max_daily_orders=0,
        )
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)
        result = gw.check_order(order, _make_portfolio())
        assert result.passed is False
        assert len(result.reasons) >= 2

    def test_failed_check_does_not_increment_counters(self) -> None:
        limits = RiskLimits(max_order_value=1.0)
        gw = RiskGateway(limits=limits)
        order = _make_order(quantity=10, limit_price=2500.0)
        gw.check_order(order, _make_portfolio())
        report = gw.get_risk_report()
        assert report["daily_order_count"] == 0
        assert report["daily_turnover"] == 0.0

    def test_risk_limits_is_frozen(self) -> None:
        limits = RiskLimits()
        with pytest.raises(AttributeError):
            limits.max_order_value = 999.0  # type: ignore[misc]

    def test_default_limits(self) -> None:
        gw = RiskGateway()
        assert gw.limits.max_order_value == 500_000.0
        assert gw.limits.max_position_pct == 0.10
        assert gw.limits.max_daily_orders == 50
        assert gw.limits.max_daily_turnover == 5_000_000.0
        assert gw.limits.max_open_positions == 20
