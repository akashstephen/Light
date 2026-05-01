# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for MultiStrategyPortfolio."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.types import (
    CostBreakdown,
    Exchange,
    OptionContract,
    OptionGreeksSnapshot,
    OptionType,
    Side,
    TradeRecord,
)
from light.options.greeks import PortfolioGreeks
from light.portfolio.multi_strategy import (
    MultiStrategyPortfolio,
    PortfolioError,
    StrategyAllocation,
)

# ── Helpers ──────────────────────────────────────────────────────────────────

_ZERO_COST = CostBreakdown(
    brokerage=0.0,
    stt=0.0,
    exchange_txn_fee=0.0,
    gst=0.0,
    stamp_duty=0.0,
    sebi_fee=0.0,
)


def _cost(total: float) -> CostBreakdown:
    return CostBreakdown(
        brokerage=total,
        stt=0.0,
        exchange_txn_fee=0.0,
        gst=0.0,
        stamp_duty=0.0,
        sebi_fee=0.0,
    )


def _trade(
    symbol: str = "RELIANCE",
    side: Side = Side.BUY,
    quantity: int = 10,
    price: float = 100.0,
    cost: CostBreakdown | None = None,
    strategy_id: str = "alpha",
    option_contract: OptionContract | None = None,
    position_group_id: str = "",
) -> TradeRecord:
    return TradeRecord(
        trade_date=date(2024, 1, 15),
        symbol=symbol,
        side=side,
        quantity=quantity,
        price=price,
        cost=cost or _ZERO_COST,
        signal_date=date(2024, 1, 14),
        strategy_id=strategy_id,
        reason="test",
        option_contract=option_contract,
        position_group_id=position_group_id,
    )


@pytest.fixture()
def portfolio() -> MultiStrategyPortfolio:
    """Portfolio with 1M capital."""
    return MultiStrategyPortfolio(total_capital=1_000_000.0)


# ── Allocation tests ────────────────────────────────────────────────────────


class TestAddStrategy:
    def test_add_single_strategy(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        alloc = portfolio.get_allocation("alpha")
        assert alloc.strategy_id == "alpha"
        assert alloc.allocation_pct == 0.5
        assert alloc.current_equity == 500_000.0
        assert alloc.peak_equity == 500_000.0

    def test_add_multiple_strategies(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.4, max_drawdown=0.1)
        portfolio.add_strategy("beta", allocation_pct=0.3, max_drawdown=0.2)
        assert portfolio.get_allocation("alpha").allocation_pct == 0.4
        assert portfolio.get_allocation("beta").allocation_pct == 0.3

    def test_duplicate_strategy_raises(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        with pytest.raises(PortfolioError, match="already exists"):
            portfolio.add_strategy("alpha", allocation_pct=0.3, max_drawdown=0.1)

    def test_allocation_exceeds_100_pct_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.6, max_drawdown=0.1)
        with pytest.raises(PortfolioError, match="exceed 100%"):
            portfolio.add_strategy("beta", allocation_pct=0.5, max_drawdown=0.1)

    def test_invalid_allocation_pct_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        with pytest.raises(PortfolioError, match="allocation_pct"):
            portfolio.add_strategy("alpha", allocation_pct=0.0, max_drawdown=0.1)
        with pytest.raises(PortfolioError, match="allocation_pct"):
            portfolio.add_strategy("alpha", allocation_pct=-0.1, max_drawdown=0.1)

    def test_invalid_max_drawdown_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        with pytest.raises(PortfolioError, match="max_drawdown"):
            portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.0)


