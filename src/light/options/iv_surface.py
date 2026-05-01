# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Implied-volatility surface construction and analysis.

Fits SVI (Stochastic Volatility Inspired) parameterisation to per-strike
IVs, extracts key metrics (ATM IV, skew, term structure), stores daily
snapshots, and detects surface dislocations via fit residuals.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    import datetime as dt

    from numpy.typing import NDArray


# ---------------------------------------------------------------------------
# SVI parameterisation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SVIParams:
    """Raw SVI parameters:  w(k) = a + b * (rho * (k - m) + sqrt((k - m)^2 + sigma^2))

    where k = log(K/F) is log-moneyness, w = sigma_BS^2 * T (total variance).
    """

    a: float
    b: float
    rho: float
    m: float
    sigma: float

    def __post_init__(self) -> None:
        if not all(
            math.isfinite(value)
            for value in (self.a, self.b, self.rho, self.m, self.sigma)
        ):
            raise ValueError("SVI parameters must be finite")
        if self.b < 0:
            raise ValueError("SVI parameter b must be non-negative")
        if abs(self.rho) >= 1:
            raise ValueError("SVI parameter rho must satisfy |rho| < 1")
        if self.sigma <= 0:
            raise ValueError("SVI parameter sigma must be positive")
        min_total_var = self.a + self.b * self.sigma * math.sqrt(1 - self.rho**2)
        if min_total_var < 0:
            raise ValueError("SVI minimum total variance must be non-negative")

    def total_variance(self, k: float | NDArray[np.float64]) -> NDArray[np.float64]:
        """Evaluate SVI total-variance at log-moneyness k."""
        k_arr = np.atleast_1d(np.asarray(k, dtype=np.float64))
        diff = k_arr - self.m
        return np.asarray(
            self.a + self.b * (self.rho * diff + np.sqrt(diff**2 + self.sigma**2)),
            dtype=np.float64,
        )

    def implied_vol(
        self, k: float | NDArray[np.float64], t: float,
    ) -> NDArray[np.float64]:
        """Convert total variance to BS implied volatility."""
        w = self.total_variance(k)
        w_safe = np.maximum(w, 1e-12)
        return np.sqrt(w_safe / max(t, 1e-10))


# ---------------------------------------------------------------------------
# SVI fitting
# ---------------------------------------------------------------------------

_SVI_MAX_ITER = 200
_SVI_TOL = 1e-8
_NORMAL = NormalDist()
_MIN_SURFACE_T = 1e-10


def fit_svi(
    log_moneyness: NDArray[np.float64],
    market_iv: NDArray[np.float64],
    t: float,
) -> SVIParams:
    """Fit SVI to market implied volatilities via grid search + Nelder-Mead.

    Uses a simplified quasi-explicit approach: for fixed (rho, m, sigma),
    (a, b) can be found by linear regression, reducing the search to 3D.

    Parameters
    ----------
    log_moneyness : log(K / F) for each strike
    market_iv : Black-Scholes IV for each strike
    t : time to expiry in years
    """
    total_var = (market_iv**2) * t
    n = len(log_moneyness)
    if n < 3:
        # Fallback: flat vol
        avg_iv = float(np.mean(market_iv))
        return SVIParams(a=avg_iv**2 * t, b=0.0, rho=0.0, m=0.0, sigma=0.1)

    best_params = SVIParams(a=float(np.mean(total_var)), b=0.0, rho=0.0, m=0.0, sigma=0.1)
    best_err = float("inf")

    # Grid search over (rho, m, sigma)
    k_range = float(np.ptp(log_moneyness))
    k_mid = float(np.median(log_moneyness))

    for rho in np.linspace(-0.8, 0.2, 11):
        for m_offset in np.linspace(-0.3, 0.3, 7):
            m = k_mid + m_offset * max(k_range, 0.01)
            for sig_scale in np.linspace(0.05, 0.5, 5):
                sigma_val = sig_scale * max(k_range, 0.01)
                if sigma_val < 1e-6:
                    sigma_val = 0.01

                # Linear solve for (a, b) given (rho, m, sigma)
                diff = log_moneyness - m
                z = rho * diff + np.sqrt(diff**2 + sigma_val**2)

                # w = a + b * z  → least squares
                design_mat = np.column_stack([np.ones(n), z])
                try:
                    result, _, _, _ = np.linalg.lstsq(design_mat, total_var, rcond=None)
                except np.linalg.LinAlgError:
                    continue

                a_val, b_val = float(result[0]), float(result[1])
                if b_val < 0:
                    continue  # SVI requires b >= 0
                if abs(float(rho)) >= 1:
                    continue
                if sigma_val <= 0:
                    continue
                # Gatheral-Jacquier (2014): min total variance non-negative
                min_total_var = a_val + b_val * sigma_val * math.sqrt(1 - float(rho) ** 2)
                if min_total_var < 0:
                    continue

                params = SVIParams(a=a_val, b=b_val, rho=float(rho), m=m, sigma=sigma_val)
                fitted = params.total_variance(log_moneyness)
                err = float(np.mean((fitted - total_var) ** 2))

                if err < best_err:
                    best_err = err
                    best_params = params

    return best_params


