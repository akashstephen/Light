# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Black-Scholes-Merton options Greeks engine.

Vectorised NumPy implementation targeting <2 s for 10 000 contracts.
All inputs and outputs use *annualised* conventions:
  - ``r``  : continuously-compounded risk-free rate (e.g. 0.065)
  - ``t``  : time to expiry **in years** (e.g. 30 / 365)
  - ``sigma``: annualised implied volatility (e.g. 0.18)
  - ``q``  : continuous dividend yield (default 0)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

    from numpy.typing import NDArray

# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GreeksResult:
    """Greeks for a single option or a vectorised array of options."""

    price: NDArray[np.float64]
    delta: NDArray[np.float64]
    gamma: NDArray[np.float64]
    theta: NDArray[np.float64]
    vega: NDArray[np.float64]
    rho: NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class PortfolioGreeks:
    """Aggregate Greeks across a portfolio of options positions."""

    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


# ---------------------------------------------------------------------------
# Core Black-Scholes-Merton formulae (vectorised)
# ---------------------------------------------------------------------------

_SQRT_2PI = math.sqrt(2.0 * math.pi)
_MIN_T = 1e-10  # avoid division by zero near expiry
_MIN_T_GREEKS = 1.0 / (252 * 390)  # ~1 minute — below this, Greeks are NaN


def _ensure_array(x: float | NDArray[np.float64]) -> NDArray[np.float64]:
    return np.atleast_1d(np.asarray(x, dtype=np.float64))


def _require_bsm_inputs(
    s: NDArray[np.float64],
    k: NDArray[np.float64],
    t: NDArray[np.float64],
    sigma: NDArray[np.float64] | None = None,
) -> None:
    if np.any(s <= 0):
        raise ValueError("Spot prices must be positive")
    if np.any(k <= 0):
        raise ValueError("Strike prices must be positive")
    if np.any(t < 0):
        raise ValueError("Time to expiry must be non-negative")
    if sigma is not None and np.any(sigma < 0):
        raise ValueError("Volatility must be non-negative")


def _bs_price_arrays(
    s_a: NDArray[np.float64],
    k_a: NDArray[np.float64],
    t_a: NDArray[np.float64],
    r_a: NDArray[np.float64],
    sig_a: NDArray[np.float64],
    is_call_arr: NDArray[np.bool_],
    q_a: NDArray[np.float64],
) -> NDArray[np.float64]:
    d1, d2 = _d1d2(s_a, k_a, t_a, r_a, sig_a, q_a)
    df = np.exp(-r_a * t_a)
    dq = np.exp(-q_a * t_a)
    call_price = s_a * dq * _norm_cdf(d1) - k_a * df * _norm_cdf(d2)
    put_price = k_a * df * _norm_cdf(-d2) - s_a * dq * _norm_cdf(-d1)
    return np.where(is_call_arr, call_price, put_price)