class TestGetAllocation:
    def test_unknown_strategy_raises(self, portfolio: MultiStrategyPortfolio) -> None:
        with pytest.raises(PortfolioError, match="not found"):
            portfolio.get_allocation("nonexistent")

    def test_allocation_is_strategy_allocation_type(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        alloc = portfolio.get_allocation("alpha")
        assert isinstance(alloc, StrategyAllocation)


# ── Trade recording tests ───────────────────────────────────────────────────


class TestRecordTrade:
    def test_buy_keeps_equity_mark_to_market_flat(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.2)
        trade = _trade(side=Side.BUY, quantity=100, price=100.0)
        portfolio.record_trade("alpha", trade)
        alloc = portfolio.get_allocation("alpha")
        assert alloc.current_equity == pytest.approx(500_000.0)
        assert len(alloc.trades) == 1

    def test_sell_increases_equity(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.2)
        portfolio.record_trade("alpha", _trade(side=Side.BUY, quantity=100, price=100.0))
        portfolio.record_trade("alpha", _trade(side=Side.SELL, quantity=100, price=110.0))
        alloc = portfolio.get_allocation("alpha")
        # 500k - 10k (buy) + 11k (sell) = 501k
        assert alloc.current_equity == pytest.approx(501_000.0)

    def test_trade_with_cost(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.5)
        cost = _cost(50.0)
        trade = _trade(side=Side.BUY, quantity=10, price=100.0, cost=cost)
        portfolio.record_trade("alpha", trade)
        assert portfolio.get_allocation("alpha").current_equity == pytest.approx(999_950.0)

    def test_record_trade_unknown_strategy_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        with pytest.raises(PortfolioError, match="not found"):
            portfolio.record_trade("ghost", _trade())

    def test_credit_spread_short_leg_is_supported(self, portfolio: MultiStrategyPortfolio) -> None:
        near = OptionContract(
            underlying="NIFTY",
            expiry=date(2024, 1, 25),
            strike=22000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=date(2024, 1, 25),
            strike=22500.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.2)

        portfolio.record_trade(
            "alpha",
            _trade(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                price=100.0,
                option_contract=near,
                position_group_id="call-spread-1",
            ),
        )
        portfolio.record_trade(
            "alpha",
            _trade(
                symbol="NIFTY",
                side=Side.BUY,
                quantity=25,
                price=50.0,
                option_contract=far,
                position_group_id="call-spread-1",
            ),
        )
        portfolio.mark_to_market(
            "alpha",
            {
                near.contract_key: 70.0,
                far.contract_key: 30.0,
            },
        )

        strategy = portfolio.get_portfolio_summary()["strategies"]["alpha"]
        groups = strategy["position_groups"]
        spread = groups["call-spread-1"]
        assert spread["num_legs"] == 2
        assert spread["market_value"] == pytest.approx(-1_000.0)
        assert spread["unrealized_pnl"] == pytest.approx(250.0)
        assert {leg["quantity"] for leg in spread["legs"]} == {-25, 25}


# ── PnL tests ───────────────────────────────────────────────────────────────


class TestPnL:
    def test_initial_pnl_is_zero(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        assert portfolio.get_strategy_pnl("alpha") == 0.0

    def test_pnl_after_round_trip(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.2)
        portfolio.record_trade("alpha", _trade(side=Side.BUY, quantity=100, price=100.0))
        portfolio.record_trade("alpha", _trade(side=Side.SELL, quantity=100, price=110.0))
        assert portfolio.get_strategy_pnl("alpha") == pytest.approx(1_000.0)

    def test_mark_to_market_updates_strategy_pnl(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.2)
        portfolio.record_trade(
            "alpha", _trade(side=Side.BUY, quantity=100, price=100.0)
        )

        portfolio.mark_to_market("alpha", {"RELIANCE": 110.0})

        assert portfolio.get_strategy_pnl("alpha") == pytest.approx(1_000.0)

    def test_strategy_option_greeks_use_signed_leg_quantities(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        near = OptionContract(
            underlying="NIFTY",
            expiry=date(2024, 1, 25),
            strike=22000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=date(2024, 1, 25),
            strike=22500.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.2)
        portfolio.record_trade(
            "alpha",
            _trade(
                symbol="NIFTY",
                side=Side.SELL,
                quantity=25,
                price=100.0,
                option_contract=near,
                position_group_id="call-spread-1",
            ),
        )
        portfolio.record_trade(
            "alpha",
            _trade(
                symbol="NIFTY",
                side=Side.BUY,
                quantity=25,
                price=50.0,
                option_contract=far,
                position_group_id="call-spread-1",
            ),
        )

        greeks = portfolio.get_strategy_option_greeks(
            "alpha",
            {
                near.contract_key: OptionGreeksSnapshot(
                    delta=0.4,
                    gamma=0.02,
                    theta=-1.0,
                    vega=2.0,
                    rho=0.5,
                ),
                far.contract_key: OptionGreeksSnapshot(
                    delta=0.2,
                    gamma=0.01,
                    theta=-0.6,
                    vega=1.2,
                    rho=0.3,
                ),
            },
        )

        assert greeks == PortfolioGreeks(
            delta=-5.0,
            gamma=-0.25,
            theta=10.0,
            vega=-20.0,
            rho=-5.0,
        )


# ── Portfolio summary tests ─────────────────────────────────────────────────


class TestPortfolioSummary:
    def test_summary_structure(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.4, max_drawdown=0.1)
        portfolio.add_strategy("beta", allocation_pct=0.3, max_drawdown=0.15)
        summary = portfolio.get_portfolio_summary()
        assert summary["total_capital"] == 1_000_000.0
        assert "total_equity" in summary
        assert "total_pnl" in summary
        assert "correlation" in summary
        strategies = summary["strategies"]
        assert isinstance(strategies, dict)
        assert "alpha" in strategies
        assert "beta" in strategies

    def test_summary_includes_nav_components(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.1)
        portfolio.record_trade(
            "alpha", _trade(side=Side.BUY, quantity=100, price=100.0)
        )
        portfolio.mark_to_market("alpha", {"RELIANCE": 105.0})

        strategy = portfolio.get_portfolio_summary()["strategies"]["alpha"]
        assert strategy["cash"] == pytest.approx(990_000.0)
        assert strategy["position_value"] == pytest.approx(10_500.0)
        assert strategy["realized_pnl"] == pytest.approx(0.0)
        assert strategy["unrealized_pnl"] == pytest.approx(500.0)
        assert len(strategy["open_positions"]) == 1
        assert strategy["position_groups"] == {}


# ── Rebalance tests ─────────────────────────────────────────────────────────


class TestRebalance:
    def test_rebalance_updates_allocations(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        portfolio.add_strategy("beta", allocation_pct=0.3, max_drawdown=0.15)
        portfolio.rebalance_allocations({"alpha": 0.4, "beta": 0.4})
        assert portfolio.get_allocation("alpha").allocation_pct == 0.4
        assert portfolio.get_allocation("beta").allocation_pct == 0.4

    def test_rebalance_exceeding_100_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        portfolio.add_strategy("beta", allocation_pct=0.3, max_drawdown=0.15)
        with pytest.raises(PortfolioError, match=r"exceeds 1\.0"):
            portfolio.rebalance_allocations({"alpha": 0.6, "beta": 0.5})

    def test_rebalance_unknown_strategy_raises(
        self, portfolio: MultiStrategyPortfolio
    ) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        with pytest.raises(PortfolioError, match="Unknown strategy"):
            portfolio.rebalance_allocations({"alpha": 0.3, "ghost": 0.2})


# ── Drawdown tests ──────────────────────────────────────────────────────────


class TestDrawdown:
    def test_no_drawdown_initially(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=0.5, max_drawdown=0.1)
        assert portfolio.check_strategy_drawdown("alpha") is False

    def test_drawdown_breached(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.05)
        trade = _trade(side=Side.BUY, quantity=10_000, price=100.0)
        portfolio.record_trade("alpha", trade)
        portfolio.mark_to_market("alpha", {"RELIANCE": 90.0})
        assert portfolio.check_strategy_drawdown("alpha") is True

    def test_drawdown_not_breached(self, portfolio: MultiStrategyPortfolio) -> None:
        portfolio.add_strategy("alpha", allocation_pct=1.0, max_drawdown=0.2)
        trade = _trade(side=Side.BUY, quantity=10, price=100.0)
        portfolio.record_trade("alpha", trade)
        assert portfolio.check_strategy_drawdown("alpha") is False


# ── Constructor validation ──────────────────────────────────────────────────


class TestConstructor:
    def test_zero_capital_raises(self) -> None:
        with pytest.raises(PortfolioError, match="positive"):
            MultiStrategyPortfolio(total_capital=0.0)

    def test_negative_capital_raises(self) -> None:
        with pytest.raises(PortfolioError, match="positive"):
            MultiStrategyPortfolio(total_capital=-100.0)
