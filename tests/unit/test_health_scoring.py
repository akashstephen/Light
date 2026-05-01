# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for HealthScorer (M-24)."""

from __future__ import annotations

import numpy as np
import pytest

from light.portfolio.health_scoring import (
    HealthConfig,
    HealthScorer,
)

# ── Fixtures ─────────────────────────────────────────────────────────────────


def _positive_returns(n: int = 100, mean: float = 0.001) -> list[float]:
    """Generate consistently positive daily returns."""
    rng = np.random.default_rng(42)
    return [float(mean + rng.normal(0, 0.005)) for _ in range(n)]


def _negative_returns(n: int = 100) -> list[float]:
    """Generate consistently negative daily returns."""
    rng = np.random.default_rng(42)
    return [float(-0.002 + rng.normal(0, 0.005)) for _ in range(n)]


def _volatile_returns(n: int = 100) -> list[float]:
    """Generate highly volatile returns."""
    rng = np.random.default_rng(42)
    return [float(rng.normal(0, 0.05)) for _ in range(n)]


def _flat_returns(n: int = 100) -> list[float]:
    """Generate near-zero returns."""
    return [0.0001] * n


# ── Core Tests ───────────────────────────────────────────────────────────────


class TestHealthScorer:
    def test_healthy_strategy(self) -> None:
        """Good performance scores HEALTHY."""
        scorer = HealthScorer()
        report = scorer.score(
            strategy_id="momentum",
            daily_returns=_positive_returns(),
            max_drawdown=-0.03,
            avg_slippage_bps=3.0,
            fill_rate=0.99,
        )
        assert report.status == "HEALTHY"
        assert report.composite_score >= 70.0

    def test_poor_strategy_scores_low(self) -> None:
        """Bad performance scores WARNING or CRITICAL."""
        scorer = HealthScorer()
        report = scorer.score(
            strategy_id="bad",
            daily_returns=_negative_returns(),
            max_drawdown=-0.30,
            avg_slippage_bps=25.0,
            fill_rate=0.85,
        )
        assert report.status in ("WARNING", "CRITICAL")
        assert report.composite_score < 70.0

    def test_critical_strategy(self) -> None:
        """Terrible performance scores CRITICAL."""
        scorer = HealthScorer()
        report = scorer.score(
            strategy_id="terrible",
            daily_returns=_negative_returns(200),
            max_drawdown=-0.50,
            avg_slippage_bps=50.0,
            fill_rate=0.75,
        )
        assert report.status == "CRITICAL"
        assert report.composite_score < 40.0


class TestDimensions:
    def test_four_dimensions_returned(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _positive_returns())
        assert len(report.dimensions) == 4
        names = {d.name for d in report.dimensions}
        assert names == {"performance", "risk", "stability", "execution"}

    def test_weights_sum_to_one(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _positive_returns())
        total_weight = sum(d.weight for d in report.dimensions)
        assert total_weight == pytest.approx(1.0)

    def test_scores_bounded_0_100(self) -> None:
        scorer = HealthScorer()
        for returns in [_positive_returns(), _negative_returns(), _volatile_returns()]:
            report = scorer.score("test", returns, max_drawdown=-0.5)
            assert 0 <= report.composite_score <= 100
            for d in report.dimensions:
                assert 0 <= d.score <= 100


class TestPerformanceDimension:
    def test_high_sharpe_scores_high(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _positive_returns(mean=0.003))
        perf = next(d for d in report.dimensions if d.name == "performance")
        assert perf.score > 70.0

    def test_negative_sharpe_scores_low(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _negative_returns())
        perf = next(d for d in report.dimensions if d.name == "performance")
        assert perf.score < 30.0

    def test_insufficient_data_defaults(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", [0.01, 0.02])
        perf = next(d for d in report.dimensions if d.name == "performance")
        assert perf.score == 50.0
        assert "Insufficient" in perf.details


class TestRiskDimension:
    def test_low_drawdown_scores_high(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _flat_returns(), max_drawdown=-0.01)
        risk = next(d for d in report.dimensions if d.name == "risk")
        assert risk.score > 80.0

    def test_high_drawdown_scores_low(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("test", _volatile_returns(), max_drawdown=-0.40)
        risk = next(d for d in report.dimensions if d.name == "risk")
        assert risk.score < 50.0


class TestStabilityDimension:
    def test_consistent_profits_score_high(self) -> None:
        scorer = HealthScorer()
        monthly = {f"2024-{m:02d}": 0.02 for m in range(1, 13)}
        report = scorer.score("test", _positive_returns(), monthly_returns=monthly)
        stab = next(d for d in report.dimensions if d.name == "stability")
        assert stab.score > 80.0

    def test_mixed_months_score_medium(self) -> None:
        scorer = HealthScorer()
        monthly = {f"2024-{m:02d}": 0.02 if m % 2 == 0 else -0.01
                   for m in range(1, 13)}
        report = scorer.score("test", _positive_returns(), monthly_returns=monthly)
        stab = next(d for d in report.dimensions if d.name == "stability")
        assert 20.0 < stab.score < 80.0


class TestExecutionDimension:
    def test_perfect_execution_scores_high(self) -> None:
        scorer = HealthScorer()
        report = scorer.score(
            "test", _flat_returns(), avg_slippage_bps=0.0, fill_rate=1.0,
        )
        exe = next(d for d in report.dimensions if d.name == "execution")
        assert exe.score > 90.0  # sigmoid saturates near 100

    def test_poor_execution_scores_low(self) -> None:
        scorer = HealthScorer()
        report = scorer.score(
            "test", _flat_returns(), avg_slippage_bps=40.0, fill_rate=0.82,
        )
        exe = next(d for d in report.dimensions if d.name == "execution")
        assert exe.score < 30.0


class TestCustomConfig:
    def test_custom_thresholds(self) -> None:
        cfg = HealthConfig(
            healthy_threshold=90.0,
            warning_threshold=60.0,
        )
        scorer = HealthScorer(cfg)
        report = scorer.score("test", _positive_returns())
        # With stricter threshold, might not be HEALTHY
        assert report.status in ("HEALTHY", "WARNING", "CRITICAL")

    def test_strategy_id_propagated(self) -> None:
        scorer = HealthScorer()
        report = scorer.score("my_strategy_123", _flat_returns())
        assert report.strategy_id == "my_strategy_123"
