# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for light.core.types — all shared data types."""

from __future__ import annotations

import datetime

import pytest

from light.core.types import (
    OHLCV,
    AlertLevel,
    BacktestConfig,
    CostBreakdown,
    Exchange,
    ExecutionMode,
    HypothesisStatus,
    InstrumentType,
    OptionContract,
    OptionType,
    Order,
    OrderStatus,
    OrderType,
    PortfolioState,
    Position,
    ProductType,
    Side,
    StrategyLifecycle,
    Symbol,
    Trade,
    TradeRecord,
)


class TestEnums:
    def test_side_values(self) -> None:
        assert Side.BUY.value == "BUY"
        assert Side.SELL.value == "SELL"

    def test_order_status_progression(self) -> None:
        statuses = list(OrderStatus)
        assert OrderStatus.CREATED in statuses
        assert OrderStatus.FILLED in statuses
        assert OrderStatus.REJECTED in statuses

    def test_instrument_types(self) -> None:
        assert InstrumentType.EQUITY_DELIVERY.value == "EQUITY_DELIVERY"
        assert InstrumentType.OPTIONS.value == "OPTIONS"

    def test_execution_modes(self) -> None:
        assert ExecutionMode.BACKTEST.value == "backtest"
        assert ExecutionMode.PAPER.value == "paper"
        assert ExecutionMode.LIVE.value == "live"

    def test_hypothesis_lifecycle(self) -> None:
        assert HypothesisStatus.DRAFT.value == "draft"
        assert HypothesisStatus.CEMETERY.value == "cemetery"

    def test_strategy_lifecycle(self) -> None:
        assert StrategyLifecycle.RESEARCH.value == "research"
        assert StrategyLifecycle.RETIRED.value == "retired"

    def test_alert_levels(self) -> None:
        assert AlertLevel.CRITICAL.value == "CRITICAL"

    def test_option_types(self) -> None:
        assert OptionType.CE.value == "CE"
        assert OptionType.PE.value == "PE"

    def test_exchange_values(self) -> None:
        assert Exchange.NSE.value == "NSE"
        assert Exchange.NFO.value == "NFO"

    def test_product_types(self) -> None:
        assert ProductType.CNC.value == "CNC"
        assert ProductType.MIS.value == "MIS"
        assert ProductType.NRML.value == "NRML"


class TestCostBreakdown:
    def test_total_is_sum_of_components(self, sample_cost_breakdown: CostBreakdown) -> None:
        expected = (
            sample_cost_breakdown.brokerage
            + sample_cost_breakdown.stt
            + sample_cost_breakdown.exchange_txn_fee
            + sample_cost_breakdown.gst
            + sample_cost_breakdown.stamp_duty
            + sample_cost_breakdown.sebi_fee
        )
        assert abs(sample_cost_breakdown.total - expected) < 0.01

    def test_zero_cost(self) -> None:
        cost = CostBreakdown(0, 0, 0, 0, 0, 0)
        assert cost.total == 0.0

    def test_frozen(self) -> None:
        cost = CostBreakdown(1, 2, 3, 4, 5, 6)
        try:
            cost.brokerage = 99  # type: ignore[misc]
            raise AssertionError("Should be frozen")
        except AttributeError:
            pass


class TestPosition:
    def test_market_value(self) -> None:
        pos = Position("RELIANCE", 100, 2500.0, 2600.0)
        assert pos.market_value == 260_000.0

    def test_unrealized_pnl_profit(self) -> None:
        pos = Position("RELIANCE", 100, 2500.0, 2600.0)
        assert pos.unrealized_pnl == 10_000.0

    def test_unrealized_pnl_loss(self) -> None:
        pos = Position("RELIANCE", 100, 2500.0, 2400.0)
        assert pos.unrealized_pnl == -10_000.0

    def test_short_position(self) -> None:
        pos = Position("RELIANCE", -50, 2500.0, 2400.0)
        assert pos.market_value == -120_000.0
        assert pos.unrealized_pnl == 5_000.0


