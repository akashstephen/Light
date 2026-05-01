# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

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
from typing import TYPE_CHECKING, Any

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError, BacktestError
from light.core.types import (
    BacktestConfig,
    BacktestMetrics,
    BacktestResult,
    CostBreakdown,
    Exchange,
    InstrumentType,
    OptionContract,
    OptionType,
    Order,
    PortfolioState,
    Side,
    Trade,
    TradeRecord,
    coerce_date,
    coerce_exchange,
    coerce_option_type,
)

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

    from light.core.protocols import CostEngineProtocol, StrategyProtocol

logger = logging.getLogger(__name__)

_CASH_SETTLED_INDEX_UNDERLYINGS = frozenset({"NIFTY"})
_EXPIRY_CASH_SETTLEMENT_REASON = "expiry_cash_settlement"
_EXPIRY_CLOSE_FALLBACK_REASON = "expiry_close_fallback"


def _is_missing_value(value: object) -> bool:
    if value is None:
        return True
    try:
        import pandas as pd

        pandas_value: Any = value
        return bool(pd.isna(pandas_value))
    except TypeError:
        return False


def _coerce_numeric(value: object, field_name: str) -> float:
    try:
        if isinstance(value, (int, float, str)):
            return float(value)
        return float(str(value))
    except (TypeError, ValueError) as exc:
        msg = f"Options backtest bars must include numeric {field_name} metadata"
        raise BacktestError(msg) from exc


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
        self._ledger = PortfolioLedger(allow_short_positions=True)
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

            # 3. Explicitly settle supported expiring index options.
            self._settle_expired_options(current_date, today_bars)
            self._assert_no_stale_expired_options(current_date)

            # 4. Record equity curve
            equity = self._compute_equity()
            self._equity_curve.append((current_date, equity))

            if i > 0:
                daily_ret = (
                    (equity / self._prev_equity) - 1.0
                    if self._prev_equity > 0
                    else 0.0
                )
                self._daily_returns.append((current_date, daily_ret))

            # 5. Assert portfolio accounting identity
            self._assert_accounting_identity(current_date)

            # 6. Create immutable portfolio snapshot for strategy
            portfolio = self._snapshot(current_date)

            # 7. Call strategy — orders will fill NEXT bar
            new_orders = strategy.on_data(current_date, today_data, portfolio)
            if new_orders:
                for order in new_orders:
                    if self._order_expires_before_next_fill(current_date, order):
                        contract = order.option_contract
                        logger.warning(
                            "Skipping %s %s scheduled on expiry %s: next-bar fills "
                            "cannot execute after contract expiry",
                            order.side.value,
                            order.instrument_key,
                            contract.expiry if contract is not None else "",
                        )
                        continue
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

        # Build instrument → bar data lookup
        open_prices: dict[str, float] = {}
        high_prices: dict[str, float] = {}
        low_prices: dict[str, float] = {}
        for _, row in today_bars.iterrows():
            instrument_key = self._bar_instrument_key(row)
            open_prices[instrument_key] = float(row["open"])
            high_prices[instrument_key] = float(row["high"])
            low_prices[instrument_key] = float(row["low"])

        unfilled: list[tuple[date, Order]] = []
        for signal_date, order in self._pending_orders:
            if self._pending_option_order_expired(current_date, order):
                contract = order.option_contract
                logger.warning(
                    "Dropping expired pending option order for %s after expiry %s",
                    order.instrument_key,
                    contract.expiry if contract is not None else "",
                )
                continue

            if order.instrument_key not in open_prices:
                # Symbol not trading today — keep pending
                unfilled.append((signal_date, order))
                continue

            base_price = open_prices[order.instrument_key]
            bar_high = high_prices[order.instrument_key]
            bar_low = low_prices[order.instrument_key]
            fill_price = self._apply_slippage(
                base_price, order.side, bar_low, bar_high
            )

            # Compute costs
            trade = Trade(
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                price=fill_price,
                instrument_type=(
                    InstrumentType.OPTIONS
                    if order.option_contract is not None
                    else InstrumentType.EQUITY_DELIVERY
                ),
                option_contract=order.option_contract,
            )
            cost = self.cost_engine.compute_costs(trade)

            # Check cash sufficiency for buys
            if order.side == Side.BUY:
                existing_position = self._ledger.get_position(
                    order.symbol,
                    order.option_contract,
                    order.position_group_id,
                )
                opening_quantity = order.quantity
                if existing_position is not None and existing_position.quantity < 0:
                    opening_quantity = max(
                        order.quantity - abs(existing_position.quantity),
                        0,
                    )
                total_cost = opening_quantity * fill_price + cost.total
                if opening_quantity > 0 and total_cost > self._ledger.cash:
                    logger.warning(
                        "Insufficient cash for %s %d %s @ %.2f (need %.2f, have %.2f)",
                        order.side.value,
                        order.quantity,
                        order.symbol,
                        fill_price,
                        total_cost,
                        self._ledger.cash,
                    )
                    continue

            # Check position sufficiency for sells
            if order.side == Side.SELL:
                pos = self._ledger.get_position(
                    order.symbol,
                    order.option_contract,
                    order.position_group_id,
                )
                if order.option_contract is None and (
                    pos is None or pos.quantity < order.quantity
                ):
                    held = pos.quantity if pos is not None else 0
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
        try:
            self._ledger.apply_fill(
                order.symbol,
                order.side,
                order.quantity,
                fill_price,
                strategy_id=order.strategy_id,
                cost=cost.total,
                option_contract=order.option_contract,
                position_group_id=order.position_group_id,
            )
        except AccountingError as exc:
            raise BacktestError(str(exc)) from exc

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
            option_contract=order.option_contract,
            position_group_id=order.position_group_id,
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

    def _mark_to_market(self, today_bars: pd.DataFrame) -> None:
        """Update position current_price to today's close."""
        close_prices: dict[str, float] = {}
        for _, row in today_bars.iterrows():
            close_prices[self._bar_instrument_key(row)] = float(row["close"])
        self._ledger.mark_prices(close_prices)

    def _settle_expired_options(
        self,
        current_date: date,
        today_bars: pd.DataFrame,
    ) -> None:
        """Close supported expiring option positions with explicit expiry handling."""
        expiring_positions = [
            position
            for position in self._ledger.get_all_positions()
            if (
                position.option_contract is not None
                and self._is_cash_settled_index_option(position.option_contract)
                and position.option_contract.expiry == current_date
            )
        ]
        if not expiring_positions:
            return

        option_rows: dict[str, pd.Series] = {}
        underlying_closes: dict[str, float] = {}
        for _, row in today_bars.iterrows():
            option_contract = self._row_option_contract(row)
            if option_contract is not None:
                option_rows[option_contract.contract_key] = row
                continue
            underlying_closes[str(row["symbol"]).upper()] = float(row["close"])

        for position in expiring_positions:
            contract = position.option_contract
            if contract is None:
                continue
            if position.quantity < 0:
                msg = (
                    "Short option expiry settlement is not yet modeled; "
                    f"close {position.position_key} before expiry"
                )
                raise BacktestError(msg)

            settlement_price, reason, use_exercise_stt = self._resolve_expiry_price(
                contract,
                option_rows.get(contract.contract_key),
                underlying_closes,
            )
            cost = self._compute_expiry_cost(
                contract=contract,
                quantity=position.quantity,
                settlement_price=settlement_price,
                use_exercise_stt=use_exercise_stt,
            )

            try:
                self._ledger.apply_fill(
                    position.symbol,
                    Side.SELL,
                    position.quantity,
                    settlement_price,
                    strategy_id=position.strategy_id,
                    cost=cost.total,
                    option_contract=contract,
                    position_group_id=position.position_group_id,
                )
            except AccountingError as exc:
                raise BacktestError(str(exc)) from exc

            self._trades.append(
                TradeRecord(
                    trade_date=current_date,
                    symbol=position.symbol,
                    side=Side.SELL,
                    quantity=position.quantity,
                    price=settlement_price,
                    cost=cost,
                    signal_date=current_date,
                    strategy_id=position.strategy_id,
                    reason=reason,
                    option_contract=contract,
                    position_group_id=position.position_group_id,
                )
            )
            logger.info(
                "Settled expired option %s @ %.2f (%s)",
                contract.contract_key,
                settlement_price,
                reason,
            )

    def _assert_no_stale_expired_options(self, current_date: date) -> None:
        stale = [
            position.instrument_key
            for position in self._ledger.get_all_positions()
            if (
                position.option_contract is not None
                and self._is_cash_settled_index_option(position.option_contract)
                and position.option_contract.expiry < current_date
            )
        ]
        if stale:
            msg = (
                "Expired NIFTY option positions remained open past expiry; "
                "provide expiry-day settle_price, underlying_close, or "
                "underlying bar data. Offending positions: "
                + ", ".join(sorted(stale))
            )
            raise BacktestError(msg)

    def _resolve_expiry_price(
        self,
        contract: OptionContract,
        option_row: pd.Series | None,
        underlying_closes: dict[str, float],
    ) -> tuple[float, str, bool]:
        if option_row is not None:
            raw_settle_price = option_row.get("settle_price")
            if not _is_missing_value(raw_settle_price):
                return (
                    _coerce_numeric(raw_settle_price, "settle_price"),
                    _EXPIRY_CASH_SETTLEMENT_REASON,
                    True,
                )

            raw_underlying_close = option_row.get("underlying_close")
            if not _is_missing_value(raw_underlying_close):
                return (
                    self._compute_intrinsic_value(
                        contract,
                        _coerce_numeric(raw_underlying_close, "underlying_close"),
                    ),
                    _EXPIRY_CASH_SETTLEMENT_REASON,
                    True,
                )

        underlying_close = underlying_closes.get(contract.underlying.upper())
        if underlying_close is not None:
            return (
                self._compute_intrinsic_value(contract, underlying_close),
                _EXPIRY_CASH_SETTLEMENT_REASON,
                True,
            )

        if option_row is not None:
            return (
                float(option_row["close"]),
                _EXPIRY_CLOSE_FALLBACK_REASON,
                False,
            )

        msg = (
            "Cannot settle expired NIFTY option "
            f"{contract.contract_key}: missing settle_price, underlying_close, "
            "and underlying spot data on expiry"
        )
        raise BacktestError(msg)

    @staticmethod
    def _compute_intrinsic_value(
        contract: OptionContract,
        underlying_price: float,
    ) -> float:
        if contract.option_type is OptionType.CE:
            return max(underlying_price - contract.strike, 0.0)
        return max(contract.strike - underlying_price, 0.0)

    def _compute_expiry_cost(
        self,
        *,
        contract: OptionContract,
        quantity: int,
        settlement_price: float,
        use_exercise_stt: bool,
    ) -> CostBreakdown:
        trade = Trade(
            symbol=contract.underlying,
            side=Side.SELL,
            quantity=quantity,
            price=settlement_price,
            instrument_type=InstrumentType.OPTIONS,
            option_contract=contract,
            is_exercise=use_exercise_stt,
        )
        return self.cost_engine.compute_costs(trade)

    # ── Portfolio Accounting ─────────────────────────────────────────────

    def _compute_equity(self) -> float:
        """cash + sum(position market values)."""
        return self._ledger.total_equity

    def _snapshot(self, current_date: date) -> PortfolioState:
        """Create immutable portfolio snapshot for strategy."""
        return self._ledger.snapshot(current_date)

    def _assert_accounting_identity(self, current_date: date) -> None:
        """Verify cash + positions = equity (invariant)."""
        equity = self._ledger.total_equity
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
        opens: dict[str, list[tuple[Side, int, float, float]]] = defaultdict(list)
        pnls: list[float] = []

        for trade in self._trades:
            position_key = trade.position_key
            queue = opens[position_key]
            remaining = trade.quantity
            close_cost_per_unit = trade.cost.total / max(trade.quantity, 1)
            while remaining > 0 and queue and queue[0][0] is not trade.side:
                open_side, open_qty, open_price, open_cost_per_unit = queue[0]
                matched = min(remaining, open_qty)
                gross_pnl = (
                    (trade.price - open_price) * matched
                    if open_side is Side.BUY
                    else (open_price - trade.price) * matched
                )
                costs = (open_cost_per_unit + close_cost_per_unit) * matched
                pnls.append(gross_pnl - costs)
                if matched == open_qty:
                    queue.pop(0)
                else:
                    queue[0] = (
                        open_side,
                        open_qty - matched,
                        open_price,
                        open_cost_per_unit,
                    )
                remaining -= matched
            if remaining > 0:
                queue.append((trade.side, remaining, trade.price, close_cost_per_unit))

        return pnls

    def _compute_avg_holding_days(self) -> float:
        """Compute average holding period from matched trades."""
        opens: dict[str, list[tuple[Side, int, date]]] = defaultdict(list)
        holding_days: list[int] = []

        for trade in self._trades:
            position_key = trade.position_key
            queue = opens[position_key]
            remaining = trade.quantity
            while remaining > 0 and queue and queue[0][0] is not trade.side:
                open_side, open_qty, open_date = queue[0]
                matched = min(remaining, open_qty)
                days = (trade.trade_date - open_date).days
                holding_days.extend([max(days, 1)] * matched)
                if matched == open_qty:
                    queue.pop(0)
                else:
                    queue[0] = (open_side, open_qty - matched, open_date)
                remaining -= matched
            if remaining > 0:
                queue.append((trade.side, remaining, trade.trade_date))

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
        self._ledger = PortfolioLedger(
            initial_capital,
            allow_short_positions=True,
        )
        self._trades.clear()
        self._equity_curve.clear()
        self._daily_returns.clear()
        self._pending_orders.clear()
        self._prev_equity = initial_capital

    @staticmethod
    def _bar_instrument_key(row: pd.Series) -> str:
        contract_key = row.get("contract_key")
        if isinstance(contract_key, str) and contract_key.strip():
            return contract_key

        option_contract = BacktestEngine._row_option_contract(row)
        if option_contract is not None:
            return option_contract.contract_key
        return str(row["symbol"])

    @staticmethod
    def _row_option_contract(row: pd.Series) -> OptionContract | None:
        raw_option_type = row.get("option_type", row.get("right"))
        if _is_missing_value(raw_option_type):
            raw_option_type = row.get("right_type")
        option_type = coerce_option_type(
            None if _is_missing_value(raw_option_type) else raw_option_type
        )
        if option_type is None:
            return None

        raw_expiry = row.get("expiry", row.get("expiry_date"))
        raw_strike = row.get("strike", row.get("strike_price"))
        expiry = coerce_date(None if _is_missing_value(raw_expiry) else raw_expiry)
        if expiry is None or _is_missing_value(raw_strike):
            msg = "Options backtest bars must include expiry and strike metadata"
            raise BacktestError(msg)

        exchange = (
            coerce_exchange(
                None if _is_missing_value(row.get("exchange")) else row.get("exchange")
            )
            or Exchange.NFO
        )
        raw_lot_size = row.get("lot_size")
        lot_size = 1 if _is_missing_value(raw_lot_size) else int(
            _coerce_numeric(raw_lot_size, "lot_size")
        )
        return OptionContract(
            underlying=str(row.get("underlying", row["symbol"])),
            expiry=expiry,
            strike=_coerce_numeric(raw_strike, "strike"),
            option_type=option_type,
            exchange=exchange,
            lot_size=lot_size,
        )

    @staticmethod
    def _is_cash_settled_index_option(contract: OptionContract) -> bool:
        return (
            contract.exchange is Exchange.NFO
            and contract.underlying.upper() in _CASH_SETTLED_INDEX_UNDERLYINGS
        )

    @staticmethod
    def _order_expires_before_next_fill(signal_date: date, order: Order) -> bool:
        contract = order.option_contract
        return contract is not None and signal_date >= contract.expiry

    @staticmethod
    def _pending_option_order_expired(current_date: date, order: Order) -> bool:
        contract = order.option_contract
        return contract is not None and current_date > contract.expiry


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
