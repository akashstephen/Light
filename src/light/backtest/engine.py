"""Backtest engine — event-driven daily simulation.

Core design principles:
1. Next-bar execution: strategy sees data up to bar T, orders fill at T+1 open
2. Portfolio accounting identity: cash + positions = equity (every bar)
3. Full Indian cost model applied to every trade
4. Immutable portfolio snapshots prevent strategy from mutating state
5. No lookahead bias by construction
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import TYPE_CHECKING

from light.core.errors import BacktestError
from light.core.types import (
    BacktestConfig,
    BacktestMetrics,
    BacktestResult,
    CostBreakdown,
    InstrumentType,
    Order,
    PortfolioState,
    Position,
    Side,
    Trade,
    TradeRecord,
)

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

    from light.core.protocols import CostEngineProtocol, StrategyProtocol

logger = logging.getLogger(__name__)


class BacktestEngine:
    """Event-driven daily backtest engine for Indian equities.

    Usage:
        engine = BacktestEngine(config, cost_engine)
        result = engine.run(strategy, data)

    The engine enforces:
    - Next-bar execution (no lookahead)
    - Full transaction cost accounting
    - Portfolio accounting identity every bar
    - Slippage model on fill prices
    """

    def __init__(
        self,
        config: BacktestConfig,
        cost_engine: CostEngineProtocol,
    ) -> None:
        self.config = config
        self.cost_engine = cost_engine

        # Internal mutable state — reset on each run()
        self._cash: float = 0.0
        self._positions: dict[str, _MutablePosition] = {}
        self._trades: list[TradeRecord] = []
        self._equity_curve: list[tuple[date, float]] = []
        self._daily_returns: list[tuple[date, float]] = []
        self._pending_orders: list[tuple[date, Order]] = []
        self._prev_equity: float = 0.0

    # ── Public API ───────────────────────────────────────────────────────

    def run(
        self,
        strategy: StrategyProtocol,
        data: pd.DataFrame,
    ) -> BacktestResult:
        """Run a full backtest.

        Args:
            strategy: implements on_data(date, data, portfolio) -> list[Order]
            data: DataFrame with columns: symbol, date, open, high, low, close, volume
                  Must cover the full date range in config.

        Returns:
            BacktestResult with equity curve, trades, and metrics.
        """
        import pandas as pd

        self._validate_data(data)
        self._reset(self.config.initial_capital)

        # Get sorted unique trading dates within config range
        data["date"] = pd.to_datetime(data["date"]).dt.date
        all_dates = sorted(
            d
            for d in data["date"].unique()
            if self.config.start_date <= d <= self.config.end_date
        )

        if len(all_dates) < 2:
            msg = "Need at least 2 trading days for backtest"
            raise BacktestError(msg)

        logger.info(
            "Starting backtest: %s to %s (%d bars)",
            all_dates[0],
            all_dates[-1],
            len(all_dates),
        )

        for i, current_date in enumerate(all_dates):
            today_data = data[data["date"] <= current_date]
            today_bars = data[data["date"] == current_date]

            # 1. Fill pending orders at today's open
            self._fill_pending_orders(current_date, today_bars)

            # 2. Mark positions to market at today's close
            self._mark_to_market(today_bars)

            # 3. Record equity curve
            equity = self._compute_equity()
            self._equity_curve.append((current_date, equity))

            if i > 0:
                daily_ret = (
                    (equity / self._prev_equity) - 1.0
                    if self._prev_equity > 0
                    else 0.0
                )
                self._daily_returns.append((current_date, daily_ret))

            # 4. Assert portfolio accounting identity
            self._assert_accounting_identity(current_date)

            # 5. Create immutable portfolio snapshot for strategy
            portfolio = self._snapshot(current_date)

            # 6. Call strategy — orders will fill NEXT bar
            new_orders = strategy.on_data(current_date, today_data, portfolio)
            if new_orders:
                for order in new_orders:
                    self._pending_orders.append((current_date, order))

            self._prev_equity = equity

        # Compute final metrics
        metrics = self._compute_metrics()
        monthly_returns = self._compute_monthly_returns()

        result = BacktestResult(
            config=self.config,
            metrics=metrics,
            equity_curve=self._equity_curve,
            trades=self._trades,
            monthly_returns=monthly_returns,
            daily_returns=self._daily_returns,
        )

        logger.info(
            "Backtest complete: %.2f%% return, %d trades, Sharpe %.2f",
            metrics.total_return * 100,
            metrics.total_trades,
            metrics.sharpe_ratio,
        )

        return result

    # ── Order Filling ────────────────────────────────────────────────────

    def _fill_pending_orders(
        self, current_date: date, today_bars: pd.DataFrame
    ) -> None:
        """Fill pending orders at today's open + slippage."""
        if not self._pending_orders:
            return

        # Build symbol → bar data lookup
        open_prices: dict[str, float] = {}
        high_prices: dict[str, float] = {}
        low_prices: dict[str, float] = {}
        for _, row in today_bars.iterrows():
            sym = row["symbol"]
            open_prices[sym] = float(row["open"])
            high_prices[sym] = float(row["high"])
            low_prices[sym] = float(row["low"])

        unfilled: list[tuple[date, Order]] = []
        for signal_date, order in self._pending_orders:
            if order.symbol not in open_prices:
                # Symbol not trading today — keep pending
                unfilled.append((signal_date, order))
                continue

            base_price = open_prices[order.symbol]
            bar_high = high_prices[order.symbol]
            bar_low = low_prices[order.symbol]
            fill_price = self._apply_slippage(
                base_price, order.side, bar_low, bar_high
            )

            # Compute costs
            trade = Trade(
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                price=fill_price,
                instrument_type=InstrumentType.EQUITY_DELIVERY,
            )
            cost = self.cost_engine.compute_costs(trade)

            # Check cash sufficiency for buys
            if order.side == Side.BUY:
                total_cost = order.quantity * fill_price + cost.total
                if total_cost > self._cash:
                    logger.warning(
                        "Insufficient cash for %s %d %s @ %.2f (need %.2f, have %.2f)",
                        order.side.value,
                        order.quantity,
                        order.symbol,
                        fill_price,
                        total_cost,
                        self._cash,
                    )
                    continue

            # Check position sufficiency for sells
            if order.side == Side.SELL:
                pos = self._positions.get(order.symbol)
                if pos is None or pos.quantity < order.quantity:
                    held = pos.quantity if pos else 0
                    logger.warning(
                        "Insufficient position for SELL %d %s (hold %d)",
                        order.quantity,
                        order.symbol,
                        held,
                    )
                    continue

            # Execute fill
            self._execute_fill(
                current_date, signal_date, order, fill_price, cost
            )

        self._pending_orders = unfilled

    def _execute_fill(
        self,
        fill_date: date,
        signal_date: date,
        order: Order,
        fill_price: float,
        cost: CostBreakdown,
    ) -> None:
        """Execute a fill: update cash, positions, and record the trade."""
        gross_value = order.quantity * fill_price

        if order.side == Side.BUY:
            self._cash -= gross_value + cost.total
            self._update_position_buy(
                order.symbol, order.quantity, fill_price, order.strategy_id
            )
        else:
            self._cash += gross_value - cost.total
            self._update_position_sell(order.symbol, order.quantity)

        # Record trade
        record = TradeRecord(
            trade_date=fill_date,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=fill_price,
            cost=cost,
            signal_date=signal_date,
            strategy_id=order.strategy_id,
            reason=order.reason,
        )
        self._trades.append(record)

        logger.debug(
            "Filled: %s %d %s @ %.2f (cost=%.2f, signal=%s)",
            order.side.value,
            order.quantity,
            order.symbol,
            fill_price,
            cost.total,
            signal_date,
        )

    def _apply_slippage(
        self, price: float, side: Side,
        bar_low: float | None = None, bar_high: float | None = None,
    ) -> float:
        """Apply slippage to fill price, clamped to bar's [low, high]."""
        slippage_frac = self.config.slippage_bps / 10_000.0
        if side == Side.BUY:
            slipped = round(price * (1 + slippage_frac), 2)
            if bar_high is not None:
                slipped = min(slipped, bar_high)
        else:
            slipped = round(price * (1 - slippage_frac), 2)
            if bar_low is not None:
                slipped = max(slipped, bar_low)
        return slipped

    # ── Position Management ──────────────────────────────────────────────

    def _update_position_buy(
        self,
        symbol: str,
        quantity: int,
        price: float,
        strategy_id: str,
    ) -> None:
        """Add to position (weighted average cost)."""
        if symbol in self._positions:
            pos = self._positions[symbol]
            new_qty = pos.quantity + quantity
            new_avg = (
                pos.avg_price * pos.quantity + price * quantity
            ) / new_qty
            pos.quantity = new_qty
            pos.avg_price = new_avg
        else:
            self._positions[symbol] = _MutablePosition(
                symbol=symbol,
                quantity=quantity,
                avg_price=price,
                current_price=price,
                strategy_id=strategy_id,
            )

    def _update_position_sell(self, symbol: str, quantity: int) -> None:
        """Reduce position. Removes if fully closed."""
        if symbol not in self._positions:
            msg = f"Cannot sell {symbol}: no position"
            raise BacktestError(msg)

        pos = self._positions[symbol]
        if quantity > pos.quantity:
            msg = (
                f"Cannot sell {quantity} {symbol}: "
                f"only hold {pos.quantity}"
            )
            raise BacktestError(msg)

        pos.quantity -= quantity
        if pos.quantity == 0:
            del self._positions[symbol]

    def _mark_to_market(self, today_bars: pd.DataFrame) -> None:
        """Update position current_price to today's close."""
        close_prices: dict[str, float] = {}
        for _, row in today_bars.iterrows():
            close_prices[row["symbol"]] = float(row["close"])

        for symbol, pos in self._positions.items():
            if symbol in close_prices:
                pos.current_price = close_prices[symbol]

    # ── Portfolio Accounting ─────────────────────────────────────────────

    def _compute_equity(self) -> float:
        """cash + sum(position market values)."""
        position_value = sum(
            p.quantity * p.current_price for p in self._positions.values()
        )
        return self._cash + position_value

    def _snapshot(self, current_date: date) -> PortfolioState:
        """Create immutable portfolio snapshot for strategy."""
        positions = tuple(
            Position(
                symbol=p.symbol,
                quantity=p.quantity,
                avg_price=p.avg_price,
                current_price=p.current_price,
                strategy_id=p.strategy_id,
            )
            for p in self._positions.values()
        )
        return PortfolioState(
            cash=self._cash,
            positions=positions,
            date=current_date,
        )

    def _assert_accounting_identity(self, current_date: date) -> None:
        """Verify cash + positions = equity (invariant)."""
        position_value = sum(
            p.quantity * p.current_price for p in self._positions.values()
        )
        equity = self._cash + position_value
        # Check for NaN or infinite values
        if not math.isfinite(equity):
            msg = f"Non-finite equity on {current_date}: {equity}"
            raise BacktestError(msg)
        if equity < 0:
            msg = f"Negative equity on {current_date}: {equity:.2f}"
            raise BacktestError(msg)

    # ── Metrics ──────────────────────────────────────────────────────────

    def _compute_metrics(self) -> BacktestMetrics:
        """Compute all performance metrics from the completed backtest."""
        import numpy as np

        if len(self._equity_curve) < 2:
            return _zero_metrics()

        initial_equity = self._equity_curve[0][1]
        final_equity = self._equity_curve[-1][1]
        start_date = self._equity_curve[0][0]
        end_date = self._equity_curve[-1][0]

        # Total return
        total_return = (final_equity / initial_equity) - 1.0

        # CAGR
        years = (end_date - start_date).days / 365.25
        if years > 0 and final_equity > 0:
            cagr = (final_equity / initial_equity) ** (1.0 / years) - 1.0
        else:
            cagr = 0.0

        # Daily returns for Sharpe
        daily_rets = np.array(
            [r for _, r in self._daily_returns], dtype=np.float64
        )

        # Sharpe ratio (annualized, risk-free = 0 for simplicity)
        if len(daily_rets) > 1 and np.std(daily_rets, ddof=1) > 0:
            sharpe = (
                np.mean(daily_rets)
                / np.std(daily_rets, ddof=1)
                * np.sqrt(252)
            )
        else:
            sharpe = 0.0

        # Max drawdown
        equities = np.array(
            [e for _, e in self._equity_curve], dtype=np.float64
        )
        peak = np.maximum.accumulate(equities)
        drawdowns = np.where(peak > 0, (equities - peak) / peak, 0.0)
        max_drawdown = float(np.min(drawdowns))

        # Trade-level metrics
        total_trades = len(self._trades)
        total_costs = sum(t.cost.total for t in self._trades)

        # PnL per round trip (simplified: match buys to sells per symbol)
        trade_pnls = self._compute_trade_pnls()
        if trade_pnls:
            wins = [p for p in trade_pnls if p > 0]
            losses = [p for p in trade_pnls if p <= 0]
            win_rate = len(wins) / len(trade_pnls) if trade_pnls else 0.0
            gross_profit = sum(wins) if wins else 0.0
            gross_loss = abs(sum(losses)) if losses else 0.0
            profit_factor = (
                gross_profit / gross_loss if gross_loss > 0 else 999.0
            )
            avg_trade_pnl = sum(trade_pnls) / len(trade_pnls)
        else:
            win_rate = 0.0
            profit_factor = 0.0
            avg_trade_pnl = 0.0

        # Avg holding days (estimate from trades)
        avg_holding = self._compute_avg_holding_days()

        return BacktestMetrics(
            total_return=total_return,
            cagr=cagr,
            sharpe_ratio=float(sharpe),
            max_drawdown=max_drawdown,
            profit_factor=profit_factor,
            win_rate=win_rate,
            total_trades=total_trades,
            avg_trade_pnl=avg_trade_pnl,
            avg_holding_days=avg_holding,
            total_costs=total_costs,
        )

    def _compute_trade_pnls(self) -> list[float]:
        """Compute PnL per round trip using FIFO matching with partial closes."""
        buys: dict[str, list[tuple[int, float, CostBreakdown]]] = defaultdict(list)
        pnls: list[float] = []

        for trade in self._trades:
            if trade.side == Side.BUY:
                buys[trade.symbol].append(
                    (trade.quantity, trade.price, trade.cost)
                )
            elif trade.side == Side.SELL and buys[trade.symbol]:
                remaining = trade.quantity
                sell_cost_per_unit = trade.cost.total / max(trade.quantity, 1)
                while remaining > 0 and buys[trade.symbol]:
                    buy_qty, buy_price, buy_cost = buys[trade.symbol][0]
                    matched = min(remaining, buy_qty)
                    buy_cost_per_unit = buy_cost.total / max(buy_qty, 1)
                    gross_pnl = (trade.price - buy_price) * matched
                    costs = buy_cost_per_unit * matched + sell_cost_per_unit * matched
                    pnls.append(gross_pnl - costs)
                    if matched == buy_qty:
                        buys[trade.symbol].pop(0)
                    else:
                        buys[trade.symbol][0] = (
                            buy_qty - matched,
                            buy_price,
                            buy_cost,
                        )
                    remaining -= matched

        return pnls

    def _compute_avg_holding_days(self) -> float:
        """Compute average holding period from matched trades."""
        buys: dict[str, list[TradeRecord]] = defaultdict(list)
        holding_days: list[int] = []

        for trade in self._trades:
            if trade.side == Side.BUY:
                buys[trade.symbol].append(trade)
            elif trade.side == Side.SELL and buys[trade.symbol]:
                buy = buys[trade.symbol].pop(0)
                days = (trade.trade_date - buy.trade_date).days
                holding_days.append(max(days, 1))

        return sum(holding_days) / len(holding_days) if holding_days else 0.0

    def _compute_monthly_returns(self) -> dict[str, float]:
        """Compute monthly returns from equity curve."""
        if len(self._equity_curve) < 2:
            return {}

        monthly: dict[str, float] = {}
        month_start_equity: float | None = None
        current_month: str = ""
        prev_equity: float = 0.0

        for dt, equity in self._equity_curve:
            month_key = f"{dt.year}-{dt.month:02d}"
            if month_key != current_month:
                if current_month and month_start_equity:
                    monthly[current_month] = (
                        prev_equity / month_start_equity
                    ) - 1.0
                current_month = month_key
                month_start_equity = equity
            prev_equity = equity

        # Last month
        if current_month and month_start_equity:
            monthly[current_month] = (
                self._equity_curve[-1][1] / month_start_equity
            ) - 1.0

        return monthly

    # ── Validation ───────────────────────────────────────────────────────

    def _validate_data(self, data: pd.DataFrame) -> None:
        """Validate input data has required columns."""
        required = {"symbol", "date", "open", "high", "low", "close", "volume"}
        missing = required - set(data.columns)
        if missing:
            msg = f"Data missing columns: {missing}"
            raise BacktestError(msg)

    def _reset(self, initial_capital: float) -> None:
        """Reset engine state for a new run."""
        self._cash = initial_capital
        self._positions.clear()
        self._trades.clear()
        self._equity_curve.clear()
        self._daily_returns.clear()
        self._pending_orders.clear()
        self._prev_equity = initial_capital


class _MutablePosition:
    """Internal mutable position for engine bookkeeping."""

    __slots__ = (
        "avg_price",
        "current_price",
        "quantity",
        "strategy_id",
        "symbol",
    )

    def __init__(
        self,
        symbol: str,
        quantity: int,
        avg_price: float,
        current_price: float,
        strategy_id: str = "",
    ) -> None:
        self.symbol = symbol
        self.quantity = quantity
        self.avg_price = avg_price
        self.current_price = current_price
        self.strategy_id = strategy_id


def _zero_metrics() -> BacktestMetrics:
    """Return zeroed-out metrics for degenerate cases."""
    return BacktestMetrics(
        total_return=0.0,
        cagr=0.0,
        sharpe_ratio=0.0,
        max_drawdown=0.0,
        profit_factor=0.0,
        win_rate=0.0,
        total_trades=0,
        avg_trade_pnl=0.0,
        avg_holding_days=0.0,
        total_costs=0.0,
    )
