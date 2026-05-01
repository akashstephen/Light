# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""CLI-friendly bootstrap for historical NSE bhavcopy ingestion."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from light.data.ingester import BhavcopyDownloader, DataIngester

if TYPE_CHECKING:
    from collections.abc import Sequence

    from light.core.types import QCReport


@dataclass(frozen=True, slots=True)
class OHLCVBootstrapReport:
    """Summary of a historical OHLCV bootstrap run."""

    data_dir: Path
    start_date: date
    end_date: date
    trading_days_processed: int
    successful_days: int
    failed_days: int
    records_ingested: int
    skipped_days: int = 0
    qc_report: QCReport | None = None
    errors: tuple[str, ...] = ()


def bootstrap_ohlcv_history(
    start: date,
    end: date,
    *,
    data_dir: Path | str = "data",
    run_qc: bool = True,
    downloader: BhavcopyDownloader | None = None,
) -> OHLCVBootstrapReport:
    """Ingest bhavcopies over a historical range and optionally run QC."""
    if end < start:
        raise ValueError("end date must be on or after start date")

    ingester = DataIngester(data_dir, downloader=downloader)
    results = ingester.ingest_date_range(start, end)
    skipped_days = sum(
        1 for result in results if result.errors == ("Not a trading day",)
    )
    successful_days = sum(1 for result in results if result.success)
    failed_days = sum(
        1
        for result in results
        if not result.success and result.errors != ("Not a trading day",)
    )
    records_ingested = sum(result.records_ingested for result in results)
    qc_report = ingester.run_qc() if run_qc else None
    errors = tuple(
        f"{result.date.isoformat()}: {error}"
        for result in results
        if result.errors != ("Not a trading day",)
        for error in result.errors
    )

    return OHLCVBootstrapReport(
        data_dir=Path(data_dir),
        start_date=start,
        end_date=end,
        trading_days_processed=successful_days + failed_days,
        successful_days=successful_days,
        failed_days=failed_days,
        skipped_days=skipped_days,
        records_ingested=records_ingested,
        qc_report=qc_report,
        errors=errors,
    )


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Expected ISO date YYYY-MM-DD, got {value!r}"
        ) from exc


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for historical bhavcopy bootstrapping."""
    parser = argparse.ArgumentParser(
        description="Bootstrap Light OHLCV history from NSE bhavcopies",
    )
    parser.add_argument(
        "--start",
        type=_parse_iso_date,
        required=True,
        help="Inclusive start date in YYYY-MM-DD format",
    )
    parser.add_argument(
        "--end",
        type=_parse_iso_date,
        required=True,
        help="Inclusive end date in YYYY-MM-DD format",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Root data directory for raw and clean outputs",
    )
    parser.add_argument(
        "--skip-qc",
        action="store_true",
        help="Skip post-ingestion quality checks",
    )
    args = parser.parse_args(argv)

    report = bootstrap_ohlcv_history(
        args.start,
        args.end,
        data_dir=args.data_dir,
        run_qc=not args.skip_qc,
    )

    print(
        "Bootstrapped "
        f"{report.records_ingested} records across {report.successful_days}/"
        f"{report.trading_days_processed} trading days into {report.data_dir}."
    )
    if report.skipped_days > 0:
        print(f"Skipped {report.skipped_days} non-trading calendar days.")
    if report.qc_report is not None:
        print(
            "QC "
            f"{'passed' if report.qc_report.passed else 'failed'}: "
            f"{report.qc_report.checks_passed} checks passed, "
            f"{report.qc_report.checks_failed} failed."
        )
        for error in report.qc_report.errors:
            print(f"QC error: {error}")

    for error in report.errors:
        print(f"Ingestion error: {error}")

    if report.failed_days > 0:
        return 1
    if report.qc_report is not None and not report.qc_report.passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
