# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Execution dashboard data layer — pure functions for portfolio monitoring."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from light.core.types import Position, TradeRecord


class ExecutionDashboard:
    """Generates execution/portfolio monitoring data consumable by any frontend."""

    @staticmethod
    def position_summary(
        positions: list[Position],
        prices: dict[str, float],
    ) -> list[dict[str, object]]:
        """Summarise each position using live prices.

        Falls back to position.current_price when a symbol is absent from *prices*.
        """
        rows: list[dict[str, object]] = []
        for pos in positions:
            cur = prices.get(pos.symbol, pos.current_price)
            market_value = pos.quantity * cur
            unrealized_pnl = pos.quantity * (cur - pos.avg_price)
            cost_basis = pos.quantity * pos.avg_price
            pnl_pct = (unrealized_pnl / cost_basis * 100.0) if cost_basis != 0.0 else 0.0
            rows.append(
                {
                    "symbol": pos.symbol,
                    "quantity": pos.quantity,
                    "avg_price": pos.avg_price,
                    "current_price": cur,
                    "market_value": market_value,
                    "unrealized_pnl": unrealized_pnl,
                    "pnl_pct": pnl_pct,
                }
            )
        return rows

    @staticmethod
    def order_history(trades: list[TradeRecord]) -> list[dict[str, object]]:
        """Flatten trade records into a tabular format."""
        rows: list[dict[str, object]] = []
        for t in trades:
            rows.append(
                {
                    "trade_date": t.trade_date,
                    "symbol": t.symbol,
                    "side": t.side.value,
                    "quantity": t.quantity,
                    "price": t.price,
                    "gross_value": t.gross_value,
                    "net_value": t.net_value,
                    "total_cost": t.cost.total,
                    "signal_date": t.signal_date,
                    "strategy_id": t.strategy_id,
                    "reason": t.reason,
                }
            )
        return rows

    @staticmethod
    def daily_pnl(equity_curve: list[tuple[date, float]]) -> list[dict[str, object]]:
        """Compute daily and cumulative P&L from an equity curve."""
        if not equity_curve:
            return []

        rows: list[dict[str, object]] = []
        cumulative = 0.0
        prev = equity_curve[0][1]

        for i, (dt, equity) in enumerate(equity_curve):
            daily = 0.0 if i == 0 else equity - prev
            cumulative += daily
            rows.append({"date": dt, "pnl": daily, "cumulative_pnl": cumulative})
            prev = equity

        return rows

    @staticmethod
    def risk_summary(positions: list[Position], total_equity: float) -> dict[str, object]:
        """Compute portfolio-level risk metrics."""
        if not positions:
            return {
                "gross_exposure": 0.0,
                "net_exposure": 0.0,
                "concentration_pct": 0.0,
                "number_of_positions": 0,
            }

        market_values = [p.market_value for p in positions]
        abs_values = [abs(mv) for mv in market_values]

        gross_exposure = sum(abs_values)
        net_exposure = sum(market_values)
        top_position = max(abs_values)
        concentration = (top_position / gross_exposure * 100.0) if gross_exposure != 0.0 else 0.0

        return {
            "gross_exposure": gross_exposure,
            "net_exposure": net_exposure,
            "concentration_pct": concentration,
            "number_of_positions": len(positions),
        }

    @staticmethod
    def cost_breakdown(trades: list[TradeRecord]) -> dict[str, object]:
        """Aggregate transaction costs across all trades."""

        costs = [t.cost for t in trades]
        brokerage = sum(c.brokerage for c in costs)
        stt = sum(c.stt for c in costs)
        exchange_txn_fee = sum(c.exchange_txn_fee for c in costs)
        gst = sum(c.gst for c in costs)
        stamp_duty = sum(c.stamp_duty for c in costs)
        sebi_fee = sum(c.sebi_fee for c in costs)

        return {
            "brokerage": brokerage,
            "stt": stt,
            "exchange_txn_fee": exchange_txn_fee,
            "gst": gst,
            "stamp_duty": stamp_duty,
            "sebi_fee": sebi_fee,
            "total": brokerage + stt + exchange_txn_fee + gst + stamp_duty + sebi_fee,
        }
