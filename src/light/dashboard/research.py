# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Research dashboard data layer — pure functions for generating report data."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from light.core.types import BacktestResult


class ResearchDashboard:
    """Generates research report data consumable by any frontend (e.g. Streamlit)."""

    @staticmethod
    def equity_curve_data(result: BacktestResult) -> list[dict[str, object]]:
        """Convert equity curve to plottable format with running drawdown."""
        if not result.equity_curve:
            return []

        rows: list[dict[str, object]] = []
        peak = result.equity_curve[0][1]
        for dt, equity in result.equity_curve:
            peak = max(peak, equity)
            dd = (equity - peak) / peak if peak != 0.0 else 0.0
            rows.append({"date": dt, "equity": equity, "drawdown": dd})
        return rows

    @staticmethod
    def monthly_returns_grid(result: BacktestResult) -> dict[int, dict[int, float]]:
        """Build year → month → return grid from monthly_returns 'YYYY-MM' keys."""
        grid: dict[int, dict[int, float]] = {}
        for key, ret in result.monthly_returns.items():
            year, month = int(key[:4]), int(key[5:7])
            grid.setdefault(year, {})[month] = ret
        return grid

    @staticmethod
    def trade_summary(result: BacktestResult) -> dict[str, object]:
        """Compute summary statistics from trade records."""
        trades = result.trades
        total = len(trades)
        if total == 0:
            return {
                "total_trades": 0,
                "win_rate": 0.0,
                "avg_pnl": 0.0,
                "best_trade": 0.0,
                "worst_trade": 0.0,
            }

        pnls = [t.gross_value for t in trades]
        wins = sum(1 for p in pnls if p > 0)
        return {
            "total_trades": total,
            "win_rate": wins / total,
            "avg_pnl": sum(pnls) / total,
            "best_trade": max(pnls),
            "worst_trade": min(pnls),
        }

    @staticmethod
    def drawdown_series(result: BacktestResult) -> list[dict[str, object]]:
        """Extract drawdown time-series from the equity curve."""
        if not result.equity_curve:
            return []

        rows: list[dict[str, object]] = []
        peak = result.equity_curve[0][1]
        for dt, equity in result.equity_curve:
            peak = max(peak, equity)
            dd = (equity - peak) / peak if peak != 0.0 else 0.0
            rows.append({"date": dt, "drawdown": dd})
        return rows

    @staticmethod
    def rolling_sharpe(
        daily_returns: list[tuple[date, float]],
        window: int = 252,
    ) -> list[dict[str, object]]:
        """Compute rolling annualised Sharpe ratio over *window* trading days."""
        if len(daily_returns) < window:
            return []

        rows: list[dict[str, object]] = []
        returns = [r for _, r in daily_returns]
        annualisation = math.sqrt(252)

        for i in range(window, len(returns) + 1):
            chunk = returns[i - window : i]
            mean = sum(chunk) / window
            var = sum((r - mean) ** 2 for r in chunk) / window
            std = math.sqrt(var)
            sharpe = (mean / std * annualisation) if std > 1e-12 else 0.0
            rows.append({"date": daily_returns[i - 1][0], "sharpe": sharpe})
        return rows
