# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-25 Observability — metrics, structured logging, health."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from light.observability.metrics import (
    HealthChecker,
    MetricsCollector,
    StructuredLogger,
    SystemStatus,
)

if TYPE_CHECKING:
    from pathlib import Path


# ═══════════════════════════════════════════════════════════════════════════
# Tests: MetricsCollector
# ═══════════════════════════════════════════════════════════════════════════


class TestMetricsCollector:
    def test_increment_counter(self) -> None:
        mc = MetricsCollector()
        mc.increment("orders_total")
        mc.increment("orders_total")
        assert mc.get_counter("orders_total") == 2.0

    def test_counter_with_labels(self) -> None:
        mc = MetricsCollector()
        mc.increment("orders_total", strategy="alpha")
        mc.increment("orders_total", strategy="beta")
        mc.increment("orders_total", strategy="alpha")
        assert mc.get_counter("orders_total", strategy="alpha") == 2.0
        assert mc.get_counter("orders_total", strategy="beta") == 1.0

    def test_counter_default_zero(self) -> None:
        mc = MetricsCollector()
        assert mc.get_counter("nonexistent") == 0.0

    def test_set_gauge(self) -> None:
        mc = MetricsCollector()
        mc.set_gauge("equity", 1_000_000.0)
        assert mc.get_gauge("equity") == 1_000_000.0
        mc.set_gauge("equity", 1_050_000.0)
        assert mc.get_gauge("equity") == 1_050_000.0

    def test_gauge_missing_returns_none(self) -> None:
        mc = MetricsCollector()
        assert mc.get_gauge("nonexistent") is None

    def test_observe_histogram(self) -> None:
        mc = MetricsCollector()
        mc.observe("latency_ms", 12.5)
        mc.observe("latency_ms", 15.0)
        mc.observe("latency_ms", 8.0)
        stats = mc.get_histogram_stats("latency_ms")
        assert stats["count"] == 3
        assert stats["min"] == 8.0
        assert stats["max"] == 15.0
        assert stats["avg"] == pytest.approx(11.833, abs=0.01)

    def test_histogram_empty_returns_zeros(self) -> None:
        mc = MetricsCollector()
        stats = mc.get_histogram_stats("nonexistent")
        assert stats["count"] == 0

    def test_export_json(self) -> None:
        mc = MetricsCollector()
        mc.increment("a")
        mc.set_gauge("b", 42.0)
        exported = mc.export_json()
        assert len(exported) == 2
        assert exported[0]["name"] == "a"
        assert exported[0]["type"] == "COUNTER"
        assert exported[1]["name"] == "b"
        assert exported[1]["type"] == "GAUGE"

    def test_flush_to_file(self, tmp_path: Path) -> None:
        mc = MetricsCollector()
        mc.increment("x")
        mc.set_gauge("y", 1.0)
        path = tmp_path / "metrics.jsonl"
        count = mc.flush_to_file(path)
        assert count == 2
        assert mc.point_count == 0  # buffer cleared
        lines = path.read_text().strip().split("\n")
        assert len(lines) == 2
        parsed = json.loads(lines[0])
        assert parsed["name"] == "x"

    def test_reset_clears_all(self) -> None:
        mc = MetricsCollector()
        mc.increment("a")
        mc.set_gauge("b", 1.0)
        mc.observe("c", 5.0)
        mc.reset()
        assert mc.get_counter("a") == 0.0
        assert mc.get_gauge("b") is None
        assert mc.get_histogram_stats("c")["count"] == 0
        assert mc.point_count == 0

    def test_uptime(self) -> None:
        mc = MetricsCollector()
        assert mc.uptime_seconds >= 0

    def test_point_count(self) -> None:
        mc = MetricsCollector()
        assert mc.point_count == 0
        mc.increment("a")
        mc.increment("a")
        mc.set_gauge("b", 1.0)
        assert mc.point_count == 3


