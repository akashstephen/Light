# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Options Greeks Engine (M-27).

Validates Black-Scholes pricing, Greeks vs finite-difference,
implied volatility round-trip, portfolio aggregation, and GEX.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from light.options.greeks import (
    _MIN_T_GREEKS,
    GreeksResult,
    PortfolioGreeks,
    bs_greeks,
    bs_price,
    gamma_exposure,
    implied_volatility,
    portfolio_greeks,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Reference values from Hull "Options, Futures, and Other Derivatives"
# S=100, K=100, T=1, r=5%, sigma=20%, q=0 → Call ≈ 10.4506, Put ≈ 5.5735
_REF_S = 100.0
_REF_K = 100.0
_REF_T = 1.0
_REF_R = 0.05
_REF_SIGMA = 0.20


class TestBSPricing:
    """Black-Scholes pricing correctness."""

    def test_atm_call_known_value(self) -> None:
        price = bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, is_call=True)
        assert abs(float(price[0]) - 10.4506) < 0.01

    def test_atm_put_known_value(self) -> None:
        price = bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, is_call=False)
        assert abs(float(price[0]) - 5.5735) < 0.01

    def test_put_call_parity(self) -> None:
        """C - P = S·e^{-qT} - K·e^{-rT}."""
        call = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)[0])
        put = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, False)[0])
        parity = _REF_S - _REF_K * math.exp(-_REF_R * _REF_T)
        assert abs((call - put) - parity) < 1e-10

    def test_deep_itm_call_approaches_intrinsic(self) -> None:
        price = bs_price(200.0, 100.0, 0.01, 0.05, 0.20, is_call=True)
        intrinsic = 200.0 - 100.0
        assert float(price[0]) >= intrinsic * 0.99

    def test_deep_otm_call_near_zero(self) -> None:
        price = bs_price(50.0, 200.0, 0.01, 0.05, 0.20, is_call=True)
        assert float(price[0]) < 0.01

    def test_zero_vol_call(self) -> None:
        """With sigma→0, call = max(S·e^{-qT} - K·e^{-rT}, 0)."""
        price = bs_price(110.0, 100.0, 1.0, 0.05, 1e-8, is_call=True)
        expected = max(110.0 - 100.0 * math.exp(-0.05), 0)
        assert abs(float(price[0]) - expected) < 0.01

    def test_vectorised_pricing(self) -> None:
        strikes = np.array([90.0, 100.0, 110.0])
        prices = bs_price(100.0, strikes, 1.0, 0.05, 0.20, is_call=True)
        assert prices.shape == (3,)
        # ITM > ATM > OTM for calls
        assert float(prices[0]) > float(prices[1]) > float(prices[2])

    def test_put_call_parity_vectorised(self) -> None:
        strikes = np.array([80.0, 100.0, 120.0])
        calls = bs_price(100.0, strikes, 0.5, 0.06, 0.25, True)
        puts = bs_price(100.0, strikes, 0.5, 0.06, 0.25, False)
        parity = 100.0 - strikes * np.exp(-0.06 * 0.5)
        np.testing.assert_allclose(calls - puts, parity, atol=1e-10)

    def test_with_dividend_yield(self) -> None:
        call_no_q = float(bs_price(100, 100, 1, 0.05, 0.2, True, q=0.0)[0])
        call_with_q = float(bs_price(100, 100, 1, 0.05, 0.2, True, q=0.03)[0])
        # Dividends reduce call value
        assert call_with_q < call_no_q

    def test_non_positive_spot_raises(self) -> None:
        with pytest.raises(ValueError, match="Spot prices"):
            bs_price(0.0, 100.0, 1.0, 0.05, 0.2, is_call=True)

    def test_non_positive_strike_raises(self) -> None:
        with pytest.raises(ValueError, match="Strike prices"):
            bs_price(100.0, -1.0, 1.0, 0.05, 0.2, is_call=True)