# ---------------------------------------------------------------------------
# Surface snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IVSurfaceSlice:
    """IV surface for a single expiry date."""

    expiry: dt.date
    t: float  # time to expiry in years
    strikes: NDArray[np.float64]
    market_iv: NDArray[np.float64]
    svi_params: SVIParams
    fitted_iv: NDArray[np.float64]
    residuals: NDArray[np.float64]

    @property
    def rmse(self) -> float:
        return float(np.sqrt(np.mean(self.residuals**2)))


@dataclass(frozen=True, slots=True)
class IVSurface:
    """Full IV surface across multiple expiries."""

    date: dt.date
    spot: float
    slices: tuple[IVSurfaceSlice, ...]

    @property
    def expiries(self) -> list[dt.date]:
        return [s.expiry for s in self.slices]


@dataclass(frozen=True, slots=True)
class SurfaceMetrics:
    """Key metrics extracted from an IV surface."""

    date: dt.date
    atm_iv: float
    skew_25d: float  # 25-delta skew (put IV - call IV)
    term_slope: float  # near-term vs far-term ATM IV difference
    smile_curvature: float  # gamma of smile (second derivative at ATM)
    max_dislocation: float  # largest absolute residual


# ---------------------------------------------------------------------------
# Surface constructor
# ---------------------------------------------------------------------------


def build_surface_slice(
    expiry: dt.date,
    spot: float,
    strikes: NDArray[np.float64],
    market_iv: NDArray[np.float64],
    t: float,
    *,
    forward: float | None = None,
    risk_free_rate: float = 0.0,
    dividend_yield: float = 0.0,
) -> IVSurfaceSlice:
    """Build a single-expiry IV surface slice with SVI fit."""
    # Log-moneyness
    fwd = _resolve_forward_price(
        spot,
        t,
        forward=forward,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )
    log_k = np.log(strikes / fwd)

    # Fit SVI
    svi = fit_svi(log_k, market_iv, t)

    # Compute fitted IV
    fitted_iv = svi.implied_vol(log_k, t)
    residuals = market_iv - fitted_iv

    return IVSurfaceSlice(
        expiry=expiry,
        t=t,
        strikes=strikes,
        market_iv=market_iv,
        svi_params=svi,
        fitted_iv=fitted_iv,
        residuals=residuals,
    )


def build_surface(
    date: dt.date,
    spot: float,
    chain: list[dict[str, NDArray[np.float64] | dt.date | float]],
) -> IVSurface:
    """Build full IV surface from options chain data.

    Parameters
    ----------
    chain : list of dicts with keys:
        - 'expiry': dt.date
        - 'strikes': NDArray
        - 'market_iv': NDArray
        - 't': float (time to expiry in years)
    """
    slices = []
    for item in chain:
        forward_value = item.get("forward")
        risk_free_rate = item.get("risk_free_rate")
        dividend_yield = item.get("dividend_yield")
        s = build_surface_slice(
            expiry=item["expiry"],  # type: ignore[arg-type]
            spot=spot,
            strikes=item["strikes"],  # type: ignore[arg-type]
            market_iv=item["market_iv"],  # type: ignore[arg-type]
            t=item["t"],  # type: ignore[arg-type]
            forward=(
                float(forward_value)
                if isinstance(forward_value, int | float)
                else None
            ),
            risk_free_rate=(
                float(risk_free_rate)
                if isinstance(risk_free_rate, int | float)
                else 0.0
            ),
            dividend_yield=(
                float(dividend_yield)
                if isinstance(dividend_yield, int | float)
                else 0.0
            ),
        )
        slices.append(s)

    slices.sort(key=lambda x: x.expiry)
    return IVSurface(date=date, spot=spot, slices=tuple(slices))


# ---------------------------------------------------------------------------
# Metrics extraction
# ---------------------------------------------------------------------------


def _resolve_forward_price(
    spot: float,
    t: float,
    *,
    forward: float | None = None,
    risk_free_rate: float = 0.0,
    dividend_yield: float = 0.0,
) -> float:
    if forward is not None:
        if forward <= 0:
            raise ValueError("Forward price must be positive")
        return float(forward)
    return float(spot * math.exp((risk_free_rate - dividend_yield) * max(t, 0.0)))