# ═══════════════════════════════════════════════════════════════════════════
# Tests: StructuredLogger
# ═══════════════════════════════════════════════════════════════════════════


class TestStructuredLogger:
    def test_log_info(self) -> None:
        sl = StructuredLogger("test_module")
        entry = sl.info("Order filled", symbol="RELIANCE", qty=100)
        assert entry["level"] == "INFO"
        assert entry["module"] == "test_module"
        assert entry["message"] == "Order filled"
        assert entry["symbol"] == "RELIANCE"

    def test_log_warning(self) -> None:
        sl = StructuredLogger("risk")
        entry = sl.warning("Drawdown high", dd=0.12)
        assert entry["level"] == "WARNING"

    def test_log_error(self) -> None:
        sl = StructuredLogger("broker")
        entry = sl.error("Connection lost")
        assert entry["level"] == "ERROR"

    def test_log_critical(self) -> None:
        sl = StructuredLogger("safety")
        entry = sl.critical("Kill switch activated")
        assert entry["level"] == "CRITICAL"

    def test_entries_returns_copy(self) -> None:
        sl = StructuredLogger("test")
        sl.info("a")
        entries = sl.entries
        entries.clear()
        assert len(sl.entries) == 1

    def test_flush_to_file(self, tmp_path: Path) -> None:
        sl = StructuredLogger("exec", log_dir=tmp_path)
        sl.info("Order placed", symbol="TCS")
        sl.warning("High latency", ms=250)
        path = sl.flush_to_file()
        assert path is not None
        assert path.exists()
        lines = path.read_text().strip().split("\n")
        assert len(lines) == 2
        assert len(sl.entries) == 0  # buffer cleared

    def test_flush_without_dir_returns_none(self) -> None:
        sl = StructuredLogger("test")
        sl.info("msg")
        assert sl.flush_to_file() is None

    def test_clear(self) -> None:
        sl = StructuredLogger("test")
        sl.info("a")
        sl.info("b")
        sl.clear()
        assert len(sl.entries) == 0


# ═══════════════════════════════════════════════════════════════════════════
# Tests: HealthChecker
# ═══════════════════════════════════════════════════════════════════════════


class TestHealthChecker:
    def test_empty_is_healthy(self) -> None:
        hc = HealthChecker()
        assert hc.is_healthy() is True
        assert hc.overall_status == SystemStatus.HEALTHY

    def test_all_healthy(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.HEALTHY)
        hc.register("data", SystemStatus.HEALTHY)
        assert hc.is_healthy() is True

    def test_degraded_wins_over_healthy(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.HEALTHY)
        hc.register("data", SystemStatus.DEGRADED)
        assert hc.overall_status == SystemStatus.DEGRADED
        assert hc.is_healthy() is False

    def test_critical_wins_over_degraded(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.DEGRADED)
        hc.register("data", SystemStatus.CRITICAL)
        assert hc.overall_status == SystemStatus.CRITICAL

    def test_unregister(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.CRITICAL)
        hc.unregister("broker")
        assert hc.is_healthy() is True

    def test_unregister_nonexistent_is_noop(self) -> None:
        hc = HealthChecker()
        hc.unregister("nonexistent")  # should not raise

    def test_components_returns_copy(self) -> None:
        hc = HealthChecker()
        hc.register("a", SystemStatus.HEALTHY)
        comps = hc.components
        comps["b"] = SystemStatus.CRITICAL
        assert "b" not in hc.components

    def test_summary(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.HEALTHY)
        hc.register("data", SystemStatus.DEGRADED)
        s = hc.summary()
        assert s["overall"] == "degraded"
        assert s["broker"] == "healthy"
        assert s["data"] == "degraded"

    def test_update_status(self) -> None:
        hc = HealthChecker()
        hc.register("broker", SystemStatus.HEALTHY)
        assert hc.is_healthy() is True
        hc.register("broker", SystemStatus.CRITICAL)
        assert hc.overall_status == SystemStatus.CRITICAL
