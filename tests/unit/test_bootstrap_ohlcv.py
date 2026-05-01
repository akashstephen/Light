# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for OHLCV bootstrap orchestration."""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import TYPE_CHECKING

import pytest

import light.data.bootstrap_ohlcv as bootstrap_ohlcv
from light.core.types import QCReport
from light.data.bootstrap_ohlcv import (
    OHLCVBootstrapReport,
    bootstrap_ohlcv_history,
)
from light.data.ingester import BhavcopyDownloader

if TYPE_CHECKING:
    from pathlib import Path


class FakeDownloader(BhavcopyDownloader):
    """Test double returning prebuilt bhavcopy CSV strings by date."""

    def __init__(self, csv_data: dict[date, str]) -> None:
        self.csv_data = csv_data

    def download(self, target_date: date) -> str:
        return self.csv_data[target_date]


def _make_bhavcopy_csv(records: list[dict[str, str]]) -> str:
    output = io.StringIO()
    fields = [
        "SYMBOL",
        "SERIES",
        "OPEN",
        "HIGH",
        "LOW",
        "CLOSE",
        "LAST",
        "PREVCLOSE",
        "TOTTRDQTY",
        "TOTTRDVAL",
        "TIMESTAMP",
        "TOTALTRADES",
        "ISIN",
    ]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(records)
    return output.getvalue()