class TestBSGreeks:
    """Greek calculations vs finite-difference approximations."""

    def test_delta_finite_diff(self) -> None:
        ds = 0.01
        p_up = float(bs_price(_REF_S + ds, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)[0])
        p_dn = float(bs_price(_REF_S - ds, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)[0])
        fd_delta = (p_up - p_dn) / (2 * ds)

        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert abs(float(g.delta[0]) - fd_delta) < 1e-4

    def test_gamma_finite_diff(self) -> None:
        ds = 0.01
        d_up = float(bs_greeks(_REF_S + ds, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True).delta[0])
        d_dn = float(bs_greeks(_REF_S - ds, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True).delta[0])
        fd_gamma = (d_up - d_dn) / (2 * ds)

        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert abs(float(g.gamma[0]) - fd_gamma) < 1e-4

    def test_vega_finite_diff(self) -> None:
        dsig = 0.0001
        p_up = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA + dsig, True)[0])
        p_dn = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA - dsig, True)[0])
        # Vega is per 1% vol move, so scale
        fd_vega = (p_up - p_dn) / (2 * dsig) / 100.0

        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert abs(float(g.vega[0]) - fd_vega) < 1e-4

    def test_theta_finite_diff(self) -> None:
        dt = 0.0001
        p_now = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)[0])
        p_later = float(bs_price(_REF_S, _REF_K, _REF_T - dt, _REF_R, _REF_SIGMA, True)[0])
        # Theta is per calendar day
        fd_theta = (p_later - p_now) / dt / 365.0

        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert abs(float(g.theta[0]) - fd_theta) < 1e-3

    def test_rho_finite_diff(self) -> None:
        dr = 0.0001
        p_up = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R + dr, _REF_SIGMA, True)[0])
        p_dn = float(bs_price(_REF_S, _REF_K, _REF_T, _REF_R - dr, _REF_SIGMA, True)[0])
        fd_rho = (p_up - p_dn) / (2 * dr) / 100.0

        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert abs(float(g.rho[0]) - fd_rho) < 1e-4

    def test_call_delta_range(self) -> None:
        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert 0.0 < float(g.delta[0]) < 1.0

    def test_put_delta_range(self) -> None:
        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, False)
        assert -1.0 < float(g.delta[0]) < 0.0

    def test_gamma_always_positive(self) -> None:
        for is_call in (True, False):
            g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, is_call)
            assert float(g.gamma[0]) > 0

    def test_gamma_same_call_put(self) -> None:
        gc = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        gp = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, False)
        assert abs(float(gc.gamma[0]) - float(gp.gamma[0])) < 1e-12

    def test_theta_negative_for_long(self) -> None:
        """Long options lose value over time (theta < 0)."""
        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert float(g.theta[0]) < 0

    def test_greeks_result_type(self) -> None:
        g = bs_greeks(_REF_S, _REF_K, _REF_T, _REF_R, _REF_SIGMA, True)
        assert isinstance(g, GreeksResult)
        assert g.price.shape == (1,)

    def test_vectorised_greeks(self) -> None:
        strikes = np.array([90.0, 100.0, 110.0])
        g = bs_greeks(100.0, strikes, 1.0, 0.05, 0.20, True)
        assert g.delta.shape == (3,)
        # Delta decreases as strike increases for calls
        assert float(g.delta[0]) > float(g.delta[1]) > float(g.delta[2])

    def test_near_expiry_greeks(self) -> None:
        """Near-expiry ATM option: high gamma, low price."""
        g = bs_greeks(100.0, 100.0, 1 / 365, 0.05, 0.20, True)
        assert float(g.gamma[0]) > float(
            bs_greeks(100.0, 100.0, 1.0, 0.05, 0.20, True).gamma[0]
        )

    def test_negative_time_raises(self) -> None:
        with pytest.raises(ValueError, match="Time to expiry"):
            bs_greeks(100.0, 100.0, -0.1, 0.05, 0.2, True)