def _log_moneyness_for_delta(
    svi_params: SVIParams,
    t: float,
    target_delta: float,
    *,
    is_put: bool,
) -> float:
    if not 0 < target_delta < 1:
        raise ValueError("target_delta must be between 0 and 1")

    t_safe = max(t, _MIN_SURFACE_T)
    sqrt_t = math.sqrt(t_safe)
    target_nd1 = 1.0 - target_delta if is_put else target_delta
    d1_target = _NORMAL.inv_cdf(target_nd1)
    sigma = float(svi_params.implied_vol(0.0, t_safe)[0])
    log_moneyness = 0.0

    for _ in range(12):
        log_moneyness = 0.5 * sigma * sigma * t_safe - d1_target * sigma * sqrt_t
        sigma_next = float(svi_params.implied_vol(log_moneyness, t_safe)[0])
        if abs(sigma_next - sigma) < 1e-8:
            break
        sigma = sigma_next

    return log_moneyness


def extract_metrics(surface: IVSurface) -> SurfaceMetrics:
    """Extract key surface metrics."""
    if not surface.slices:
        return SurfaceMetrics(
            date=surface.date,
            atm_iv=0.0,
            skew_25d=0.0,
            term_slope=0.0,
            smile_curvature=0.0,
            max_dislocation=0.0,
        )

    # Use nearest expiry for ATM IV and skew
    near = surface.slices[0]

    # ATM IV: interpolate at log_k = 0
    atm_iv = float(near.svi_params.implied_vol(0.0, near.t)[0])

    # 25-delta skew: evaluate the surface at the actual 25-delta strikes.
    put_k = _log_moneyness_for_delta(near.svi_params, near.t, 0.25, is_put=True)
    call_k = _log_moneyness_for_delta(near.svi_params, near.t, 0.25, is_put=False)
    iv_otm_put = float(near.svi_params.implied_vol(put_k, near.t)[0])
    iv_otm_call = float(near.svi_params.implied_vol(call_k, near.t)[0])
    skew_25d = iv_otm_put - iv_otm_call

    # Term structure slope (if 2+ expiries)
    if len(surface.slices) >= 2:
        far = surface.slices[-1]
        far_atm = float(far.svi_params.implied_vol(0.0, far.t)[0])
        term_slope = far_atm - atm_iv
    else:
        term_slope = 0.0

    # Smile curvature: second derivative of SVI at ATM
    dk = 0.01
    iv_up = float(near.svi_params.implied_vol(dk, near.t)[0])
    iv_dn = float(near.svi_params.implied_vol(-dk, near.t)[0])
    smile_curvature = (iv_up + iv_dn - 2 * atm_iv) / (dk**2)

    # Max dislocation
    max_disloc = max(float(np.max(np.abs(s.residuals))) for s in surface.slices)

    return SurfaceMetrics(
        date=surface.date,
        atm_iv=atm_iv,
        skew_25d=skew_25d,
        term_slope=term_slope,
        smile_curvature=smile_curvature,
        max_dislocation=max_disloc,
    )


# ---------------------------------------------------------------------------
# Dislocation detection
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Dislocation:
    """A detected surface dislocation (mispriced option)."""

    expiry: dt.date
    strike: float
    market_iv: float
    fitted_iv: float
    residual: float
    z_score: float


def detect_dislocations(
    surface: IVSurface,
    threshold_z: float = 2.0,
) -> list[Dislocation]:
    """Find strikes where market IV deviates significantly from SVI fit.

    Parameters
    ----------
    threshold_z : z-score threshold for flagging dislocations
    """
    dislocations: list[Dislocation] = []

    for sl in surface.slices:
        if len(sl.residuals) < 3:
            continue

        # MAD-based robust z-scores (Leys et al. 2013)
        med = float(np.median(sl.residuals))
        mad = float(np.median(np.abs(sl.residuals - med)))
        if mad < 1e-8:
            continue
        sigma_robust = 1.4826 * mad
        z_scores = (sl.residuals - med) / sigma_robust
        for i, z in enumerate(z_scores):
            if abs(float(z)) >= threshold_z:
                dislocations.append(
                    Dislocation(
                        expiry=sl.expiry,
                        strike=float(sl.strikes[i]),
                        market_iv=float(sl.market_iv[i]),
                        fitted_iv=float(sl.fitted_iv[i]),
                        residual=float(sl.residuals[i]),
                        z_score=float(z),
                    )
                )

    return dislocations
