# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the ExposureMonitor module."""

from __future__ import annotations

from light.core.types import Position
from light.portfolio.exposure_monitor import (
    ExposureBreach,
    ExposureMonitor,
    ExposureReport,
)


def _pos(symbol: str, qty: int, price: float, *, strategy: str = "s1") -> Position:
    return Position(
        symbol=symbol, quantity=qty, avg_price=price,
        current_price=price, strategy_id=strategy,
    )


# ── ExposureReport dataclass ─────────────────────────────────────────────────


class TestExposureReport:
    def test_report_is_frozen(self) -> None:
        report = ExposureReport(
            gross_exposure=100.0,
            net_exposure=50.0,
            gross_pct=0.1,
            net_pct=0.05,
            sector_exposures={},
            breaches=(),
        )
        try:
            report.gross_exposure = 999.0  # type: ignore[misc]
            raise AssertionError("Expected FrozenInstanceError")  # pragma: no cover
        except AttributeError:
            pass


# ── Gross and net exposure ───────────────────────────────────────────────────


class TestGrossNetExposure:
    def test_empty_positions(self) -> None:
        monitor = ExposureMonitor()
        report = monitor.check_exposure([], 1_000_000.0)
        assert report.gross_exposure == 0.0
        assert report.net_exposure == 0.0
        assert report.gross_pct == 0.0
        assert report.net_pct == 0.0
        assert report.breaches == ()

    def test_long_only_gross_equals_net(self) -> None:
        positions = [_pos("RELIANCE", 100, 2500.0)]
        monitor = ExposureMonitor()
        report = monitor.check_exposure(positions, 1_000_000.0)
        assert report.gross_exposure == 250_000.0
        assert report.net_exposure == 250_000.0
        assert report.gross_pct == 0.25
        assert report.net_pct == 0.25

    def test_long_short_gross_and_net(self) -> None:
        positions = [
            _pos("RELIANCE", 100, 2000.0),   # +200k
            _pos("INFY", -50, 1600.0),        # -80k
        ]
        monitor = ExposureMonitor()
        report = monitor.check_exposure(positions, 1_000_000.0)
        assert report.gross_exposure == 280_000.0
        assert report.net_exposure == 120_000.0
        assert report.gross_pct == 0.28
        assert report.net_pct == 0.12

    def test_zero_equity_returns_zero_pct(self) -> None:
        positions = [_pos("TCS", 10, 100.0)]
        monitor = ExposureMonitor()
        report = monitor.check_exposure(positions, 0.0)
        assert report.gross_pct == 0.0
        assert report.net_pct == 0.0


# ── Concentration (single stock) ────────────────────────────────────────────


class TestConcentration:
    def test_no_breach_under_limit(self) -> None:
        positions = [_pos("RELIANCE", 10, 100.0)]
        monitor = ExposureMonitor(max_single_stock_pct=0.10)
        report = monitor.check_exposure(positions, 100_000.0)
        assert not any(b.breach_type == "single_stock" for b in report.breaches)

    def test_breach_over_limit(self) -> None:
        positions = [_pos("RELIANCE", 100, 1500.0)]  # 150k = 15% of 1M
        monitor = ExposureMonitor(max_single_stock_pct=0.10)
        report = monitor.check_exposure(positions, 1_000_000.0)
        stock_breaches = [b for b in report.breaches if b.breach_type == "single_stock"]
        assert len(stock_breaches) == 1
        assert stock_breaches[0].actual == 0.15
        assert stock_breaches[0].limit == 0.10
        assert "RELIANCE" in stock_breaches[0].details

    def test_multiple_stocks_breach(self) -> None:
        positions = [
            _pos("A", 200, 1000.0),  # 200k = 20%
            _pos("B", 150, 1000.0),  # 150k = 15%
            _pos("C", 50, 1000.0),   # 50k = 5% — OK
        ]
        monitor = ExposureMonitor(max_single_stock_pct=0.10)
        report = monitor.check_exposure(positions, 1_000_000.0)
        stock_breaches = [b for b in report.breaches if b.breach_type == "single_stock"]
        assert len(stock_breaches) == 2


# ── Sector exposure ─────────────────────────────────────────────────────────