class TestImpliedVolatility:
    """IV solver accuracy and edge cases."""

    def test_round_trip_atm(self) -> None:
        """Price with known vol → solve IV → should match."""
        known_sigma = 0.25
        price = bs_price(_REF_S, _REF_K, _REF_T, _REF_R, known_sigma, True)
        iv = implied_volatility(price, _REF_S, _REF_K, _REF_T, _REF_R, True)
        assert abs(float(iv[0]) - known_sigma) < 1e-6

    def test_round_trip_put(self) -> None:
        known_sigma = 0.30
        price = bs_price(_REF_S, _REF_K, 0.5, _REF_R, known_sigma, False)
        iv = implied_volatility(price, _REF_S, _REF_K, 0.5, _REF_R, False)
        assert abs(float(iv[0]) - known_sigma) < 1e-6

    def test_round_trip_itm_call(self) -> None:
        known_sigma = 0.18
        price = bs_price(120.0, 100.0, 0.25, 0.05, known_sigma, True)
        iv = implied_volatility(price, 120.0, 100.0, 0.25, 0.05, True)
        assert abs(float(iv[0]) - known_sigma) < 1e-5

    def test_round_trip_otm_put(self) -> None:
        known_sigma = 0.35
        price = bs_price(100.0, 80.0, 0.5, 0.05, known_sigma, False)
        iv = implied_volatility(price, 100.0, 80.0, 0.5, 0.05, False)
        assert abs(float(iv[0]) - known_sigma) < 1e-5

    def test_vectorised_round_trip(self) -> None:
        vols = np.array([0.15, 0.20, 0.25, 0.30, 0.40])
        strikes = np.array([90, 95, 100, 105, 110], dtype=np.float64)
        prices = bs_price(100.0, strikes, 0.5, 0.05, vols, True)
        ivs = implied_volatility(prices, 100.0, strikes, 0.5, 0.05, True)
        np.testing.assert_allclose(ivs, vols, atol=1e-5)

    def test_deep_otm_returns_nan_or_high_vol(self) -> None:
        """Near-zero premium on deep OTM should return NaN or very high vol."""
        iv = implied_volatility(0.0001, 100.0, 200.0, 0.01, 0.05, True)
        val = float(iv[0])
        # Solver may converge to a high vol or NaN — both are acceptable
        assert np.isnan(val) or val > 1.0

    def test_negative_price_returns_nan(self) -> None:
        """Arbitrage-violating price should return NaN."""
        iv = implied_volatility(-1.0, 100.0, 100.0, 1.0, 0.05, True)
        assert np.isnan(float(iv[0]))

    def test_high_vol_convergence(self) -> None:
        """IV solver should handle high-vol scenarios."""
        known_sigma = 1.5
        price = bs_price(100, 100, 0.25, 0.05, known_sigma, True)
        iv = implied_volatility(price, 100, 100, 0.25, 0.05, True)
        assert abs(float(iv[0]) - known_sigma) < 1e-4

    def test_convergence_rate_99pct(self) -> None:
        """IV solver converges for >99% of liquid contracts."""
        rng = np.random.default_rng(42)
        n = 500
        spots = rng.uniform(80, 120, n)
        strikes = rng.uniform(70, 130, n)
        times = rng.uniform(0.02, 1.0, n)
        vols = rng.uniform(0.10, 0.60, n)
        prices = bs_price(spots, strikes, times, 0.06, vols, True)

        ivs = implied_volatility(prices, spots, strikes, times, 0.06, True)
        converged = np.sum(~np.isnan(ivs))
        assert converged / n >= 0.99


