# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Circuit breakers — automatic trading halts based on risk thresholds."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from light.core.config import RiskConfig


class CircuitBreakerLevel(StrEnum):
    NORMAL = "normal"
    LEVEL_1 = "level_1"  # drawdown_level1_pct exceeded
    LEVEL_2 = "level_2"  # drawdown_level2_pct exceeded
    KILL = "kill"  # drawdown_kill_switch_pct exceeded


@dataclass(frozen=True)
class CircuitBreakerState:
    """Snapshot of circuit breaker state at a point in time."""

    level: CircuitBreakerLevel
    drawdown_pct: float
    peak_equity: float
    current_equity: float
    triggered_at: datetime | None = None


class CircuitBreaker:
    """Monitors portfolio drawdown and triggers protective actions.

    Three levels based on RiskConfig:
    - Level 1 (e.g. 10%): Reduce position sizes by 50%, alert WARNING
    - Level 2 (e.g. 15%): Stop new entries, only allow exits, alert CRITICAL
    - Kill (e.g. 25%): Trigger full kill switch, alert CRITICAL
    """

    def __init__(self, risk_config: RiskConfig) -> None:
        self.risk_config = risk_config
        self.peak_equity: float = 0.0
        self.current_level = CircuitBreakerLevel.NORMAL
        self._current_equity: float = 0.0
        self._triggered_at: datetime | None = None
        self.logger = logging.getLogger("light.circuit_breaker")

    def update(self, current_equity: float) -> CircuitBreakerState:
        """Update with latest equity value. Returns current state.

        Tracks high-water mark (peak equity) and computes drawdown.
        Transitions between levels as drawdown deepens or recovers.
        """
        if current_equity > self.peak_equity:
            self.peak_equity = current_equity

        self._current_equity = current_equity

        # Compute drawdown percentage from peak
        if self.peak_equity > 0:
            drawdown_pct = (
                (self.peak_equity - current_equity) / self.peak_equity
            ) * 100.0
        else:
            drawdown_pct = 0.0

        previous_level = self.current_level

        # Determine level (check most severe first)
        if drawdown_pct >= self.risk_config.drawdown_kill_switch_pct:
            self.current_level = CircuitBreakerLevel.KILL
        elif drawdown_pct >= self.risk_config.drawdown_level2_pct:
            self.current_level = CircuitBreakerLevel.LEVEL_2
        elif drawdown_pct >= self.risk_config.drawdown_level1_pct:
            self.current_level = CircuitBreakerLevel.LEVEL_1
        else:
            self.current_level = CircuitBreakerLevel.NORMAL
            self._triggered_at = None

        # Record when first entering a non-normal state
        if (
            self.current_level != CircuitBreakerLevel.NORMAL
            and previous_level == CircuitBreakerLevel.NORMAL
        ):
            self._triggered_at = datetime.now(UTC)

        # Log transitions
        if self.current_level != previous_level:
            self._log_transition(drawdown_pct)

        return CircuitBreakerState(
            level=self.current_level,
            drawdown_pct=drawdown_pct,
            peak_equity=self.peak_equity,
            current_equity=current_equity,
            triggered_at=self._triggered_at,
        )

    def reset(self, new_peak: float | None = None) -> None:
        """Reset circuit breaker (e.g., after kill switch deactivation)."""
        self.current_level = CircuitBreakerLevel.NORMAL
        self._triggered_at = None
        if new_peak is not None:
            self.peak_equity = new_peak
            self._current_equity = new_peak
        else:
            self.peak_equity = 0.0
            self._current_equity = 0.0

    def can_open_new_position(self) -> bool:
        """Returns False if Level 2 or Kill is active."""
        return self.current_level in (
            CircuitBreakerLevel.NORMAL,
            CircuitBreakerLevel.LEVEL_1,
        )

    def position_size_multiplier(self) -> float:
        """Returns 1.0 normally, 0.5 at Level 1, 0.0 at Level 2+."""
        if self.current_level == CircuitBreakerLevel.NORMAL:
            return 1.0
        if self.current_level == CircuitBreakerLevel.LEVEL_1:
            return 0.5
        return 0.0

    def get_state(self) -> CircuitBreakerState:
        """Get current circuit breaker state."""
        if self.peak_equity > 0:
            drawdown_pct = (
                (self.peak_equity - self._current_equity) / self.peak_equity
            ) * 100.0
        else:
            drawdown_pct = 0.0

        return CircuitBreakerState(
            level=self.current_level,
            drawdown_pct=drawdown_pct,
            peak_equity=self.peak_equity,
            current_equity=self._current_equity,
            triggered_at=self._triggered_at,
        )

    def _log_transition(self, drawdown_pct: float) -> None:
        """Log circuit breaker level transitions."""
        if self.current_level == CircuitBreakerLevel.NORMAL:
            self.logger.info(
                "Circuit breaker returned to NORMAL (drawdown: %.2f%%)",
                drawdown_pct,
            )
        elif self.current_level == CircuitBreakerLevel.LEVEL_1:
            self.logger.warning(
                "Circuit breaker LEVEL 1 triggered (drawdown: %.2f%%)",
                drawdown_pct,
            )
        elif self.current_level == CircuitBreakerLevel.LEVEL_2:
            self.logger.critical(
                "Circuit breaker LEVEL 2 triggered (drawdown: %.2f%%)",
                drawdown_pct,
            )
        else:
            self.logger.critical(
                "Circuit breaker KILL level triggered (drawdown: %.2f%%)",
                drawdown_pct,
            )