class TestSectorExposure:
    def test_sector_exposure_calculation(self) -> None:
        positions = [
            _pos("RELIANCE", 100, 1000.0),
            _pos("ONGC", 50, 1000.0),
            _pos("TCS", 200, 1000.0),
        ]
        monitor = ExposureMonitor()
        monitor.set_sector_map({"RELIANCE": "Energy", "ONGC": "Energy", "TCS": "IT"})
        sectors = monitor.get_sector_exposure(positions, 1_000_000.0)
        assert sectors["Energy"] == 0.15  # 150k / 1M
        assert sectors["IT"] == 0.20       # 200k / 1M

    def test_unknown_sector_default(self) -> None:
        positions = [_pos("XYZ", 10, 100.0)]
        monitor = ExposureMonitor()
        sectors = monitor.get_sector_exposure(positions, 10_000.0)
        assert "Unknown" in sectors
        assert sectors["Unknown"] == 0.10

    def test_sector_exposure_with_shorts(self) -> None:
        positions = [
            _pos("RELIANCE", 100, 1000.0),   # +100k
            _pos("ONGC", -50, 1000.0),        # -50k → abs = 50k
        ]
        monitor = ExposureMonitor()
        monitor.set_sector_map({"RELIANCE": "Energy", "ONGC": "Energy"})
        sectors = monitor.get_sector_exposure(positions, 1_000_000.0)
        assert sectors["Energy"] == 0.15  # (100k + 50k) / 1M

    def test_sector_breach(self) -> None:
        positions = [
            _pos("RELIANCE", 300, 1000.0),  # 300k
            _pos("ONGC", 200, 1000.0),       # 200k
        ]
        monitor = ExposureMonitor(max_sector_pct=0.40)
        monitor.set_sector_map({"RELIANCE": "Energy", "ONGC": "Energy"})
        report = monitor.check_exposure(positions, 1_000_000.0)
        sector_breaches = [b for b in report.breaches if b.breach_type == "sector_exposure"]
        assert len(sector_breaches) == 1
        assert sector_breaches[0].actual == 0.50
        assert "Energy" in sector_breaches[0].details

    def test_zero_equity_sector_exposure(self) -> None:
        positions = [_pos("A", 10, 100.0)]
        monitor = ExposureMonitor()
        sectors = monitor.get_sector_exposure(positions, 0.0)
        assert sectors["Unknown"] == 0.0


# ── Gross / net breach detection ─────────────────────────────────────────────


class TestBreachDetection:
    def test_gross_breach(self) -> None:
        positions = [_pos("A", 1600, 1000.0)]  # 1.6M = 160%
        monitor = ExposureMonitor(max_gross_pct=1.5)
        report = monitor.check_exposure(positions, 1_000_000.0)
        gross_breaches = [b for b in report.breaches if b.breach_type == "gross_exposure"]
        assert len(gross_breaches) == 1
        assert gross_breaches[0].actual == 1.6
        assert gross_breaches[0].limit == 1.5

    def test_net_breach_positive(self) -> None:
        positions = [_pos("A", 600, 1000.0)]  # 600k = 60%
        monitor = ExposureMonitor(max_net_pct=0.5)
        report = monitor.check_exposure(positions, 1_000_000.0)
        net_breaches = [b for b in report.breaches if b.breach_type == "net_exposure"]
        assert len(net_breaches) == 1

    def test_net_breach_negative(self) -> None:
        positions = [_pos("A", -600, 1000.0)]  # -600k = -60%
        monitor = ExposureMonitor(max_net_pct=0.5)
        report = monitor.check_exposure(positions, 1_000_000.0)
        net_breaches = [b for b in report.breaches if b.breach_type == "net_exposure"]
        assert len(net_breaches) == 1

    def test_no_breaches_when_within_limits(self) -> None:
        positions = [_pos("A", 10, 100.0)]  # 1k = 0.1%
        monitor = ExposureMonitor()
        report = monitor.check_exposure(positions, 1_000_000.0)
        assert report.breaches == ()


# ── ExposureBreach dataclass ─────────────────────────────────────────────────


class TestExposureBreach:
    def test_breach_is_frozen(self) -> None:
        breach = ExposureBreach(
            breach_type="gross_exposure", limit=1.5, actual=1.6, details="test"
        )
        try:
            breach.limit = 2.0  # type: ignore[misc]
            raise AssertionError("Expected FrozenInstanceError")  # pragma: no cover
        except AttributeError:
            pass

    def test_breach_fields(self) -> None:
        breach = ExposureBreach(
            breach_type="single_stock", limit=0.10, actual=0.15, details="X at 15%"
        )
        assert breach.breach_type == "single_stock"
        assert breach.limit == 0.10
        assert breach.actual == 0.15
        assert breach.details == "X at 15%"