def _d1d2(
    s: NDArray[np.float64],
    k: NDArray[np.float64],
    t: NDArray[np.float64],
    r: NDArray[np.float64],
    sigma: NDArray[np.float64],
    q: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Compute d1 and d2."""
    t_safe = np.maximum(t, _MIN_T)
    sqrt_t = np.sqrt(t_safe)
    sigma_safe = np.maximum(sigma, 1e-12)
    d1 = (np.log(s / k) + (r - q + 0.5 * sigma_safe**2) * t_safe) / (
        sigma_safe * sqrt_t
    )
    d2 = d1 - sigma_safe * sqrt_t
    return d1, d2


def _norm_cdf(x: NDArray[np.float64]) -> NDArray[np.float64]:
    """Standard-normal CDF (delegates to scipy-free erfc)."""
    result: NDArray[np.float64] = 0.5 * (1.0 + np.vectorize(math.erf)(x / math.sqrt(2.0)))
    return result


def _norm_pdf(x: NDArray[np.float64]) -> NDArray[np.float64]:
    """Standard-normal PDF."""
    return np.exp(-0.5 * x**2) / _SQRT_2PI


# ---------------------------------------------------------------------------
# Public API — pricing
# ---------------------------------------------------------------------------


def bs_price(
    s: float | NDArray[np.float64],
    k: float | NDArray[np.float64],
    t: float | NDArray[np.float64],
    r: float | NDArray[np.float64],
    sigma: float | NDArray[np.float64],
    is_call: bool | NDArray[np.bool_] = True,
    q: float | NDArray[np.float64] = 0.0,
) -> NDArray[np.float64]:
    """Black-Scholes-Merton option price (European).

    Parameters
    ----------
    s : spot price
    k : strike price
    t : time to expiry in years
    r : risk-free rate (annualised, continuous)
    sigma : implied volatility (annualised)
    is_call : True for call, False for put
    q : continuous dividend yield
    """
    s_a, k_a, t_a, r_a, sig_a, q_a = (
        _ensure_array(x) for x in (s, k, t, r, sigma, q)
    )
    _require_bsm_inputs(s_a, k_a, t_a, sig_a)
    is_call_arr = np.atleast_1d(np.asarray(is_call))
    return _bs_price_arrays(s_a, k_a, t_a, r_a, sig_a, is_call_arr, q_a)


# ---------------------------------------------------------------------------
# Public API — Greeks
# ---------------------------------------------------------------------------


def bs_greeks(
    s: float | NDArray[np.float64],
    k: float | NDArray[np.float64],
    t: float | NDArray[np.float64],
    r: float | NDArray[np.float64],
    sigma: float | NDArray[np.float64],
    is_call: bool | NDArray[np.bool_] = True,
    q: float | NDArray[np.float64] = 0.0,
) -> GreeksResult:
    """Compute all first-order Greeks plus gamma.

    Returns
    -------
    GreeksResult with price, delta, gamma, theta (per calendar day), vega, rho.
    """
    s_a, k_a, t_a, r_a, sig_a, q_a = (
        _ensure_array(x) for x in (s, k, t, r, sigma, q)
    )
    _require_bsm_inputs(s_a, k_a, t_a, sig_a)
    t_safe = np.maximum(t_a, _MIN_T)
    near_expiry = t_a < _MIN_T_GREEKS
    sqrt_t = np.sqrt(t_safe)
    sig_safe = np.maximum(sig_a, 1e-12)
    d1, d2 = _d1d2(s_a, k_a, t_safe, r_a, sig_a, q_a)
    nd1 = _norm_cdf(d1)
    nd2 = _norm_cdf(d2)
    phi_d1 = _norm_pdf(d1)
    df = np.exp(-r_a * t_safe)
    dq = np.exp(-q_a * t_safe)

    is_call_arr = np.atleast_1d(np.asarray(is_call))

    # Price
    call_price = s_a * dq * nd1 - k_a * df * nd2
    put_price = k_a * df * _norm_cdf(-d2) - s_a * dq * _norm_cdf(-d1)
    price = np.where(is_call_arr, call_price, put_price)

    # Delta
    call_delta = dq * nd1
    put_delta = -dq * _norm_cdf(-d1)
    delta = np.where(is_call_arr, call_delta, put_delta)

    # Gamma (same for calls and puts) — use sig_safe consistent with _d1d2
    gamma = dq * phi_d1 / (s_a * sig_safe * sqrt_t)

    # Theta (per calendar day = annual theta / 365) — use sig_safe consistent with _d1d2
    common_theta = -dq * s_a * phi_d1 * sig_safe / (2.0 * sqrt_t)
    call_theta = (
        common_theta
        + q_a * s_a * dq * nd1
        - r_a * k_a * df * nd2
    )
    put_theta = (
        common_theta
        - q_a * s_a * dq * _norm_cdf(-d1)
        + r_a * k_a * df * _norm_cdf(-d2)
    )
    theta = np.where(is_call_arr, call_theta, put_theta) / 365.0

    # Vega (per 1% vol move = vega / 100)
    vega_annual = s_a * dq * phi_d1 * sqrt_t
    vega = vega_annual / 100.0

    # Rho (per 1% rate move)
    call_rho = k_a * t_safe * df * nd2 / 100.0
    put_rho = -k_a * t_safe * df * _norm_cdf(-d2) / 100.0
    rho = np.where(is_call_arr, call_rho, put_rho)

    # Near-expiry: gamma/vega/theta unreliable, delta → intrinsic
    if np.any(near_expiry):
        itm_call = s_a > k_a
        itm_put = s_a < k_a
        intrinsic_delta = np.where(
            is_call_arr,
            np.where(itm_call, 1.0, 0.0),
            np.where(itm_put, -1.0, 0.0),
        )
        delta = np.where(near_expiry, intrinsic_delta, delta)
        gamma = np.where(near_expiry, np.nan, gamma)
        theta = np.where(near_expiry, np.nan, theta)
        vega = np.where(near_expiry, np.nan, vega)

    return GreeksResult(
        price=price,
        delta=delta,
        gamma=gamma,
        theta=theta,
        vega=vega,
        rho=rho,
    )


# ---------------------------------------------------------------------------
# Implied Volatility — Newton-Raphson
# ---------------------------------------------------------------------------

_IV_MAX_ITER = 100
_IV_TOL = 1e-8
_IV_LOWER = 1e-6
_IV_UPPER = 5.0  # 500% vol cap
_ARB_PRICE_TOL = 0.01  # 1 paisa — minimum meaningful price for INR options


def implied_volatility(
    market_price: float | NDArray[np.float64],
    s: float | NDArray[np.float64],
    k: float | NDArray[np.float64],
    t: float | NDArray[np.float64],
    r: float | NDArray[np.float64],
    is_call: bool | NDArray[np.bool_] = True,
    q: float | NDArray[np.float64] = 0.0,
) -> NDArray[np.float64]:
    """Solve for implied volatility via Newton-Raphson with bisection fallback.

    Returns NaN for contracts where the solver fails to converge
    (deep OTM options with near-zero premium, or arbitrage violations).
    """
    mkt = _ensure_array(market_price)
    s_a, k_a, t_a, r_a, q_a = (
        _ensure_array(x) for x in (s, k, t, r, q)
    )
    _require_bsm_inputs(s_a, k_a, t_a)
    is_call_arr = np.atleast_1d(np.asarray(is_call))
    t_safe = np.maximum(t_a, _MIN_T)

    # Invalid market prices — no valid IV exists for non-positive prices
    invalid_price = mkt <= 0

    # Intrinsic value check — negative time value means no valid IV
    df = np.exp(-r_a * t_safe)
    dq = np.exp(-q_a * t_safe)
    intrinsic = np.where(
        is_call_arr,
        np.maximum(s_a * dq - k_a * df, 0.0),
        np.maximum(k_a * df - s_a * dq, 0.0),
    )
    # Market price below intrinsic → arbitrage violation (1 paisa tolerance)
    arb_violation = mkt < intrinsic - _ARB_PRICE_TOL

    # Initial guess: Brenner-Subrahmanyam approximation, clamped
    sigma = np.sqrt(2.0 * np.pi / t_safe) * mkt / s_a
    sigma = np.clip(sigma, 0.01, 2.0)

    # Track bisection bounds
    lo = np.full_like(sigma, _IV_LOWER)
    hi = np.full_like(sigma, _IV_UPPER)

    for _ in range(_IV_MAX_ITER):
        price = _bs_price_arrays(s_a, k_a, t_safe, r_a, sigma, is_call_arr, q_a)
        diff = price - mkt

        converged = np.abs(diff) < _IV_TOL
        if np.all(converged):
            break

        # Update bisection bounds
        lo = np.where(diff < 0, np.maximum(lo, sigma), lo)
        hi = np.where(diff > 0, np.minimum(hi, sigma), hi)

        # Newton step
        d1, _ = _d1d2(s_a, k_a, t_safe, r_a, sigma, q_a)
        vega_raw = s_a * dq * _norm_pdf(d1) * np.sqrt(t_safe)

        # Use Newton where vega is large enough, bisection otherwise
        use_newton = vega_raw > 1e-10
        newton_update = np.where(use_newton, diff / np.maximum(vega_raw, 1e-12), 0.0)
        sigma_newton = sigma - newton_update
        sigma_bisect = 0.5 * (lo + hi)

        # Choose Newton when it stays in bounds, bisection otherwise
        in_bounds = (sigma_newton > lo) & (sigma_newton < hi)
        sigma = np.where(
            converged, sigma,
            np.where(use_newton & in_bounds, sigma_newton, sigma_bisect),
        )
        sigma = np.clip(sigma, _IV_LOWER, _IV_UPPER)

    # Mark non-converged, arbitrage-violating, or invalid-price as NaN
    final_price = _bs_price_arrays(s_a, k_a, t_safe, r_a, sigma, is_call_arr, q_a)
    not_converged = np.abs(final_price - mkt) > _IV_TOL * 100
    sigma = np.where(not_converged | arb_violation | invalid_price, np.nan, sigma)

    return sigma


# ---------------------------------------------------------------------------
# Portfolio Greeks aggregation
# ---------------------------------------------------------------------------


def _aggregate_portfolio_component(
    values: NDArray[np.float64],
    weights: NDArray[np.float64],
) -> float:
    weighted = np.where(weights == 0.0, 0.0, weights * values)
    if not np.isfinite(weighted).any():
        return float("nan")
    return float(np.nansum(weighted))


def portfolio_greeks(
    s: Sequence[float],
    k: Sequence[float],
    t: Sequence[float],
    r: float,
    sigma: Sequence[float],
    is_call: Sequence[bool],
    qty: Sequence[float],
    q: float = 0.0,
    lot_size: int = 1,
) -> PortfolioGreeks:
    """Aggregate position-weighted Greeks across a portfolio.

    Parameters
    ----------
    qty : signed quantity per contract (positive=long, negative=short)
    lot_size : contracts per lot (e.g. 25 for Nifty options)
    """
    if lot_size <= 0:
        raise ValueError("lot_size must be positive")

    lengths = {
        "s": len(s),
        "k": len(k),
        "t": len(t),
        "sigma": len(sigma),
        "is_call": len(is_call),
        "qty": len(qty),
    }
    expected = lengths["s"]
    mismatched = {name: length for name, length in lengths.items() if length != expected}
    if mismatched:
        mismatch_text = ", ".join(f"{name}={length}" for name, length in lengths.items())
        raise ValueError(f"Portfolio Greek inputs must have matching lengths: {mismatch_text}")
    if expected == 0:
        return PortfolioGreeks(delta=0.0, gamma=0.0, theta=0.0, vega=0.0, rho=0.0)

    g = bs_greeks(
        np.array(s),
        np.array(k),
        np.array(t),
        r,
        np.array(sigma),
        np.array(is_call),
        q,
    )
    weights = np.array(qty, dtype=np.float64) * lot_size
    return PortfolioGreeks(
        delta=float(np.sum(weights * g.delta)),
        gamma=_aggregate_portfolio_component(g.gamma, weights),
        theta=_aggregate_portfolio_component(g.theta, weights),
        vega=_aggregate_portfolio_component(g.vega, weights),
        rho=float(np.sum(weights * g.rho)),
    )


# ---------------------------------------------------------------------------
# Gamma Exposure (GEX) estimation
# ---------------------------------------------------------------------------


def gamma_exposure(
    s: float,
    strikes: Sequence[float],
    oi_calls: Sequence[float],
    oi_puts: Sequence[float],
    t: float,
    r: float,
    sigma: float | Sequence[float] | NDArray[np.float64],
    lot_size: int = 25,
    q: float = 0.0,
) -> NDArray[np.float64]:
    """Per-strike Gamma Exposure (GEX) from open interest data.

    GEX_strike = gamma_strike * OI * lot_size * spot^2 * 0.01
    (convention: call OI adds gamma, put OI subtracts -- dealers are
    assumed net short calls and net long puts from retail flow).

    Returns array of GEX per strike; sum gives aggregate GEX.
    """
    k_arr = np.array(strikes, dtype=np.float64)
    sig_arr = np.atleast_1d(np.asarray(sigma, dtype=np.float64)) * np.ones_like(k_arr)

    call_g = bs_greeks(s, k_arr, t, r, sig_arr, is_call=True, q=q)
    put_g = bs_greeks(s, k_arr, t, r, sig_arr, is_call=False, q=q)

    oi_c = np.array(oi_calls, dtype=np.float64)
    oi_p = np.array(oi_puts, dtype=np.float64)

    # Dealer gamma: short calls → +gamma, short puts → -gamma
    gex = (
        call_g.gamma * oi_c * lot_size * s * s * 0.01
        - put_g.gamma * oi_p * lot_size * s * s * 0.01
    )
    return gex
