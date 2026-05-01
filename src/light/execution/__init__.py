# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Execution layer — broker adapters and paper trading."""

from light.execution.breeze_adapter import AuditLogger, BreezeAdapter, RateLimiter
from light.execution.engine import ExecutionEngine, ExecutionReport
from light.execution.live_ops import (
    FillCalibrator,
    GTTManager,
    LiveTradingSession,
    PaperToLiveGate,
    StaleQuoteDetector,
)
from light.execution.order_manager import OrderManager
from light.execution.paper_broker import PaperBroker
from light.execution.position_tracker import PositionTracker
from light.execution.risk_gateway import RiskCheckResult, RiskGateway
from light.execution.shadow_executor import (
    ShadowComparisonResult,
    ShadowExecutor,
    ShadowOrderRecord,
    ShadowQuoteSnapshot,
)
from light.execution.shadow_observe import (
    ShadowObservationReport,
    ShadowObservationSymbolReport,
    ShadowObservationTarget,
    run_shadow_quote_observation,
)

__all__ = [
    "AuditLogger",
    "BreezeAdapter",
    "ExecutionEngine",
    "ExecutionReport",
    "FillCalibrator",
    "GTTManager",
    "LiveTradingSession",
    "OrderManager",
    "PaperBroker",
    "PaperToLiveGate",
    "PositionTracker",
    "RateLimiter",
    "RiskCheckResult",
    "RiskGateway",
    "ShadowComparisonResult",
    "ShadowExecutor",
    "ShadowObservationReport",
    "ShadowObservationSymbolReport",
    "ShadowObservationTarget",
    "ShadowOrderRecord",
    "ShadowQuoteSnapshot",
    "StaleQuoteDetector",
    "run_shadow_quote_observation",
]
