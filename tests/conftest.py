# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Shared test fixtures for Light tests."""

from __future__ import annotations

import datetime

import pytest

from light.core.config import LightConfig, load_config
from light.core.types import (
    BacktestConfig,
    CostBreakdown,
    Exchange,
    InstrumentType,
    Order,
    OrderType,
    PortfolioState,
    Position,
    Side,
    Symbol,
    Trade,
)


@pytest.fixture
def test_config() -> LightConfig:
    """Load test configuration."""
    return load_config("config/test.toml")


@pytest.fixture
def sample_symbol() -> Symbol:
    return Symbol(
        nse_symbol="RELIANCE",
        isin="INE002A01018",
        name="Reliance Industries Limited",
        sector="Energy",
        listing_date=datetime.date(1977, 11, 29),
    )


@pytest.fixture
def sample_trade() -> Trade:
    return Trade(
        symbol="RELIANCE",
        side=Side.BUY,
        quantity=100,
        price=2500.0,
        instrument_type=InstrumentType.EQUITY_DELIVERY,
        exchange=Exchange.NSE,
    )


@pytest.fixture
def sample_order() -> Order:
    return Order(
        symbol="RELIANCE",
        side=Side.BUY,
        quantity=100,
        order_type=OrderType.MARKET,
        reason="momentum signal",
        strategy_id="momentum_v1",
    )


@pytest.fixture
def sample_portfolio() -> PortfolioState:
    return PortfolioState(
        cash=5_000_000.0,
        positions=(
            Position(
                symbol="RELIANCE",
                quantity=100,
                avg_price=2500.0,
                current_price=2550.0,
                strategy_id="momentum_v1",
            ),
            Position(
                symbol="TCS",
                quantity=50,
                avg_price=3800.0,
                current_price=3750.0,
                strategy_id="momentum_v1",
            ),
        ),
        date=datetime.date(2025, 1, 15),
    )


@pytest.fixture
def sample_cost_breakdown() -> CostBreakdown:
    return CostBreakdown(
        brokerage=75.0,
        stt=250.0,
        exchange_txn_fee=7.42,
        gst=14.84,
        stamp_duty=37.5,
        sebi_fee=0.25,
    )


@pytest.fixture
def sample_backtest_config() -> BacktestConfig:
    return BacktestConfig(
        start_date=datetime.date(2015, 1, 1),
        end_date=datetime.date(2025, 1, 1),
        initial_capital=5_000_000.0,
        universe="nifty_200",
        slippage_bps=5.0,
        cost_multiplier=1.0,
    )