class TestPortfolioGreeks:
    """Portfolio-level Greek aggregation."""

    def test_single_position(self) -> None:
        pg = portfolio_greeks(
            s=[100.0], k=[100.0], t=[1.0], r=0.05,
            sigma=[0.20], is_call=[True], qty=[1.0], lot_size=25,
        )
        assert isinstance(pg, PortfolioGreeks)
        g = bs_greeks(100.0, 100.0, 1.0, 0.05, 0.20, True)
        assert abs(pg.delta - float(g.delta[0]) * 25) < 1e-8

    def test_delta_hedge_near_zero(self) -> None:
        """Long call + short delta shares → portfolio delta ≈ 0."""
        pg = portfolio_greeks(
            s=[100.0, 100.0],
            k=[100.0, 100.0],
            t=[1.0, 1.0],
            r=0.05,
            sigma=[0.20, 0.20],
            is_call=[True, True],
            qty=[1.0, -1.0],
            lot_size=1,
        )
        assert abs(pg.delta) < 1e-10

    def test_straddle_delta(self) -> None:
        """ATM straddle: long call + long put → delta ≈ 0."""
        pg = portfolio_greeks(
            s=[100.0, 100.0],
            k=[100.0, 100.0],
            t=[1.0, 1.0],
            r=0.05,
            sigma=[0.20, 0.20],
            is_call=[True, False],
            qty=[1.0, 1.0],
            lot_size=25,
        )
        # ATM straddle is roughly delta-neutral (not exactly due to r > 0)
        assert abs(pg.delta) < 10.0  # roughly delta-neutral, not exact due to r > 0

    def test_portfolio_gamma_positive_for_long(self) -> None:
        pg = portfolio_greeks(
            s=[100.0], k=[100.0], t=[0.25], r=0.05,
            sigma=[0.20], is_call=[True], qty=[10.0], lot_size=25,
        )
        assert pg.gamma > 0

    def test_short_has_negative_gamma(self) -> None:
        pg = portfolio_greeks(
            s=[100.0], k=[100.0], t=[0.25], r=0.05,
            sigma=[0.20], is_call=[True], qty=[-10.0], lot_size=25,
        )
        assert pg.gamma < 0

    def test_empty_portfolio_returns_zero_greeks(self) -> None:
        pg = portfolio_greeks(
            s=[], k=[], t=[], r=0.05, sigma=[], is_call=[], qty=[], lot_size=25
        )
        assert pg == PortfolioGreeks(0.0, 0.0, 0.0, 0.0, 0.0)

    def test_mismatched_lengths_raise(self) -> None:
        with pytest.raises(ValueError, match="matching lengths"):
            portfolio_greeks(
                s=[100.0, 101.0],
                k=[100.0],
                t=[1.0, 1.0],
                r=0.05,
                sigma=[0.20, 0.21],
                is_call=[True, False],
                qty=[1.0, -1.0],
            )

    def test_invalid_lot_size_raises(self) -> None:
        with pytest.raises(ValueError, match="lot_size"):
            portfolio_greeks(
                s=[100.0],
                k=[100.0],
                t=[1.0],
                r=0.05,
                sigma=[0.20],
                is_call=[True],
                qty=[1.0],
                lot_size=0,
            )

    def test_near_expiry_nan_components_do_not_nuke_portfolio_totals(self) -> None:
        reference = bs_greeks(100.0, 100.0, 0.25, 0.05, 0.20, True)
        pg = portfolio_greeks(
            s=[100.0, 100.0],
            k=[100.0, 100.0],
            t=[0.25, _MIN_T_GREEKS / 10],
            r=0.05,
            sigma=[0.20, 0.20],
            is_call=[True, True],
            qty=[1.0, 1.0],
            lot_size=1,
        )
        assert pg.gamma == pytest.approx(float(reference.gamma[0]))
        assert pg.theta == pytest.approx(float(reference.theta[0]))
        assert pg.vega == pytest.approx(float(reference.vega[0]))

    def test_all_near_expiry_positions_keep_unknown_components_nan(self) -> None:
        pg = portfolio_greeks(
            s=[100.0, 100.0],
            k=[100.0, 110.0],
            t=[_MIN_T_GREEKS / 10, _MIN_T_GREEKS / 10],
            r=0.05,
            sigma=[0.20, 0.25],
            is_call=[True, False],
            qty=[1.0, 1.0],
            lot_size=1,
        )
        assert math.isnan(pg.gamma)
        assert math.isnan(pg.theta)
        assert math.isnan(pg.vega)


