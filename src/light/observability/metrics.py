# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Observability — M-25: Metrics collection and structured logging.

Provides a metrics collection layer that aggregates system, strategy,
and execution metrics. Designed to feed Grafana/TimescaleDB but works
standalone for testing and local development.
"""

from __future__ import annotations

import json
import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger("light.observability")


# ── Enums ────────────────────────────────────────────────────────────────────


class MetricType(Enum):
    COUNTER = auto()
    GAUGE = auto()
    HISTOGRAM = auto()


class SystemStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"


# ── Data Classes ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MetricPoint:
    """A single metric observation."""

    name: str
    value: float
    metric_type: MetricType
    labels: dict[str, str] = field(default_factory=dict)
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(UTC),
    )


@dataclass(frozen=True)
class StrategyMetricsSnapshot:
    """Snapshot of strategy-level metrics for dashboard consumption."""

    strategy_id: str
    pnl: float
    return_pct: float
    sharpe: float
    max_drawdown: float
    win_rate: float
    trade_count: int
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(UTC),
    )


@dataclass(frozen=True)
class ExecutionMetricsSnapshot:
    """Snapshot of execution quality metrics."""

    orders_submitted: int
    orders_filled: int
    orders_rejected: int
    avg_fill_latency_ms: float
    avg_slippage_bps: float
    broker_errors: int
    fill_rate_pct: float
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(UTC),
    )


@dataclass(frozen=True)
class SystemHealthSnapshot:
    """Overall system health snapshot."""

    status: SystemStatus
    uptime_seconds: float
    active_strategies: int
    open_positions: int
    pending_orders: int
    broker_connected: bool
    kill_switch_active: bool
    last_reconciliation_clean: bool
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(UTC),
    )


# ── Metrics Collector ────────────────────────────────────────────────────────


class MetricsCollector:
    """Collects and aggregates metrics for observability.

    Accumulator for counters, gauges, and histograms.
    Supports export to JSON lines for Grafana/Loki ingestion.
    """

    def __init__(self) -> None:
        self._counters: dict[str, float] = defaultdict(float)
        self._gauges: dict[str, float] = {}
        self._histograms: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=10_000))
        self._points: list[MetricPoint] = []
        self._start_time = time.monotonic()

    # ── Counter ───────────────────────────────────────────────────────

    def increment(
        self, name: str, value: float = 1.0, **labels: str,
    ) -> None:
        """Increment a counter metric."""
        key = self._make_key(name, labels)
        self._counters[key] += value
        self._points.append(
            MetricPoint(
                name=name,
                value=self._counters[key],
                metric_type=MetricType.COUNTER,
                labels=labels,
            ),
        )

    def get_counter(self, name: str, **labels: str) -> float:
        """Get the current value of a counter."""
        key = self._make_key(name, labels)
        return self._counters.get(key, 0.0)

    # ── Gauge ─────────────────────────────────────────────────────────

    def set_gauge(
        self, name: str, value: float, **labels: str,
    ) -> None:
        """Set a gauge metric to an absolute value."""
        key = self._make_key(name, labels)
        self._gauges[key] = value
        self._points.append(
            MetricPoint(
                name=name,
                value=value,
                metric_type=MetricType.GAUGE,
                labels=labels,
            ),
        )

    def get_gauge(self, name: str, **labels: str) -> float | None:
        """Get current gauge value, or None if not set."""
        key = self._make_key(name, labels)
        return self._gauges.get(key)

    # ── Histogram ─────────────────────────────────────────────────────

    def observe(
        self, name: str, value: float, **labels: str,
    ) -> None:
        """Record a histogram observation."""
        key = self._make_key(name, labels)
        self._histograms[key].append(value)
        self._points.append(
            MetricPoint(
                name=name,
                value=value,
                metric_type=MetricType.HISTOGRAM,
                labels=labels,
            ),
        )

    def get_histogram_stats(
        self, name: str, **labels: str,
    ) -> dict[str, float]:
        """Get summary stats for a histogram."""
        key = self._make_key(name, labels)
        values: deque[float] | list[float] = self._histograms.get(key, [])
        if not values:
            return {
                "count": 0, "sum": 0, "min": 0, "max": 0, "avg": 0,
            }
        return {
            "count": len(values),
            "sum": sum(values),
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
        }

    # ── Export ─────────────────────────────────────────────────────────

    def export_json(self) -> list[dict[str, Any]]:
        """Export all collected points as JSON-serializable dicts."""
        return [
            {
                "name": p.name,
                "value": p.value,
                "type": p.metric_type.name,
                "labels": p.labels,
                "timestamp": p.timestamp.isoformat(),
            }
            for p in self._points
        ]

    def flush_to_file(self, path: Path) -> int:
        """Write metrics to a JSONL file and clear buffer.

        Returns the number of points written.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        points = self.export_json()
        with path.open("a") as f:
            for point in points:
                f.write(json.dumps(point) + "\n")
        count = len(self._points)
        self._points.clear()
        return count

    def reset(self) -> None:
        """Clear all collected metrics."""
        self._counters.clear()
        self._gauges.clear()
        self._histograms.clear()
        self._points.clear()

    @property
    def uptime_seconds(self) -> float:
        return time.monotonic() - self._start_time

    @property
    def point_count(self) -> int:
        return len(self._points)

    @staticmethod
    def _make_key(name: str, labels: dict[str, str]) -> str:
        if not labels:
            return name
        sorted_labels = sorted(labels.items())
        label_str = ",".join(f"{k}={v}" for k, v in sorted_labels)
        return f"{name}{{{label_str}}}"


