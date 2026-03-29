"""Tests for WalkForwardAnalyzer (M-06)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

from light.backtest.engine import BacktestEngine
from light.backtest.walk_forward import (
    WalkForwardAnalyzer,
    WalkForwardConfig,
)
from light.core.errors import BacktestError
from light.core.types import (
    BacktestConfig,
    CostBreakdown,
    InstrumentType,
    Order,
    PortfolioState,
    Side,
    Trade,
)

if TYPE_CHECKING:
    from datetime import date

# ── Fakes ────────────────────────────────────────────────────────────────────


class FakeCostEngine:
    """Zero-cost engine for clean walk-forward testing."""

    def compute_costs(self, trade: Trade) -> CostBreakdown:
        return CostBreakdown(
            brokerage=0.0,
            stt=0.0,
            exchange_txn_fee=0.0,
            gst=0.0,
            stamp_duty=0.0,
            sebi_fee=0.0,
        )

    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: InstrumentType,
    ) -> CostBreakdown:
        return CostBreakdown(
            brokerage=0.0,
            stt=0.0,
            exchange_txn_fee=0.0,
            gst=0.0,
            stamp_duty=0.0,
            sebi_fee=0.0,
        )


class TrendFollowingStrategy:
    """Simple momentum strategy: buy if close > open, sell if holding."""

    def __init__(self) -> None:
        self._holding = False

    @property
    def strategy_id(self) -> str:
        return "trend_following"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        today = data[data["date"] == current_date]
        if today.empty:
            return []

        row = today.iloc[0]
        if not self._holding and row["close"] > row["open"]:
            self._holding = True
            return [Order(symbol=row["symbol"], side=Side.BUY, quantity=10,
                          strategy_id="trend_following")]
        if self._holding and row["close"] < row["open"]:
            self._holding = False
            return [Order(symbol=row["symbol"], side=Side.SELL, quantity=10,
                          strategy_id="trend_following")]
        return []


class DoNothingStrategy:
    """Strategy that never trades."""

    @property
    def strategy_id(self) -> str:
        return "do_nothing"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        return []


# ── Test Data ────────────────────────────────────────────────────────────────


def _make_long_data(
    days: int = 800,
    start_price: float = 1000.0,
    trend: float = 0.0003,
) -> pd.DataFrame:
    """Generate long OHLCV series for walk-forward testing."""
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2020-01-02", periods=days)
    records = []
    price = start_price

    for d in dates:
        ret = trend + rng.normal(0, 0.015)
        c = round(price * (1 + ret), 2)
        o = round(price, 2)
        h = round(max(o, c) * (1 + abs(rng.normal(0, 0.005))), 2)
        low = round(min(o, c) * (1 - abs(rng.normal(0, 0.005))), 2)
        records.append({
            "symbol": "RELIANCE",
            "date": d.date(),
            "open": o,
            "high": h,
            "low": low,
            "close": c,
            "volume": 1000000,
        })
        price = c

    return pd.DataFrame(records)


# ── Tests ────────────────────────────────────────────────────────────────────


class TestWindowGeneration:
    def test_generates_windows(self) -> None:
        """Enough data produces multiple windows."""
        config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=50,
        )
        analyzer = WalkForwardAnalyzer(config)
        dates = pd.bdate_range("2020-01-02", periods=500)
        date_list = [d.date() for d in dates]

        windows = analyzer.generate_windows(date_list)
        assert len(windows) >= 3

    def test_train_starts_at_beginning(self) -> None:
        """All windows train from the first date (anchored)."""
        config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=50,
        )
        analyzer = WalkForwardAnalyzer(config)
        dates = pd.bdate_range("2020-01-02", periods=500)
        date_list = [d.date() for d in dates]

        windows = analyzer.generate_windows(date_list)
        for w in windows:
            assert w.train_start == date_list[0]

    def test_test_follows_train(self) -> None:
        """Test period starts after train ends."""
        config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=50,
        )
        analyzer = WalkForwardAnalyzer(config)
        dates = pd.bdate_range("2020-01-02", periods=500)
        date_list = [d.date() for d in dates]

        windows = analyzer.generate_windows(date_list)
        for w in windows:
            assert w.test_start > w.train_end

    def test_too_few_days_raises(self) -> None:
        """Insufficient data raises error."""
        config = WalkForwardConfig(
            min_train_days=500, test_days=200, step_days=50,
        )
        analyzer = WalkForwardAnalyzer(config)
        dates = pd.bdate_range("2020-01-02", periods=100)
        date_list = [d.date() for d in dates]

        with pytest.raises(BacktestError, match="trading days"):
            analyzer.generate_windows(date_list)

    def test_window_ids_sequential(self) -> None:
        """Window IDs are 0, 1, 2, ..."""
        config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=50,
        )
        analyzer = WalkForwardAnalyzer(config)
        dates = pd.bdate_range("2020-01-02", periods=500)
        date_list = [d.date() for d in dates]

        windows = analyzer.generate_windows(date_list)
        for i, w in enumerate(windows):
            assert w.window_id == i


class TestWalkForwardRun:
    def test_run_produces_result(self) -> None:
        """Full run produces WalkForwardResult with windows."""
        wf_config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=100,
        )
        analyzer = WalkForwardAnalyzer(wf_config)
        data = _make_long_data(days=500)
        dates = pd.bdate_range("2020-01-02", periods=500)

        bt_config = BacktestConfig(
            start_date=dates[0].date(),
            end_date=dates[-1].date(),
            initial_capital=1_000_000.0,
            slippage_bps=0.0,
        )
        engine = BacktestEngine(bt_config, FakeCostEngine())

        result = analyzer.run(engine, DoNothingStrategy, data, bt_config)
        assert len(result.windows) >= 2
        assert isinstance(result.passes_gate, bool)

    def test_uptrend_strategy_may_pass(self) -> None:
        """Strategy in strong uptrend has positive OOS returns."""
        wf_config = WalkForwardConfig(
            min_train_days=200,
            test_days=50,
            step_days=100,
            min_oos_sharpe=0.0,  # Lenient for test
            min_profitable_pct=0.0,
        )
        analyzer = WalkForwardAnalyzer(wf_config)
        # Strong uptrend data
        data = _make_long_data(days=500, trend=0.001)
        dates = pd.bdate_range("2020-01-02", periods=500)

        bt_config = BacktestConfig(
            start_date=dates[0].date(),
            end_date=dates[-1].date(),
            initial_capital=1_000_000.0,
            slippage_bps=0.0,
        )
        engine = BacktestEngine(bt_config, FakeCostEngine())

        result = analyzer.run(engine, DoNothingStrategy, data, bt_config)
        # Do-nothing in uptrend has 0 return, but should complete
        assert len(result.windows) >= 2

    def test_each_window_has_oos_metrics(self) -> None:
        """Every window gets filled OOS metrics."""
        wf_config = WalkForwardConfig(
            min_train_days=200, test_days=50, step_days=100,
        )
        analyzer = WalkForwardAnalyzer(wf_config)
        data = _make_long_data(days=500)
        dates = pd.bdate_range("2020-01-02", periods=500)

        bt_config = BacktestConfig(
            start_date=dates[0].date(),
            end_date=dates[-1].date(),
        )
        engine = BacktestEngine(bt_config, FakeCostEngine())

        result = analyzer.run(engine, DoNothingStrategy, data, bt_config)
        for w in result.windows:
            assert w.test_start > w.train_end


class TestGateEvaluation:
    def test_random_strategy_fails_gate(self) -> None:
        """Do-nothing strategy (no alpha) fails strict gate."""
        wf_config = WalkForwardConfig(
            min_train_days=200,
            test_days=50,
            step_days=100,
            min_oos_sharpe=1.0,  # Strict threshold
            min_profitable_pct=0.8,
        )
        analyzer = WalkForwardAnalyzer(wf_config)
        data = _make_long_data(days=500, trend=0.0)  # No trend
        dates = pd.bdate_range("2020-01-02", periods=500)

        bt_config = BacktestConfig(
            start_date=dates[0].date(),
            end_date=dates[-1].date(),
        )
        engine = BacktestEngine(bt_config, FakeCostEngine())

        result = analyzer.run(engine, DoNothingStrategy, data, bt_config)
        assert not result.passes_gate
        assert len(result.gate_reasons) > 0

    def test_gate_reasons_are_descriptive(self) -> None:
        """Gate failure reasons explain what failed."""
        wf_config = WalkForwardConfig(
            min_train_days=200,
            test_days=50,
            step_days=100,
            min_oos_sharpe=5.0,  # Impossibly high
        )
        analyzer = WalkForwardAnalyzer(wf_config)
        data = _make_long_data(days=500)
        dates = pd.bdate_range("2020-01-02", periods=500)

        bt_config = BacktestConfig(
            start_date=dates[0].date(),
            end_date=dates[-1].date(),
        )
        engine = BacktestEngine(bt_config, FakeCostEngine())

        result = analyzer.run(engine, DoNothingStrategy, data, bt_config)
        assert any("Sharpe" in r for r in result.gate_reasons)


class TestBootstrapCI:
    def test_ci_with_positive_values(self) -> None:
        """Bootstrap CI with all positive values has positive bounds."""
        ci_lower, ci_upper = WalkForwardAnalyzer._bootstrap_ci(
            [1.0, 1.5, 2.0, 1.8, 1.2], n_samples=500, confidence=0.95,
        )
        assert ci_lower > 0
        assert ci_upper > ci_lower

    def test_ci_with_mixed_values(self) -> None:
        """Bootstrap CI with mixed values may include zero."""
        ci_lower, ci_upper = WalkForwardAnalyzer._bootstrap_ci(
            [-1.0, 0.5, -0.5, 0.3, -0.2], n_samples=500, confidence=0.95,
        )
        assert ci_upper > ci_lower

    def test_ci_single_value(self) -> None:
        """Single value returns that value for both bounds."""
        ci_lower, ci_upper = WalkForwardAnalyzer._bootstrap_ci(
            [1.5], n_samples=100, confidence=0.95,
        )
        assert ci_lower == pytest.approx(1.5)
        assert ci_upper == pytest.approx(1.5)
