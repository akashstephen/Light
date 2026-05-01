# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Exposure monitoring for portfolio risk management.

Tracks gross, net, per-sector, and per-stock exposure limits
and detects breaches against configured thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from light.core.types import Position


# ── Data Types ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ExposureBreach:
    """A single exposure limit breach."""

    breach_type: str
    limit: float
    actual: float
    details: str


@dataclass(frozen=True)
class ExposureReport:
    """Immutable snapshot of portfolio exposure metrics."""

    gross_exposure: float
    net_exposure: float
    gross_pct: float
    net_pct: float
    sector_exposures: dict[str, float]
    breaches: tuple[ExposureBreach, ...]


# ── Monitor ──────────────────────────────────────────────────────────────────


@dataclass
class ExposureMonitor:
    """Monitors portfolio exposure against configurable limits.

    Attributes:
        max_gross_pct: Maximum gross exposure as fraction of equity (1.5 = 150%).
        max_net_pct: Maximum absolute net exposure as fraction of equity.
        max_single_stock_pct: Maximum single-stock exposure as fraction of equity.
        max_sector_pct: Optional per-sector cap as fraction of equity.
    """

    max_gross_pct: float = 1.5
    max_net_pct: float = 0.5
    max_single_stock_pct: float = 0.10
    max_sector_pct: float | None = None
    _sector_map: dict[str, str] = field(default_factory=dict, repr=False)

    # ── Public API ───────────────────────────────────────────────────────

    def set_sector_map(self, mapping: dict[str, str]) -> None:
        """Set the symbol → sector mapping.

        Args:
            mapping: Dict mapping symbol strings to sector names.
        """
        self._sector_map = dict(mapping)

    def check_exposure(
        self,
        positions: list[Position],
        total_equity: float,
    ) -> ExposureReport:
        """Compute exposure metrics and detect limit breaches.

        Args:
            positions: Current portfolio positions.
            total_equity: Total portfolio equity (cash + positions).

        Returns:
            An ExposureReport with all metrics and any breaches.
        """
        gross = sum(abs(p.market_value) for p in positions)
        net = sum(p.market_value for p in positions)

        gross_pct = gross / total_equity if total_equity != 0.0 else 0.0
        net_pct = net / total_equity if total_equity != 0.0 else 0.0

        sector_exposures = self.get_sector_exposure(positions, total_equity)
        breaches = self._detect_breaches(
            positions, total_equity, gross_pct, net_pct, sector_exposures,
        )

        return ExposureReport(
            gross_exposure=gross,
            net_exposure=net,
            gross_pct=gross_pct,
            net_pct=net_pct,
            sector_exposures=sector_exposures,
            breaches=tuple(breaches),
        )

    def get_sector_exposure(
        self,
        positions: list[Position],
        total_equity: float,
    ) -> dict[str, float]:
        """Compute per-sector exposure as a fraction of total equity.

        Args:
            positions: Current portfolio positions.
            total_equity: Total portfolio equity.

        Returns:
            Dict mapping sector name to exposure fraction.
        """
        sector_values: dict[str, float] = {}
        for p in positions:
            sector = self._sector_map.get(p.symbol, "Unknown")
            sector_values[sector] = sector_values.get(sector, 0.0) + abs(p.market_value)

        if total_equity == 0.0:
            return {s: 0.0 for s in sector_values}

        return {s: v / total_equity for s, v in sector_values.items()}

    # ── Private helpers ──────────────────────────────────────────────────

    def _detect_breaches(
        self,
        positions: list[Position],
        total_equity: float,
        gross_pct: float,
        net_pct: float,
        sector_exposures: dict[str, float],
    ) -> list[ExposureBreach]:
        breaches: list[ExposureBreach] = []

        if gross_pct > self.max_gross_pct:
            breaches.append(
                ExposureBreach(
                    breach_type="gross_exposure",
                    limit=self.max_gross_pct,
                    actual=gross_pct,
                    details=f"Gross exposure {gross_pct:.2%} exceeds {self.max_gross_pct:.2%}",
                )
            )

        if abs(net_pct) > self.max_net_pct:
            breaches.append(
                ExposureBreach(
                    breach_type="net_exposure",
                    limit=self.max_net_pct,
                    actual=net_pct,
                    details=f"Net exposure {net_pct:.2%} exceeds {self.max_net_pct:.2%}",
                )
            )

        if total_equity != 0.0:
            for p in positions:
                stock_pct = abs(p.market_value) / total_equity
                if stock_pct > self.max_single_stock_pct:
                    breaches.append(
                        ExposureBreach(
                            breach_type="single_stock",
                            limit=self.max_single_stock_pct,
                            actual=stock_pct,
                            details=(
                                f"{p.symbol} at {stock_pct:.2%}"
                                f" exceeds {self.max_single_stock_pct:.2%}"
                            ),
                        )
                    )

        if self.max_sector_pct is not None:
            for sector, pct in sector_exposures.items():
                if pct > self.max_sector_pct:
                    breaches.append(
                        ExposureBreach(
                            breach_type="sector_exposure",
                            limit=self.max_sector_pct,
                            actual=pct,
                            details=(
                                f"Sector {sector} at {pct:.2%}"
                                f" exceeds {self.max_sector_pct:.2%}"
                            ),
                        )
                    )

        return breaches