# ── Structured Logger ────────────────────────────────────────────────────────


class StructuredLogger:
    """Emits structured JSON log lines for Loki ingestion.

    Each log entry includes standard fields (timestamp, level, module)
    plus arbitrary context fields.
    """

    def __init__(
        self,
        module: str,
        log_dir: Path | None = None,
    ) -> None:
        self.module = module
        self._log_dir = log_dir
        self._entries: list[dict[str, Any]] = []

    def log(
        self,
        level: str,
        message: str,
        **context: Any,
    ) -> dict[str, Any]:
        """Emit a structured log entry."""
        entry: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": level.upper(),
            "module": self.module,
            "message": message,
            **context,
        }
        self._entries.append(entry)

        py_logger = logging.getLogger(f"light.{self.module}")
        py_logger.log(
            getattr(logging, level.upper(), logging.INFO),
            "%s | %s",
            message,
            context,
        )
        return entry

    def info(self, message: str, **context: Any) -> dict[str, Any]:
        return self.log("INFO", message, **context)

    def warning(self, message: str, **context: Any) -> dict[str, Any]:
        return self.log("WARNING", message, **context)

    def error(self, message: str, **context: Any) -> dict[str, Any]:
        return self.log("ERROR", message, **context)

    def critical(
        self, message: str, **context: Any,
    ) -> dict[str, Any]:
        return self.log("CRITICAL", message, **context)

    @property
    def entries(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def flush_to_file(self) -> Path | None:
        """Write entries to daily log file."""
        if not self._log_dir:
            return None
        self._log_dir.mkdir(parents=True, exist_ok=True)
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        path = self._log_dir / f"{self.module}-{today}.jsonl"
        with path.open("a") as f:
            for entry in self._entries:
                f.write(json.dumps(entry) + "\n")
        count = len(self._entries)
        self._entries.clear()
        logger.debug("Flushed %d log entries to %s", count, path)
        return path

    def clear(self) -> None:
        self._entries.clear()


# ── Health Checker ───────────────────────────────────────────────────────────


class HealthChecker:
    """Aggregates component health into a system-wide status.

    Components register their health status; the overall status
    is the worst-case across all components.
    """

    def __init__(self) -> None:
        self._components: dict[str, SystemStatus] = {}

    def register(self, name: str, status: SystemStatus) -> None:
        """Register or update a component's health status."""
        self._components[name] = status

    def unregister(self, name: str) -> None:
        """Remove a component from health tracking."""
        self._components.pop(name, None)

    @property
    def overall_status(self) -> SystemStatus:
        """Worst-case status across all components."""
        if not self._components:
            return SystemStatus.HEALTHY
        statuses = list(self._components.values())
        if SystemStatus.CRITICAL in statuses:
            return SystemStatus.CRITICAL
        if SystemStatus.DEGRADED in statuses:
            return SystemStatus.DEGRADED
        return SystemStatus.HEALTHY

    @property
    def components(self) -> dict[str, SystemStatus]:
        return dict(self._components)

    def is_healthy(self) -> bool:
        return self.overall_status == SystemStatus.HEALTHY

    def summary(self) -> dict[str, str]:
        """Human-readable summary of all component statuses."""
        result: dict[str, str] = {
            "overall": self.overall_status.value,
        }
        for name, status in sorted(self._components.items()):
            result[name] = status.value
        return result