class TestPortfolioState:
    def test_total_equity(self, sample_portfolio: PortfolioState) -> None:
        expected_cash = 5_000_000.0
        expected_positions = (100 * 2550.0) + (50 * 3750.0)
        assert sample_portfolio.total_equity == expected_cash + expected_positions

    def test_unrealized_pnl(self, sample_portfolio: PortfolioState) -> None:
        expected = (100 * (2550.0 - 2500.0)) + (50 * (3750.0 - 3800.0))
        assert sample_portfolio.unrealized_pnl == expected

    def test_net_pnl(self) -> None:
        portfolio = PortfolioState(
            cash=1000.0,
            positions=(Position("RELIANCE", 10, 100.0, 110.0),),
            realized_pnl=25.0,
        )
        assert portfolio.net_pnl == pytest.approx(125.0)

    def test_empty_portfolio(self) -> None:
        p = PortfolioState(cash=1_000_000.0, positions=())
        assert p.total_equity == 1_000_000.0
        assert p.position_value == 0.0


class TestTradeRecord:
    def test_buy_net_value_includes_costs(self) -> None:
        cost = CostBreakdown(10, 20, 5, 3, 2, 0.1)
        trade = TradeRecord(
            trade_date=datetime.date(2025, 1, 15),
            symbol="RELIANCE",
            side=Side.BUY,
            quantity=100,
            price=2500.0,
            cost=cost,
            signal_date=datetime.date(2025, 1, 14),
        )
        assert trade.gross_value == 250_000.0
        assert trade.net_value == 250_000.0 + cost.total

    def test_sell_net_value_deducts_costs(self) -> None:
        cost = CostBreakdown(10, 20, 5, 3, 2, 0.1)
        trade = TradeRecord(
            trade_date=datetime.date(2025, 1, 15),
            symbol="RELIANCE",
            side=Side.SELL,
            quantity=100,
            price=2600.0,
            cost=cost,
            signal_date=datetime.date(2025, 1, 14),
        )
        assert trade.gross_value == 260_000.0
        assert trade.net_value == 260_000.0 - cost.total


class TestSymbol:
    def test_frozen(self, sample_symbol: Symbol) -> None:
        try:
            sample_symbol.nse_symbol = "X"  # type: ignore[misc]
            raise AssertionError("Should be frozen")
        except AttributeError:
            pass

    def test_previous_symbols(self) -> None:
        s = Symbol(
            nse_symbol="HDFCBANK",
            isin="INE040A01034",
            name="HDFC Bank",
            previous_symbols=("HDFC",),
        )
        assert "HDFC" in s.previous_symbols


class TestOHLCV:
    def test_creation(self) -> None:
        bar = OHLCV("RELIANCE", datetime.date(2025, 1, 15), 2500, 2550, 2480, 2530, 1000000)
        assert bar.symbol == "RELIANCE"
        assert bar.volume == 1000000


class TestOrder:
    def test_defaults(self) -> None:
        o = Order("RELIANCE", Side.BUY, 100)
        assert o.order_type == OrderType.MARKET
        assert o.limit_price is None
        assert o.reason == ""

    def test_option_order_uses_contract_instrument_key(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=datetime.date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        order = Order("NIFTY", Side.BUY, 50, option_contract=contract)
        assert order.instrument_key == contract.contract_key

    def test_option_order_rejects_non_lot_quantity(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=datetime.date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        with pytest.raises(ValueError, match="lot size"):
            Order("NIFTY", Side.BUY, 30, option_contract=contract)


class TestBacktestConfig:
    def test_defaults(self) -> None:
        cfg = BacktestConfig(
            start_date=datetime.date(2015, 1, 1),
            end_date=datetime.date(2025, 1, 1),
        )
        assert cfg.initial_capital == 5_000_000.0
        assert cfg.slippage_bps == 5.0
        assert cfg.cost_multiplier == 1.0


class TestTrade:
    def test_creation(self, sample_trade: Trade) -> None:
        assert sample_trade.symbol == "RELIANCE"
        assert sample_trade.price == 2500.0
        assert sample_trade.exchange == Exchange.NSE


class TestOptionContract:
    def test_contract_key_distinguishes_strikes(self) -> None:
        near = OptionContract(
            underlying="NIFTY",
            expiry=datetime.date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=datetime.date(2025, 2, 27),
            strike=23500.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        assert near.contract_key != far.contract_key
