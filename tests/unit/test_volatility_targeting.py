# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for VolatilityTargeter."""

from __future__ import annotations

import math

import numpy as np
import pytest

from light.portfolio.volatility_targeting import VolatilityTargeter

# ── Helpers ──────────────────────────────────────────────────────────────────


def _constant_returns(value: float, n: int) -> list[float]:
    """Generate *n* identical daily returns."""
    return [value] * n


def _returns_with_target_vol(annual_vol: float, n: int, seed: int = 42) -> list[float]:
    """Synthetic returns whose annualised std ≈ *annual_vol*."""
    rng = np.random.default_rng(seed)
    daily_std = annual_vol / math.sqrt(252)
    return list(rng.normal(0.0, daily_std, size=n))


# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def targeter() -> VolatilityTargeter:
    """Default targeter: 12 % target, 20-day window, 2x cap."""
    return VolatilityTargeter(target_vol=0.12, lookback=20, max_leverage=2.0)


# ── TestInit ─────────────────────────────────────────────────────────────────


class TestInit:
    """Construction & validation."""

    def test_default_parameters(self) -> None:
        vt = VolatilityTargeter()
        assert vt.target_vol == 0.12
        assert vt.lookback == 20
        assert vt.max_leverage == 2.0

    def test_custom_parameters(self) -> None:
        vt = VolatilityTargeter(target_vol=0.20, lookback=60, max_leverage=3.0)
        assert vt.target_vol == 0.20
        assert vt.lookback == 60
        assert vt.max_leverage == 3.0

    def test_negative_target_vol_raises(self) -> None:
        with pytest.raises(ValueError, match="target_vol must be positive"):
            VolatilityTargeter(target_vol=-0.1)

    def test_zero_target_vol_raises(self) -> None:
        with pytest.raises(ValueError, match="target_vol must be positive"):
            VolatilityTargeter(target_vol=0.0)

    def test_lookback_too_small_raises(self) -> None:
        with pytest.raises(ValueError, match="lookback must be >= 2"):
            VolatilityTargeter(lookback=1)

    def test_negative_max_leverage_raises(self) -> None:
        with pytest.raises(ValueError, match="max_leverage must be positive"):
            VolatilityTargeter(max_leverage=0.0)


# ── TestRealizedVolatility ───────────────────────────────────────────────────


class TestRealizedVolatility:
    """Close-to-close vol estimator."""

    def test_annualized_vol_approximation(self, targeter: VolatilityTargeter) -> None:
        rets = _returns_with_target_vol(0.20, n=200)
        vol = targeter.realized_volatility(rets, annualize=True)
        assert vol == pytest.approx(0.20, abs=0.05)

    def test_daily_vol(self, targeter: VolatilityTargeter) -> None:
        rets = _returns_with_target_vol(0.20, n=200)
        daily = targeter.realized_volatility(rets, annualize=False)
        annualised = daily * math.sqrt(252)
        assert annualised == pytest.approx(0.20, abs=0.05)

    def test_uses_lookback_window(self) -> None:
        vt = VolatilityTargeter(lookback=5)
        rets = [0.0, 0.0, 0.0, 0.0, 0.0, 0.01, 0.02, -0.01, 0.015, -0.005]
        vol = vt.realized_volatility(rets, annualize=False)
        tail = np.array(rets[-5:], dtype=np.float64)
        assert vol == pytest.approx(float(tail.std(ddof=1)), rel=1e-10)


# ── TestComputePositionScalar ────────────────────────────────────────────────


class TestComputePositionScalar:
    """Scalar = target / realised, capped."""

    def test_high_vol_reduces_scalar(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=20, max_leverage=2.0)
        rets = _returns_with_target_vol(0.24, n=20, seed=7)
        scalar = vt.compute_position_scalar(rets)
        assert scalar < 1.0

    def test_low_vol_increases_scalar(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=20, max_leverage=3.0)
        rets = _returns_with_target_vol(0.06, n=20, seed=7)
        scalar = vt.compute_position_scalar(rets)
        assert scalar > 1.0

    def test_scalar_capped_at_max_leverage(self) -> None:
        vt = VolatilityTargeter(target_vol=0.50, lookback=20, max_leverage=2.0)
        rets = _returns_with_target_vol(0.05, n=20, seed=7)
        scalar = vt.compute_position_scalar(rets)
        assert scalar <= 2.0

    def test_insufficient_data_returns_one(self, targeter: VolatilityTargeter) -> None:
        rets = [0.01] * 10  # less than lookback=20
        assert targeter.compute_position_scalar(rets) == 1.0

    def test_empty_returns_returns_one(self, targeter: VolatilityTargeter) -> None:
        assert targeter.compute_position_scalar([]) == 1.0

    def test_zero_vol_returns_one(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=3, max_leverage=2.0)
        rets = _constant_returns(0.0, 3)
        assert vt.compute_position_scalar(rets) == 1.0


# ── TestScaleQuantity ────────────────────────────────────────────────────────


class TestScaleQuantity:
    """Apply scalar to base quantity."""

    def test_quantity_scaled_down(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=20, max_leverage=2.0)
        rets = _returns_with_target_vol(0.24, n=20, seed=7)
        qty = vt.scale_quantity(100, rets)
        assert 0 < qty < 100

    def test_quantity_scaled_up(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=20, max_leverage=3.0)
        rets = _returns_with_target_vol(0.06, n=20, seed=7)
        qty = vt.scale_quantity(100, rets)
        assert qty > 100

    def test_insufficient_data_keeps_quantity(self, targeter: VolatilityTargeter) -> None:
        assert targeter.scale_quantity(50, [0.01] * 5) == 50

    def test_zero_base_quantity(self, targeter: VolatilityTargeter) -> None:
        rets = _returns_with_target_vol(0.20, n=30)
        assert targeter.scale_quantity(0, rets) == 0

    def test_result_is_integer(self, targeter: VolatilityTargeter) -> None:
        rets = _returns_with_target_vol(0.20, n=30)
        qty = targeter.scale_quantity(77, rets)
        assert isinstance(qty, int)
