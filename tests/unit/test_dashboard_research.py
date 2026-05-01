# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for light.dashboard.research — research dashboard data layer."""

from __future__ import annotations

import math
from datetime import date, timedelta

from light.core.types import (
    BacktestConfig,
    BacktestMetrics,
    BacktestResult,
    CostBreakdown,
    Side,
    TradeRecord,
)
from light.dashboard.research import ResearchDashboard

# ── Helpers ──────────────────────────────────────────────────────────────────


def _zero_cost() -> CostBreakdown:
    return CostBreakdown(
        brokerage=0.0, stt=0.0, exchange_txn_fee=0.0, gst=0.0, stamp_duty=0.0, sebi_fee=0.0
    )


def _make_trade(
    dt: date,
    symbol: str,
    side: Side,
    quantity: int,
    price: float,
) -> TradeRecord:
    return TradeRecord(
        trade_date=dt,
        symbol=symbol,
        side=side,
        quantity=quantity,
        price=price,
        cost=_zero_cost(),
        signal_date=dt - timedelta(days=1),
    )


def _make_result(
    *,
    equity_curve: list[tuple[date, float]] | None = None,
    trades: list[TradeRecord] | None = None,
    monthly_returns: dict[str, float] | None = None,
    daily_returns: list[tuple[date, float]] | None = None,
) -> BacktestResult:
    config = BacktestConfig(
        start_date=date(2023, 1, 1),
        end_date=date(2023, 12, 31),
        universe=["RELIANCE", "TCS"],
    )
    metrics = BacktestMetrics(
        total_return=0.10,
        cagr=0.10,
        sharpe_ratio=1.2,
        max_drawdown=-0.05,
        profit_factor=1.5,
        win_rate=0.6,
        total_trades=10,
        avg_trade_pnl=500.0,
        avg_holding_days=5.0,
        total_costs=200.0,
    )
    return BacktestResult(
        config=config,
        metrics=metrics,
        equity_curve=equity_curve or [],
        trades=trades or [],
        monthly_returns=monthly_returns or {},
        daily_returns=daily_returns or [],
    )


# ── equity_curve_data ────────────────────────────────────────────────────────


def test_equity_curve_data_basic() -> None:
    curve = [
        (date(2023, 1, 2), 100_000.0),
        (date(2023, 1, 3), 105_000.0),
        (date(2023, 1, 4), 102_000.0),
    ]
    result = _make_result(equity_curve=curve)
    rows = ResearchDashboard.equity_curve_data(result)

    assert len(rows) == 3
    assert rows[0]["date"] == date(2023, 1, 2)
    assert rows[0]["equity"] == 100_000.0
    assert rows[0]["drawdown"] == 0.0
    # After peak of 105k, drawdown at 102k
    assert rows[2]["drawdown"] == (102_000.0 - 105_000.0) / 105_000.0


def test_equity_curve_data_empty() -> None:
    result = _make_result(equity_curve=[])
    assert ResearchDashboard.equity_curve_data(result) == []


# ── monthly_returns_grid ─────────────────────────────────────────────────────


def test_monthly_returns_grid_basic() -> None:
    monthly = {
        "2023-01": 0.02,
        "2023-02": -0.01,
        "2023-12": 0.05,
        "2024-01": 0.03,
    }
    result = _make_result(monthly_returns=monthly)
    grid = ResearchDashboard.monthly_returns_grid(result)

    assert grid[2023][1] == 0.02
    assert grid[2023][2] == -0.01
    assert grid[2023][12] == 0.05
    assert grid[2024][1] == 0.03
    assert 3 not in grid[2023]  # March not present


def test_monthly_returns_grid_empty() -> None:
    result = _make_result(monthly_returns={})
    assert ResearchDashboard.monthly_returns_grid(result) == {}


# ── trade_summary ────────────────────────────────────────────────────────────


def test_trade_summary_basic() -> None:
    d = date(2023, 6, 1)
    trades = [
        _make_trade(d, "RELIANCE", Side.BUY, 10, 2500.0),  # gross 25000
        _make_trade(d, "TCS", Side.BUY, 5, 3400.0),  # gross 17000
        _make_trade(d, "INFY", Side.SELL, 8, 1500.0),  # gross 12000
    ]
    result = _make_result(trades=trades)
    summary = ResearchDashboard.trade_summary(result)

    assert summary["total_trades"] == 3
    # all gross_values > 0 → 3 wins
    assert summary["win_rate"] == 1.0
    assert summary["best_trade"] == 25_000.0
    assert summary["worst_trade"] == 12_000.0
    expected_avg = (25_000.0 + 17_000.0 + 12_000.0) / 3
    assert abs(float(summary["avg_pnl"]) - expected_avg) < 1e-9


def test_trade_summary_empty() -> None:
    result = _make_result(trades=[])
    summary = ResearchDashboard.trade_summary(result)
    assert summary["total_trades"] == 0
    assert summary["win_rate"] == 0.0


# ── drawdown_series ──────────────────────────────────────────────────────────


def test_drawdown_series_basic() -> None:
    curve = [
        (date(2023, 1, 2), 100_000.0),
        (date(2023, 1, 3), 110_000.0),
        (date(2023, 1, 4), 100_000.0),
        (date(2023, 1, 5), 115_000.0),
    ]
    result = _make_result(equity_curve=curve)
    dd = ResearchDashboard.drawdown_series(result)

    assert len(dd) == 4
    assert dd[0]["drawdown"] == 0.0
    assert dd[1]["drawdown"] == 0.0  # new peak
    assert dd[2]["drawdown"] == (100_000.0 - 110_000.0) / 110_000.0
    assert dd[3]["drawdown"] == 0.0  # new peak


def test_drawdown_series_empty() -> None:
    result = _make_result(equity_curve=[])
    assert ResearchDashboard.drawdown_series(result) == []


# ── rolling_sharpe ───────────────────────────────────────────────────────────


def test_rolling_sharpe_basic() -> None:
    n = 300
    start = date(2023, 1, 2)
    daily = [(start + timedelta(days=i), 0.001) for i in range(n)]
    rows = ResearchDashboard.rolling_sharpe(daily, window=252)

    assert len(rows) == n - 252 + 1
    # Constant returns → std = 0 → sharpe = 0
    for row in rows:
        assert row["sharpe"] == 0.0


def test_rolling_sharpe_insufficient_data() -> None:
    daily = [(date(2023, 1, 2) + timedelta(days=i), 0.001) for i in range(100)]
    assert ResearchDashboard.rolling_sharpe(daily, window=252) == []


def test_rolling_sharpe_varying_returns() -> None:
    n = 260
    start = date(2023, 1, 2)
    # Alternating positive/negative returns
    daily = [(start + timedelta(days=i), 0.01 if i % 2 == 0 else -0.005) for i in range(n)]
    rows = ResearchDashboard.rolling_sharpe(daily, window=252)

    assert len(rows) == n - 252 + 1
    for row in rows:
        assert isinstance(row["sharpe"], float)
        assert not math.isnan(float(row["sharpe"]))


def test_rolling_sharpe_dates_correct() -> None:
    n = 255
    start = date(2023, 1, 2)
    daily = [(start + timedelta(days=i), 0.001 * i) for i in range(n)]
    rows = ResearchDashboard.rolling_sharpe(daily, window=252)

    # First result date = date at index 251 (window-1)
    assert rows[0]["date"] == start + timedelta(days=251)
    assert rows[-1]["date"] == start + timedelta(days=n - 1)