class TestBootstrapOHLCVHistory:
    def test_ingests_range_and_runs_qc(self, tmp_path: Path) -> None:
        csv_data = {
            date(2025, 3, 3): _make_bhavcopy_csv(
                [
                    {
                        "SYMBOL": "RELIANCE",
                        "SERIES": "EQ",
                        "OPEN": "2500",
                        "HIGH": "2520",
                        "LOW": "2490",
                        "CLOSE": "2510",
                        "LAST": "2508",
                        "PREVCLOSE": "2495",
                        "TOTTRDQTY": "5000000",
                        "TOTTRDVAL": "12500000000",
                        "TIMESTAMP": "03-Mar-2025",
                        "TOTALTRADES": "100000",
                        "ISIN": "INE002A01018",
                    }
                ]
            ),
            date(2025, 3, 4): _make_bhavcopy_csv(
                [
                    {
                        "SYMBOL": "INFY",
                        "SERIES": "EQ",
                        "OPEN": "1500",
                        "HIGH": "1520",
                        "LOW": "1490",
                        "CLOSE": "1510",
                        "LAST": "1508",
                        "PREVCLOSE": "1495",
                        "TOTTRDQTY": "3000000",
                        "TOTTRDVAL": "4500000000",
                        "TIMESTAMP": "04-Mar-2025",
                        "TOTALTRADES": "80000",
                        "ISIN": "INE009A01021",
                    }
                ]
            ),
        }

        report = bootstrap_ohlcv_history(
            date(2025, 3, 3),
            date(2025, 3, 4),
            data_dir=tmp_path,
            downloader=FakeDownloader(csv_data),
        )

        assert report.trading_days_processed == 2
        assert report.successful_days == 2
        assert report.failed_days == 0
        assert report.records_ingested == 2
        assert report.qc_report is not None
        assert report.qc_report.passed
        assert report.errors == ()
        assert (tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet").exists()

    def test_rejects_reversed_date_range(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="end date must be on or after start date"):
            bootstrap_ohlcv_history(
                date(2025, 3, 5),
                date(2025, 3, 4),
                data_dir=tmp_path,
            )

    def test_collects_ingestion_errors_in_report(self, tmp_path: Path) -> None:
        csv_data = {
            date(2025, 3, 3): _make_bhavcopy_csv(
                [
                    {
                        "SYMBOL": "RELIANCE",
                        "SERIES": "EQ",
                        "OPEN": "2500",
                        "HIGH": "2520",
                        "LOW": "2490",
                        "CLOSE": "2510",
                        "LAST": "2508",
                        "PREVCLOSE": "2495",
                        "TOTTRDQTY": "5000000",
                        "TOTTRDVAL": "12500000000",
                        "TIMESTAMP": "03-Mar-2025",
                        "TOTALTRADES": "100000",
                        "ISIN": "INE002A01018",
                    }
                ]
            ),
        }

        report = bootstrap_ohlcv_history(
            date(2025, 3, 3),
            date(2025, 3, 4),
            data_dir=tmp_path,
            downloader=FakeDownloader(csv_data),
        )

        assert report.trading_days_processed == 2
        assert report.successful_days == 1
        assert report.failed_days == 1
        assert report.records_ingested == 1
        assert report.errors == (
            "2025-03-04: Download failed: datetime.date(2025, 3, 4)",
        )

    def test_skips_non_trading_days_without_marking_failure(self, tmp_path: Path) -> None:
        csv_data = {
            date(2025, 3, 3): _make_bhavcopy_csv(
                [
                    {
                        "SYMBOL": "RELIANCE",
                        "SERIES": "EQ",
                        "OPEN": "2500",
                        "HIGH": "2520",
                        "LOW": "2490",
                        "CLOSE": "2510",
                        "LAST": "2508",
                        "PREVCLOSE": "2495",
                        "TOTTRDQTY": "5000000",
                        "TOTTRDVAL": "12500000000",
                        "TIMESTAMP": "03-Mar-2025",
                        "TOTALTRADES": "100000",
                        "ISIN": "INE002A01018",
                    }
                ]
            ),
        }

        report = bootstrap_ohlcv_history(
            date(2025, 3, 1),
            date(2025, 3, 3),
            data_dir=tmp_path,
            downloader=FakeDownloader(csv_data),
        )

        assert report.trading_days_processed == 1
        assert report.successful_days == 1
        assert report.failed_days == 0
        assert report.skipped_days == 2
        assert report.records_ingested == 1
        assert report.errors == ()


class TestBootstrapOHLCVMain:
    def test_returns_zero_when_ingestion_and_qc_pass(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        report = OHLCVBootstrapReport(
            data_dir=tmp_path,
            start_date=date(2025, 3, 3),
            end_date=date(2025, 3, 3),
            trading_days_processed=1,
            successful_days=1,
            failed_days=0,
            records_ingested=1,
            qc_report=QCReport(
                dataset="ohlcv_equity",
                checks_passed=9,
                checks_failed=0,
                warnings=(),
                errors=(),
            ),
        )
        monkeypatch.setattr(
            bootstrap_ohlcv,
            "bootstrap_ohlcv_history",
            lambda start, end, *, data_dir, run_qc: report,
        )

        exit_code = bootstrap_ohlcv.main(
            [
                "--start",
                "2025-03-03",
                "--end",
                "2025-03-03",
                "--data-dir",
                str(tmp_path),
            ]
        )

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Bootstrapped 1 records across 1/1 trading days" in captured.out
        assert "QC passed: 9 checks passed, 0 failed." in captured.out

    def test_returns_one_when_qc_or_ingestion_fails(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        report = OHLCVBootstrapReport(
            data_dir=tmp_path,
            start_date=date(2025, 3, 3),
            end_date=date(2025, 3, 3),
            trading_days_processed=1,
            successful_days=1,
            failed_days=0,
            records_ingested=1,
            qc_report=QCReport(
                dataset="ohlcv_equity",
                checks_passed=8,
                checks_failed=1,
                warnings=(),
                errors=("No parquet files found",),
            ),
            errors=("2025-03-03: Download failed: boom",),
        )
        monkeypatch.setattr(
            bootstrap_ohlcv,
            "bootstrap_ohlcv_history",
            lambda start, end, *, data_dir, run_qc: report,
        )

        exit_code = bootstrap_ohlcv.main(
            [
                "--start",
                "2025-03-03",
                "--end",
                "2025-03-03",
                "--data-dir",
                str(tmp_path),
            ]
        )

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "QC failed: 8 checks passed, 1 failed." in captured.out
        assert "QC error: No parquet files found" in captured.out
        assert "Ingestion error: 2025-03-03: Download failed: boom" in captured.out
