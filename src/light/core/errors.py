# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Exception hierarchy for Light.

All Light exceptions inherit from LightError.
Catch specific subtypes in module code; catch LightError at top-level boundaries.
"""


class LightError(Exception):
    """Base exception for all Light errors."""


# ── Shared Accounting ─────────────────────────────────────────────────────────


class AccountingError(LightError):
    """Error in shared portfolio accounting or ledger state."""


# ── Data Layer ───────────────────────────────────────────────────────────────


class DataError(LightError):
    """Error in data ingestion, cleaning, or retrieval."""


class DataNotFoundError(DataError):
    """Requested data does not exist."""


class DataQualityError(DataError):
    """Data failed quality checks."""


class SymbolNotFoundError(DataError):
    """Symbol not found in the symbol master."""


class CorporateActionError(DataError):
    """Error in corporate action parsing or adjustment logic."""


class UnsupportedCorporateActionError(CorporateActionError):
    """Corporate action type is not supported by the current adjustment logic."""


# ── Cost Layer ───────────────────────────────────────────────────────────────


class CostError(LightError):
    """Error computing transaction costs."""


class UnsupportedInstrumentError(CostError):
    """Instrument type not supported by cost engine."""


# ── Backtest Layer ───────────────────────────────────────────────────────────


class BacktestError(LightError):
    """Error during backtesting."""


class LookaheadBiasError(BacktestError):
    """Detected lookahead bias in signal/trade timing."""


class InvariantViolationError(BacktestError):
    """Portfolio accounting invariant violated."""


# ── Execution Layer ──────────────────────────────────────────────────────────


class ExecutionError(LightError):
    """Error in order execution pipeline."""


class BrokerError(ExecutionError):
    """Error communicating with the broker."""


class BrokerConnectionError(BrokerError):
    """Failed to connect or maintain broker session."""


class OrderRejectedError(ExecutionError):
    """Order was rejected by risk gateway or broker."""

    def __init__(self, reason: str, order_id: str = "") -> None:
        self.reason = reason
        self.order_id = order_id
        super().__init__(f"Order {order_id} rejected: {reason}")


class RiskLimitBreachedError(ExecutionError):
    """Pre-trade risk check failed."""

    def __init__(self, rule: str, current_value: float, limit: float) -> None:
        self.rule = rule
        self.current_value = current_value
        self.limit = limit
        super().__init__(f"Risk limit breached: {rule} ({current_value:.2f} > {limit:.2f})")


class DuplicateOrderError(ExecutionError):
    """Duplicate order detected via idempotency key."""


class InvalidStateTransitionError(ExecutionError):
    """Invalid order state transition attempted."""


# ── Configuration ────────────────────────────────────────────────────────────


class ConfigError(LightError):
    """Error loading or validating configuration."""
