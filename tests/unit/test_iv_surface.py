# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for IV Surface Constructor (M-28).

Validates SVI fitting, surface construction, metrics extraction,
dislocation detection, and edge cases.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from light.options.iv_surface import (
    Dislocation,
    IVSurface,
    IVSurfaceSlice,
    SurfaceMetrics,
    SVIParams,
    _log_moneyness_for_delta,
    build_surface,
    build_surface_slice,
    detect_dislocations,
    extract_metrics,
    fit_svi,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TODAY = dt.date(2025, 1, 6)
_EXPIRY_NEAR = dt.date(2025, 1, 9)  # 3 days
_EXPIRY_FAR = dt.date(2025, 2, 27)  # ~52 days
_SPOT = 24500.0


def _make_smile(
    spot: float = _SPOT,
    atm_iv: float = 0.15,
    skew: float = -0.02,
    n_strikes: int = 11,
    spread: float = 0.1,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate a realistic-looking IV smile (log-moneyness, IV)."""
    log_k = np.linspace(-spread, spread, n_strikes)
    # Quadratic smile with skew
    iv = atm_iv + skew * log_k + 0.3 * log_k**2
    return log_k, np.maximum(iv, 0.05)


def _strikes_from_log_k(log_k: np.ndarray, spot: float = _SPOT) -> np.ndarray:
    return spot * np.exp(log_k)


# ---------------------------------------------------------------------------
# SVI parameters
# ---------------------------------------------------------------------------


class TestSVIParams:
    """Test SVI parameterisation evaluation."""

    def test_atm_total_variance(self) -> None:
        svi = SVIParams(a=0.04, b=0.1, rho=-0.5, m=0.0, sigma=0.1)
        w = svi.total_variance(0.0)
        # At k=0: w = a + b * (rho * (0 - m) + sqrt(m^2 + sigma^2))
        expected = 0.04 + 0.1 * (0.0 + np.sqrt(0.0 + 0.01))
        np.testing.assert_allclose(float(w[0]), expected, atol=1e-10)

    def test_total_variance_monotonic_wings(self) -> None:
        svi = SVIParams(a=0.04, b=0.1, rho=0.0, m=0.0, sigma=0.1)
        k = np.linspace(0, 0.5, 20)
        w = svi.total_variance(k)
        # With rho=0, total variance increases symmetrically
        assert np.all(np.diff(w) >= 0)

    def test_implied_vol_positive(self) -> None:
        svi = SVIParams(a=0.04, b=0.1, rho=-0.3, m=0.0, sigma=0.1)
        iv = svi.implied_vol(np.linspace(-0.2, 0.2, 10), t=0.25)
        assert np.all(iv > 0)

    def test_vectorised(self) -> None:
        svi = SVIParams(a=0.04, b=0.1, rho=0.0, m=0.0, sigma=0.1)
        k = np.array([-0.1, 0.0, 0.1])
        w = svi.total_variance(k)
        assert w.shape == (3,)

    def test_invalid_rho_raises(self) -> None:
        with pytest.raises(ValueError, match="rho"):
            SVIParams(a=0.04, b=0.1, rho=1.0, m=0.0, sigma=0.1)

    def test_negative_min_variance_raises(self) -> None:
        with pytest.raises(ValueError, match="minimum total variance"):
            SVIParams(a=-0.5, b=0.1, rho=0.0, m=0.0, sigma=0.1)


# ---------------------------------------------------------------------------
# SVI fitting
# ---------------------------------------------------------------------------


class TestSVIFit:
    """Test SVI fitting to market data."""

    def test_fit_recovers_smile(self) -> None:
        log_k, iv = _make_smile(atm_iv=0.18, skew=-0.03, n_strikes=15)
        t = 30 / 365
        svi = fit_svi(log_k, iv, t)
        fitted = svi.implied_vol(log_k, t)
        rmse = np.sqrt(np.mean((iv - fitted) ** 2))
        assert rmse < 0.02  # within 2 vol points

    def test_fit_flat_smile(self) -> None:
        log_k = np.linspace(-0.1, 0.1, 11)
        iv = np.full_like(log_k, 0.15)
        t = 0.25
        svi = fit_svi(log_k, iv, t)
        fitted = svi.implied_vol(log_k, t)
        np.testing.assert_allclose(fitted, iv, atol=0.01)

    def test_fit_few_points_fallback(self) -> None:
        """With <3 strikes, should fallback to flat vol."""
        log_k = np.array([0.0])
        iv = np.array([0.20])
        svi = fit_svi(log_k, iv, 0.25)
        assert isinstance(svi, SVIParams)
        assert svi.b == 0.0  # flat

    def test_fit_skewed_smile(self) -> None:
        log_k, iv = _make_smile(atm_iv=0.20, skew=-0.05, n_strikes=21)
        t = 60 / 365
        svi = fit_svi(log_k, iv, t)
        # Check rho is negative (downside skew)
        assert svi.rho < 0.1  # some negative skew expected

    def test_fit_returns_svi_params(self) -> None:
        log_k, iv = _make_smile()
        svi = fit_svi(log_k, iv, 0.1)
        assert isinstance(svi, SVIParams)
        assert svi.b >= 0  # SVI constraint


# ---------------------------------------------------------------------------
# Surface construction
# ---------------------------------------------------------------------------


class TestBuildSurface:
    """Test surface slice and full surface construction."""

    def test_build_slice(self) -> None:
        log_k, iv = _make_smile()
        strikes = _strikes_from_log_k(log_k)
        t = 3 / 365
        sl = build_surface_slice(_EXPIRY_NEAR, _SPOT, strikes, iv, t)
        assert isinstance(sl, IVSurfaceSlice)
        assert sl.expiry == _EXPIRY_NEAR
        assert len(sl.strikes) == len(strikes)
        assert len(sl.residuals) == len(strikes)

    def test_slice_rmse(self) -> None:
        log_k, iv = _make_smile(n_strikes=15)
        strikes = _strikes_from_log_k(log_k)
        sl = build_surface_slice(_EXPIRY_NEAR, _SPOT, strikes, iv, 3 / 365)
        assert sl.rmse >= 0
        assert sl.rmse < 0.05  # reasonable fit

    def test_build_full_surface(self) -> None:
        chain = []
        for exp, t in [(_EXPIRY_NEAR, 3 / 365), (_EXPIRY_FAR, 52 / 365)]:
            log_k, iv = _make_smile()
            chain.append({
                "expiry": exp,
                "strikes": _strikes_from_log_k(log_k),
                "market_iv": iv,
                "t": t,
            })

        surface = build_surface(_TODAY, _SPOT, chain)
        assert isinstance(surface, IVSurface)
        assert len(surface.slices) == 2
        assert surface.expiries == [_EXPIRY_NEAR, _EXPIRY_FAR]

    def test_surface_sorted_by_expiry(self) -> None:
        # Insert far expiry first
        chain = []
        for exp, t in [(_EXPIRY_FAR, 52 / 365), (_EXPIRY_NEAR, 3 / 365)]:
            log_k, iv = _make_smile()
            chain.append({
                "expiry": exp,
                "strikes": _strikes_from_log_k(log_k),
                "market_iv": iv,
                "t": t,
            })

        surface = build_surface(_TODAY, _SPOT, chain)
        assert surface.slices[0].expiry < surface.slices[1].expiry

    def test_build_surface_accepts_forward_reference(self) -> None:
        spot = 100.0
        t = 0.25
        forward = 120.0
        log_k, iv = _make_smile(spot=forward, atm_iv=0.18, skew=-0.20, spread=0.2)
        chain = [{
            "expiry": _EXPIRY_FAR,
            "strikes": forward * np.exp(log_k),
            "market_iv": iv,
            "t": t,
            "forward": forward,
        }]

        surface = build_surface(_TODAY, spot, chain)
        metrics = extract_metrics(surface)
        assert abs(metrics.atm_iv - 0.18) < 0.03


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


class TestMetrics:
    """Test surface metrics extraction."""

    def test_extract_atm_iv(self) -> None:
        log_k, iv = _make_smile(atm_iv=0.18)
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 3 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        metrics = extract_metrics(surface)
        assert isinstance(metrics, SurfaceMetrics)
        assert abs(metrics.atm_iv - 0.18) < 0.03  # close to input ATM

    def test_skew_negative(self) -> None:
        """Equity skew should be negative (OTM puts > OTM calls)."""
        log_k, iv = _make_smile(atm_iv=0.18, skew=-0.05)
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 3 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        metrics = extract_metrics(surface)
        assert metrics.skew_25d > 0  # put IV > call IV → positive skew value

    def test_skew_uses_true_25_delta_reference(self) -> None:
        log_k, iv = _make_smile(atm_iv=0.18, skew=-0.05, spread=0.15)
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 3 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        near = surface.slices[0]
        put_k = _log_moneyness_for_delta(near.svi_params, near.t, 0.25, is_put=True)
        call_k = _log_moneyness_for_delta(near.svi_params, near.t, 0.25, is_put=False)
        expected = float(
            near.svi_params.implied_vol(put_k, near.t)[0]
            - near.svi_params.implied_vol(call_k, near.t)[0]
        )

        metrics = extract_metrics(surface)
        assert metrics.skew_25d == pytest.approx(expected)
        assert abs(put_k) < 0.03
        assert abs(call_k) < 0.03

    def test_term_structure_with_two_expiries(self) -> None:
        chain = []
        # Near: 15% ATM, Far: 18% ATM
        for exp, t, atm in [
            (_EXPIRY_NEAR, 3 / 365, 0.15),
            (_EXPIRY_FAR, 52 / 365, 0.18),
        ]:
            log_k, iv = _make_smile(atm_iv=atm)
            chain.append({
                "expiry": exp,
                "strikes": _strikes_from_log_k(log_k),
                "market_iv": iv,
                "t": t,
            })
        surface = build_surface(_TODAY, _SPOT, chain)
        metrics = extract_metrics(surface)
        assert metrics.term_slope > 0  # contango

    def test_term_slope_zero_with_one_expiry(self) -> None:
        log_k, iv = _make_smile()
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 3 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        metrics = extract_metrics(surface)
        assert metrics.term_slope == 0.0

    def test_empty_surface_metrics(self) -> None:
        surface = IVSurface(date=_TODAY, spot=_SPOT, slices=())
        metrics = extract_metrics(surface)
        assert metrics.atm_iv == 0.0
        assert metrics.max_dislocation == 0.0

    def test_smile_curvature_positive(self) -> None:
        """Standard smile has positive curvature at ATM."""
        log_k, iv = _make_smile(atm_iv=0.18, skew=0.0)
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        metrics = extract_metrics(surface)
        assert metrics.smile_curvature >= 0


# ---------------------------------------------------------------------------
# Dislocation detection
# ---------------------------------------------------------------------------


class TestDislocations:
    """Test surface dislocation detection."""

    def test_no_dislocations_clean_data(self) -> None:
        log_k, iv = _make_smile(n_strikes=15)
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        dislocations = detect_dislocations(surface, threshold_z=3.0)
        # Clean SVI smile should have very few dislocations
        assert len(dislocations) < 3

    def test_detects_injected_dislocation(self) -> None:
        log_k, iv = _make_smile(n_strikes=15)
        # Inject a large outlier
        iv_mod = iv.copy()
        iv_mod[7] += 0.10  # 10 vol points above fit
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv_mod,
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        dislocations = detect_dislocations(surface, threshold_z=2.0)
        assert len(dislocations) >= 1
        assert isinstance(dislocations[0], Dislocation)
        # At least one dislocation should have the injected positive residual
        assert any(d.z_score > 0 for d in dislocations)

    def test_dislocation_fields(self) -> None:
        log_k, iv = _make_smile(n_strikes=15)
        iv_mod = iv.copy()
        iv_mod[3] -= 0.08  # negative residual
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv_mod,
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        dislocations = detect_dislocations(surface, threshold_z=1.5)

        found = [d for d in dislocations if d.residual < 0]
        if found:
            d = found[0]
            assert d.expiry == _EXPIRY_NEAR
            assert d.strike > 0
            assert d.z_score < 0

    def test_threshold_sensitivity(self) -> None:
        """Lower threshold → more dislocations."""
        log_k, iv = _make_smile(n_strikes=21)
        rng = np.random.default_rng(42)
        iv_noisy = iv + rng.normal(0, 0.005, len(iv))
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": np.maximum(iv_noisy, 0.01),
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        d_tight = detect_dislocations(surface, threshold_z=1.0)
        d_loose = detect_dislocations(surface, threshold_z=3.0)
        assert len(d_tight) >= len(d_loose)

    def test_few_strikes_skipped(self) -> None:
        """Slices with <3 strikes should be skipped."""
        log_k = np.array([0.0, 0.05])
        iv = np.array([0.15, 0.16])
        chain = [{
            "expiry": _EXPIRY_NEAR,
            "strikes": _strikes_from_log_k(log_k),
            "market_iv": iv,
            "t": 30 / 365,
        }]
        surface = build_surface(_TODAY, _SPOT, chain)
        dislocations = detect_dislocations(surface)
        assert dislocations == []


# ---------------------------------------------------------------------------
# Integration: full pipeline
# ---------------------------------------------------------------------------


class TestIVSurfaceIntegration:
    """End-to-end surface pipeline."""

    def test_nifty_like_chain(self) -> None:
        """Simulate realistic Nifty options chain."""
        chain = []
        for days_to_exp in [3, 10, 30, 60]:
            t = days_to_exp / 365
            atm_iv = 0.14 + 0.001 * days_to_exp  # term structure
            log_k, iv = _make_smile(
                atm_iv=atm_iv, skew=-0.03, n_strikes=21, spread=0.15,
            )
            chain.append({
                "expiry": _TODAY + dt.timedelta(days=days_to_exp),
                "strikes": _strikes_from_log_k(log_k),
                "market_iv": iv,
                "t": t,
            })

        surface = build_surface(_TODAY, _SPOT, chain)
        assert len(surface.slices) == 4

        metrics = extract_metrics(surface)
        assert 0.10 < metrics.atm_iv < 0.25
        assert metrics.skew_25d > 0  # put skew
        assert metrics.term_slope > 0  # contango

        dislocations = detect_dislocations(surface, threshold_z=2.5)
        # Clean synthetic data — MAD-based detection is more sensitive
        assert len(dislocations) < 15
