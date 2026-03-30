"""Walk-forward validation — out-of-sample testing framework.

Splits data into rolling train/test windows, runs backtest on each,
and evaluates whether a strategy passes statistical gates.

Key design:
- Anchored expanding window (train grows, test fixed)
- Bootstrap confidence intervals on OOS performance
- Pass/fail gate based on Sharpe, drawdown, and consistency
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from scipy.stats import bootstrap as scipy_bootstrap  # type: ignore[import-untyped]
from scipy.stats import norm

from light.core.errors import BacktestError

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

    from light.backtest.engine import BacktestEngine
    from light.core.protocols import StrategyProtocol
    from light.core.types import BacktestConfig, BacktestResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WalkForwardWindow:
    """A single train/test split."""

    window_id: int
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    # Filled after running
    oos_return: float = 0.0
    oos_sharpe: float = 0.0
    oos_max_drawdown: float = 0.0
    oos_trades: int = 0


@dataclass(frozen=True)
class WalkForwardResult:
    """Complete walk-forward analysis result."""

    windows: tuple[WalkForwardWindow, ...]
    mean_oos_return: float
    mean_oos_sharpe: float
    worst_oos_drawdown: float
    pct_profitable_windows: float
    sharpe_ci_lower: float
    sharpe_ci_upper: float
    passes_gate: bool
    gate_reasons: tuple[str, ...]


@dataclass(frozen=True)
class WalkForwardConfig:
    """Configuration for walk-forward analysis."""

    min_train_days: int = 504  # ~2 years
    test_days: int = 126  # ~6 months
    step_days: int = 63  # ~3 months overlap
    min_oos_sharpe: float = 0.3
    max_oos_drawdown: float = -0.25
    min_profitable_pct: float = 0.5
    bootstrap_samples: int = 1000
    confidence_level: float = 0.95


class WalkForwardAnalyzer:
    """Walk-forward validation engine.

    Usage:
        analyzer = WalkForwardAnalyzer(wf_config)
        result = analyzer.run(engine, strategy, data, bt_config)
    """

    def __init__(self, config: WalkForwardConfig | None = None) -> None:
        self.config = config or WalkForwardConfig()

    def generate_windows(
        self, trading_dates: list[date]
    ) -> list[WalkForwardWindow]:
        """Generate train/test windows from available dates.

        Uses anchored expanding window:
        - Train always starts at the beginning
        - Test window slides forward by step_days
        """
        n = len(trading_dates)
        min_train = self.config.min_train_days
        test_len = self.config.test_days
        step = self.config.step_days

        if n < min_train + test_len:
            msg = (
                f"Need at least {min_train + test_len} trading days, "
                f"got {n}"
            )
            raise BacktestError(msg)

        windows: list[WalkForwardWindow] = []
        window_id = 0
        train_end_idx = min_train - 1

        while train_end_idx + test_len < n:
            test_start_idx = train_end_idx + 1
            test_end_idx = min(test_start_idx + test_len - 1, n - 1)

            windows.append(
                WalkForwardWindow(
                    window_id=window_id,
                    train_start=trading_dates[0],
                    train_end=trading_dates[train_end_idx],
                    test_start=trading_dates[test_start_idx],
                    test_end=trading_dates[test_end_idx],
                )
            )

            window_id += 1
            train_end_idx += step

        if not windows:
            msg = "Could not generate any walk-forward windows"
            raise BacktestError(msg)

        return windows

    def run(
        self,
        engine: BacktestEngine,
        strategy_factory: StrategyFactory,
        data: pd.DataFrame,
        base_config: BacktestConfig,
    ) -> WalkForwardResult:
        """Run walk-forward analysis.

        Args:
            engine: BacktestEngine instance
            strategy_factory: callable that returns a fresh strategy
            data: full OHLCV DataFrame
            base_config: base config (dates will be overridden per window)
        """
        import pandas as pd

        data["date"] = pd.to_datetime(data["date"]).dt.date
        trading_dates = sorted(data["date"].unique())

        windows = self.generate_windows(trading_dates)
        logger.info("Walk-forward: %d windows generated", len(windows))

        completed: list[WalkForwardWindow] = []

        for window in windows:
            # Run OOS backtest on test period
            strategy = strategy_factory()
            oos_result = self._run_window(
                engine, strategy, data, base_config, window
            )

            completed_window = WalkForwardWindow(
                window_id=window.window_id,
                train_start=window.train_start,
                train_end=window.train_end,
                test_start=window.test_start,
                test_end=window.test_end,
                oos_return=oos_result.metrics.total_return,
                oos_sharpe=oos_result.metrics.sharpe_ratio,
                oos_max_drawdown=oos_result.metrics.max_drawdown,
                oos_trades=oos_result.metrics.total_trades,
            )
            completed.append(completed_window)

            logger.info(
                "Window %d: OOS return=%.2f%%, Sharpe=%.2f, DD=%.2f%%",
                window.window_id,
                completed_window.oos_return * 100,
                completed_window.oos_sharpe,
                completed_window.oos_max_drawdown * 100,
            )

        return self._evaluate(completed)

    def _run_window(
        self,
        engine: BacktestEngine,
        strategy: StrategyProtocol,
        data: pd.DataFrame,
        base_config: BacktestConfig,
        window: WalkForwardWindow,
    ) -> BacktestResult:
        """Run a single OOS window backtest."""
        from light.core.types import BacktestConfig as BtConfig

        oos_config = BtConfig(
            start_date=window.test_start,
            end_date=window.test_end,
            initial_capital=base_config.initial_capital,
            universe=base_config.universe,
            slippage_bps=base_config.slippage_bps,
            cost_multiplier=base_config.cost_multiplier,
            fill_model=base_config.fill_model,
        )

        # Filter data to include train + test (strategy needs history)
        mask = data["date"] <= window.test_end
        window_data = data[mask].copy()

        # Temporarily swap engine config
        original_config = engine.config
        engine.config = oos_config
        try:
            result = engine.run(strategy, window_data)
        finally:
            engine.config = original_config

        return result

    def _evaluate(
        self, windows: list[WalkForwardWindow]
    ) -> WalkForwardResult:
        """Evaluate OOS results and apply pass/fail gate."""
        oos_returns = [w.oos_return for w in windows]
        oos_sharpes = [w.oos_sharpe for w in windows]
        oos_drawdowns = [w.oos_max_drawdown for w in windows]

        mean_return = float(np.mean(oos_returns))
        mean_sharpe = float(np.mean(oos_sharpes))
        worst_dd = float(np.min(oos_drawdowns))
        profitable_pct = sum(1 for r in oos_returns if r > 0) / len(
            windows
        )

        # Bootstrap CI on Sharpe
        ci_lower, ci_upper = self._bootstrap_ci(
            oos_sharpes,
            self.config.bootstrap_samples,
            self.config.confidence_level,
        )

        # Gate evaluation
        gate_reasons: list[str] = []
        passes = True

        if mean_sharpe < self.config.min_oos_sharpe:
            passes = False
            gate_reasons.append(
                f"Mean OOS Sharpe {mean_sharpe:.2f} < "
                f"{self.config.min_oos_sharpe:.2f}"
            )

        if worst_dd < self.config.max_oos_drawdown:
            passes = False
            gate_reasons.append(
                f"Worst OOS drawdown {worst_dd:.2%} < "
                f"{self.config.max_oos_drawdown:.2%}"
            )

        if profitable_pct < self.config.min_profitable_pct:
            passes = False
            gate_reasons.append(
                f"Profitable windows {profitable_pct:.0%} < "
                f"{self.config.min_profitable_pct:.0%}"
            )

        if ci_lower < 0:
            passes = False
            gate_reasons.append(
                f"Sharpe CI includes zero [{ci_lower:.2f}, {ci_upper:.2f}]"
            )

        return WalkForwardResult(
            windows=tuple(windows),
            mean_oos_return=mean_return,
            mean_oos_sharpe=mean_sharpe,
            worst_oos_drawdown=worst_dd,
            pct_profitable_windows=profitable_pct,
            sharpe_ci_lower=ci_lower,
            sharpe_ci_upper=ci_upper,
            passes_gate=passes,
            gate_reasons=tuple(gate_reasons),
        )

    @staticmethod
    def _bootstrap_ci(
        values: list[float],
        n_samples: int,
        confidence: float,
    ) -> tuple[float, float]:
        """Compute BCa bootstrap confidence interval for the mean.

        Uses scipy.stats.bootstrap with bias-corrected and accelerated
        method (Efron, 1987) for better coverage with skewed data.
        """
        if len(values) < 2:
            v = float(values[0]) if values else 0.0
            return (v, v)

        arr = np.array(values, dtype=np.float64)

        try:
            result = scipy_bootstrap(
                data=(arr,),
                statistic=lambda x, axis: np.mean(x, axis=axis),
                method="BCa",
                confidence_level=confidence,
                n_resamples=n_samples,
                random_state=np.random.default_rng(42),
            )
            return (
                float(result.confidence_interval.low),
                float(result.confidence_interval.high),
            )
        except Exception:
            # Fallback to percentile if BCa fails (e.g. degenerate data)
            rng = np.random.default_rng(42)
            boot_means = np.array(
                [
                    float(np.mean(rng.choice(arr, size=len(arr), replace=True)))
                    for _ in range(n_samples)
                ]
            )
            alpha = (1 - confidence) / 2
            lower = float(np.percentile(boot_means, alpha * 100))
            upper = float(np.percentile(boot_means, (1 - alpha) * 100))
            return (lower, upper)


def deflated_sharpe_ratio(
    observed_sr: float,
    n_strategies_tested: int,
    n_observations: int,
    skewness: float = 0.0,
    kurtosis: float = 3.0,
) -> float:
    """Probability that observed Sharpe exceeds what noise would produce.

    Implements Harvey-Liu-Zhu (2016) and Bailey-Lopez de Prado (2014).

    DSR = Phi((SR_obs - SR*) / sigma_SR)

    where SR* is the expected maximum Sharpe from *n_strategies_tested*
    strategies of pure noise.

    Parameters
    ----------
    observed_sr : annualized Sharpe ratio
    n_strategies_tested : total number of strategies tried (including failures)
    n_observations : number of return observations used
    skewness : return distribution skewness (0 for normal)
    kurtosis : return distribution kurtosis (3 for normal)

    Returns
    -------
    Probability in [0, 1]. Values > 0.95 are considered significant.
    """
    if n_strategies_tested < 1 or n_observations < 2:
        return 0.0

    emc = 0.5772156649  # Euler-Mascheroni constant
    n = max(n_strategies_tested, 1)

    # Expected maximum Sharpe from n strategies of noise
    if n == 1:
        sr_star = 0.0
    else:
        q1 = float(norm.ppf(1.0 - 1.0 / n))
        q2 = float(norm.ppf(1.0 - 1.0 / (n * math.e)))
        sr_star = (1 - emc) * q1 + emc * q2

    # Standard error of Sharpe ratio (Lo, 2002)
    sr2 = observed_sr ** 2
    var_sr = (
        1.0
        + 0.5 * sr2
        - skewness * observed_sr
        + ((kurtosis - 3) / 4.0) * sr2
    ) / n_observations

    if var_sr <= 0:
        return 0.0

    sigma_sr = math.sqrt(var_sr)

    if sigma_sr < 1e-12:
        return 1.0 if observed_sr > sr_star else 0.0

    dsr = float(norm.cdf((observed_sr - sr_star) / sigma_sr))
    return dsr


# Type alias for strategy factory
StrategyFactory = type["StrategyProtocol"] | type
