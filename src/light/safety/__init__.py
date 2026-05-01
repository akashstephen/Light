# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Safety module — kill switch and circuit breakers."""

from __future__ import annotations

from light.safety.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerLevel,
    CircuitBreakerState,
)
from light.safety.kill_switch import KillSwitch, KillSwitchResult

__all__ = [
    "CircuitBreaker",
    "CircuitBreakerLevel",
    "CircuitBreakerState",
    "KillSwitch",
    "KillSwitchResult",
]