class TestGammaExposure:
    """Gamma Exposure (GEX) estimation."""

    def test_basic_gex(self) -> None:
        strikes = [24000.0, 24500.0, 25000.0]
        oi_calls = [50000.0, 100000.0, 75000.0]
        oi_puts = [40000.0, 80000.0, 120000.0]
        gex = gamma_exposure(
            s=24500.0, strikes=strikes,
            oi_calls=oi_calls, oi_puts=oi_puts,
            t=7 / 365, r=0.065, sigma=0.15, lot_size=25,
        )
        assert gex.shape == (3,)

    def test_gex_sign_convention(self) -> None:
        """High call OI → positive GEX, high put OI → negative GEX."""
        # Only call OI, no puts
        gex_calls = gamma_exposure(
            s=100.0, strikes=[100.0],
            oi_calls=[100000.0], oi_puts=[0.0],
            t=30 / 365, r=0.05, sigma=0.20, lot_size=1,
        )
        assert float(gex_calls[0]) > 0

        # Only put OI, no calls
        gex_puts = gamma_exposure(
            s=100.0, strikes=[100.0],
            oi_calls=[0.0], oi_puts=[100000.0],
            t=30 / 365, r=0.05, sigma=0.20, lot_size=1,
        )
        assert float(gex_puts[0]) < 0

    def test_atm_max_gex(self) -> None:
        """ATM strikes should have highest absolute GEX per unit OI."""
        strikes = [90.0, 95.0, 100.0, 105.0, 110.0]
        uniform_oi = [10000.0] * 5
        gex = gamma_exposure(
            s=100.0, strikes=strikes,
            oi_calls=uniform_oi, oi_puts=[0.0] * 5,
            t=30 / 365, r=0.05, sigma=0.20, lot_size=1,
        )
        # ATM (index 2) should have highest GEX
        assert float(gex[2]) == max(float(g) for g in gex)

    def test_empty_oi(self) -> None:
        gex = gamma_exposure(
            s=100.0, strikes=[100.0],
            oi_calls=[0.0], oi_puts=[0.0],
            t=30 / 365, r=0.05, sigma=0.20,
        )
        assert abs(float(gex[0])) < 1e-10


class TestPerformance:
    """Performance benchmarks."""

    def test_10k_contracts_under_2sec(self) -> None:
        """Spec requirement: <2 seconds for 10,000 contracts."""
        import time

        rng = np.random.default_rng(42)
        n = 10_000
        s = np.full(n, 24500.0)
        k = rng.uniform(22000, 27000, n)
        t = rng.uniform(0.01, 0.25, n)
        sigma = rng.uniform(0.10, 0.50, n)
        is_call = rng.choice([True, False], n)

        start = time.perf_counter()
        bs_greeks(s, k, t, 0.065, sigma, is_call)
        elapsed = time.perf_counter() - start

        assert elapsed < 2.0, f"Greeks for 10k contracts took {elapsed:.2f}s (limit 2s)"

    def test_iv_solver_1k_contracts(self) -> None:
        """IV solver performance check."""
        import time

        rng = np.random.default_rng(42)
        n = 1_000
        s = np.full(n, 24500.0)
        k = rng.uniform(22000, 27000, n)
        t = rng.uniform(0.02, 0.25, n)
        sigma = rng.uniform(0.10, 0.50, n)
        prices = bs_price(s, k, t, 0.065, sigma, True)

        start = time.perf_counter()
        implied_volatility(prices, s, k, t, 0.065, True)
        elapsed = time.perf_counter() - start

        assert elapsed < 5.0, f"IV for 1k contracts took {elapsed:.2f}s (limit 5s)"
