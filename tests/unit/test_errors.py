# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for light.core.errors — exception hierarchy."""

from __future__ import annotations

from light.core.errors import (
    BacktestError,
    BrokerConnectionError,
    BrokerError,
    ConfigError,
    CostError,
    DataError,
    DataNotFoundError,
    DataQualityError,
    DuplicateOrderError,
    ExecutionError,
    InvalidStateTransitionError,
    InvariantViolationError,
    LightError,
    LookaheadBiasError,
    OrderRejectedError,
    RiskLimitBreachedError,
    SymbolNotFoundError,
    UnsupportedInstrumentError,
)


class TestErrorHierarchy:
    def test_all_inherit_from_light_error(self) -> None:
        errors = [
            DataError(),
            DataNotFoundError(),
            DataQualityError(),
            SymbolNotFoundError(),
            CostError(),
            UnsupportedInstrumentError(),
            BacktestError(),
            LookaheadBiasError(),
            InvariantViolationError(),
            ExecutionError(),
            BrokerError(),
            BrokerConnectionError(),
            OrderRejectedError("test"),
            RiskLimitBreachedError("test", 1.0, 0.5),
            DuplicateOrderError(),
            InvalidStateTransitionError(),
            ConfigError(),
        ]
        for err in errors:
            assert isinstance(err, LightError)

    def test_data_errors_are_data_error(self) -> None:
        assert isinstance(DataNotFoundError(), DataError)
        assert isinstance(DataQualityError(), DataError)
        assert isinstance(SymbolNotFoundError(), DataError)

    def test_execution_errors_are_execution_error(self) -> None:
        assert isinstance(BrokerError(), ExecutionError)
        assert isinstance(BrokerConnectionError(), ExecutionError)
        assert isinstance(OrderRejectedError("x"), ExecutionError)
        assert isinstance(DuplicateOrderError(), ExecutionError)

    def test_order_rejected_has_context(self) -> None:
        err = OrderRejectedError("position limit exceeded", "ord-123")
        assert err.reason == "position limit exceeded"
        assert err.order_id == "ord-123"
        assert "ord-123" in str(err)

    def test_risk_limit_has_context(self) -> None:
        err = RiskLimitBreachedError("max_position", 25.0, 20.0)
        assert err.rule == "max_position"
        assert err.current_value == 25.0
        assert err.limit == 20.0
        assert "25.00" in str(err)
