# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Volatility targeting - scale positions to hit a portfolio vol target."""

from __future__ import annotations

import math

import numpy as np


class VolatilityTargeter:
    """Scale position sizes so realised portfolio vol tracks a target level.

    Uses a close-to-close estimator (rolling std x sqrt(252)) to measure realised
    volatility, then derives a scalar: target_vol / realised_vol, capped at
    *max_leverage*.

    Args:
        target_vol: Annualised volatility target (e.g. 0.12 for 12 %).
        lookback: Number of daily returns used for the vol estimate.
        max_leverage: Upper bound on the position scalar.
    """

    # ── Construction ─────────────────────────────────────────────────────

    def __init__(
        self,
        target_vol: float = 0.12,
        lookback: int = 20,
        max_leverage: float = 2.0,
    ) -> None:
        if target_vol <= 0:
            msg = f"target_vol must be positive, got {target_vol}"
            raise ValueError(msg)
        if lookback < 2:
            msg = f"lookback must be >= 2, got {lookback}"
            raise ValueError(msg)
        if max_leverage <= 0:
            msg = f"max_leverage must be positive, got {max_leverage}"
            raise ValueError(msg)

        self._target_vol = target_vol
        self._lookback = lookback
        self._max_leverage = max_leverage

    # ── Public properties ────────────────────────────────────────────────

    @property
    def target_vol(self) -> float:
        """Annualised volatility target."""
        return self._target_vol

    @property
    def lookback(self) -> int:
        """Number of daily returns in the estimation window."""
        return self._lookback

    @property
    def max_leverage(self) -> float:
        """Maximum allowed position scalar."""
        return self._max_leverage

    # ── Core API ─────────────────────────────────────────────────────────

    def realized_volatility(
        self,
        returns: list[float],
        annualize: bool = True,
    ) -> float:
        """Close-to-close realised volatility over the lookback window.

        Args:
            returns: Sequence of simple daily returns.
            annualize: If *True* multiply by √252 to annualise.

        Returns:
            Estimated volatility (annualised by default).
        """
        window = returns[-self._lookback :]
        arr = np.asarray(window, dtype=np.float64)
        std: float = float(arr.std(ddof=1))
        if annualize:
            std *= math.sqrt(252)
        return std

    def compute_position_scalar(self, returns: list[float]) -> float:
        """Derive the scalar that maps base size → vol-targeted size.

        Returns 1.0 when insufficient data is available.

        Args:
            returns: Sequence of simple daily returns.

        Returns:
            Scalar capped at *max_leverage*.
        """
        if len(returns) < self._lookback:
            return 1.0

        rvol = self.realized_volatility(returns, annualize=True)
        if rvol <= 0:
            return 1.0  # no scaling when vol is unmeasurable

        raw = self._target_vol / rvol
        return min(raw, self._max_leverage)

    def scale_quantity(self, base_quantity: int, returns: list[float]) -> int:
        """Apply the vol-targeting scalar to a base position size.

        Args:
            base_quantity: Unsigned base quantity (shares / contracts).
            returns: Sequence of simple daily returns.

        Returns:
            Adjusted integer quantity (≥ 0).
        """
        scalar = self.compute_position_scalar(returns)
        scaled = base_quantity * scalar
        return max(0, round(scaled))
