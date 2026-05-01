# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for ExecutionDashboard — execution/portfolio monitoring data layer."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.types import CostBreakdown, Position, Side, TradeRecord
from light.dashboard.execution import ExecutionDashboard

# ── Fixtures ────────────────────────────────────────────────────────────────


def _cost(
    brokerage: float = 20.0,
    stt: float = 12.5,
    exchange: float = 3.0,
    gst: float = 4.14,
    stamp: float = 1.5,
    sebi: float = 0.15,
) -> CostBreakdown:
    return CostBreakdown(
        brokerage=brokerage,
        stt=stt,
        exchange_txn_fee=exchange,
        gst=gst,
        stamp_duty=stamp,
        sebi_fee=sebi,
    )


@pytest.fixture()
def positions() -> list[Position]:
    return [
        Position("RELIANCE", 10, 2400.0, 2500.0, "strat_a"),
        Position("TCS", 5, 3500.0, 3400.0, "strat_b"),
    ]


@pytest.fixture()
def trades() -> list[TradeRecord]:
    d1 = date(2024, 1, 15)
    d2 = date(2024, 1, 16)
    return [
        TradeRecord(d1, "RELIANCE", Side.BUY, 10, 2400.0, _cost(), d1, "strat_a", "entry"),
        TradeRecord(
            d2, "TCS", Side.SELL, 5, 3500.0,
            _cost(10.0, 8.0, 2.0, 2.16, 1.0, 0.10), d2, "strat_b", "exit",
        ),
    ]


@pytest.fixture()
def equity_curve() -> list[tuple[date, float]]:
    return [
        (date(2024, 1, 1), 100_000.0),
        (date(2024, 1, 2), 101_000.0),
        (date(2024, 1, 3), 100_500.0),
        (date(2024, 1, 4), 102_000.0),
    ]


# ── position_summary ────────────────────────────────────────────────────────


class TestPositionSummary:
    def test_uses_live_prices(self, positions: list[Position]) -> None:
        prices = {"RELIANCE": 2600.0, "TCS": 3300.0}
        rows = ExecutionDashboard.position_summary(positions, prices)
        assert len(rows) == 2
        assert rows[0]["current_price"] == 2600.0
        assert rows[0]["market_value"] == 10 * 2600.0

    def test_falls_back_to_position_price(self, positions: list[Position]) -> None:
        rows = ExecutionDashboard.position_summary(positions, {})
        assert rows[0]["current_price"] == 2500.0
        assert rows[1]["current_price"] == 3400.0

    def test_pnl_calculation(self, positions: list[Position]) -> None:
        prices = {"RELIANCE": 2500.0, "TCS": 3400.0}
        rows = ExecutionDashboard.position_summary(positions, prices)
        # RELIANCE: 10 * (2500 - 2400) = 1000
        assert rows[0]["unrealized_pnl"] == pytest.approx(1000.0)
        assert rows[0]["pnl_pct"] == pytest.approx(1000.0 / (10 * 2400.0) * 100.0)
        # TCS: 5 * (3400 - 3500) = -500
        assert rows[1]["unrealized_pnl"] == pytest.approx(-500.0)

    def test_empty_positions(self) -> None:
        assert ExecutionDashboard.position_summary([], {}) == []


# ── order_history ────────────────────────────────────────────────────────────


class TestOrderHistory:
    def test_flattens_all_fields(self, trades: list[TradeRecord]) -> None:
        rows = ExecutionDashboard.order_history(trades)
        assert len(rows) == 2
        r = rows[0]
        assert r["symbol"] == "RELIANCE"
        assert r["side"] == "BUY"
        assert r["quantity"] == 10
        assert r["price"] == 2400.0
        assert r["strategy_id"] == "strat_a"
        assert r["reason"] == "entry"
        assert "gross_value" in r
        assert "net_value" in r
        assert "total_cost" in r

    def test_empty_trades(self) -> None:
        assert ExecutionDashboard.order_history([]) == []


# ── daily_pnl ────────────────────────────────────────────────────────────────


class TestDailyPnl:
    def test_daily_and_cumulative(self, equity_curve: list[tuple[date, float]]) -> None:
        rows = ExecutionDashboard.daily_pnl(equity_curve)
        assert len(rows) == 4
        assert rows[0]["pnl"] == pytest.approx(0.0)
        assert rows[0]["cumulative_pnl"] == pytest.approx(0.0)
        assert rows[1]["pnl"] == pytest.approx(1000.0)
        assert rows[1]["cumulative_pnl"] == pytest.approx(1000.0)
        assert rows[2]["pnl"] == pytest.approx(-500.0)
        assert rows[2]["cumulative_pnl"] == pytest.approx(500.0)
        assert rows[3]["pnl"] == pytest.approx(1500.0)
        assert rows[3]["cumulative_pnl"] == pytest.approx(2000.0)

    def test_empty_curve(self) -> None:
        assert ExecutionDashboard.daily_pnl([]) == []


# ── risk_summary ─────────────────────────────────────────────────────────────


class TestRiskSummary:
    def test_basic_risk(self, positions: list[Position]) -> None:
        total_equity = 100_000.0
        result = ExecutionDashboard.risk_summary(positions, total_equity)
        # RELIANCE mv = 25000, TCS mv = 17000
        assert result["gross_exposure"] == pytest.approx(42_000.0)
        assert result["net_exposure"] == pytest.approx(42_000.0)
        assert result["concentration_pct"] == pytest.approx(25_000.0 / 42_000.0 * 100.0)
        assert result["number_of_positions"] == 2

    def test_empty_positions(self) -> None:
        result = ExecutionDashboard.risk_summary([], 100_000.0)
        assert result["number_of_positions"] == 0
        assert result["gross_exposure"] == 0.0


# ── cost_breakdown ───────────────────────────────────────────────────────────


class TestCostBreakdown:
    def test_aggregates_costs(self, trades: list[TradeRecord]) -> None:
        result = ExecutionDashboard.cost_breakdown(trades)
        # Trade 1: 20+12.5+3+4.14+1.5+0.15 = 41.29
        # Trade 2: 10+8+2+2.16+1+0.10 = 23.26
        assert result["brokerage"] == pytest.approx(30.0)
        assert result["stt"] == pytest.approx(20.5)
        assert result["total"] == pytest.approx(41.29 + 23.26)

    def test_empty_trades(self) -> None:
        result = ExecutionDashboard.cost_breakdown([])
        assert result["total"] == pytest.approx(0.0)
        assert result["brokerage"] == pytest.approx(0.0)
