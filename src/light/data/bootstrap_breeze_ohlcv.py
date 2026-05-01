# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""CLI-friendly bootstrap for historical Breeze equity OHLCV ingestion."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from light.core.errors import ConfigError, DataError
from light.data.breeze_historical import (
    DEFAULT_BREEZE_MASTER_FILE,
    DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS,
    BreezeHistoricalIngester,
    resolve_breeze_symbol_plans,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from light.core.types import QCReport


@dataclass(frozen=True, slots=True)
class BreezeOHLCVBootstrapReport:
    """Summary of a Breeze-backed historical OHLCV bootstrap."""

    data_dir: Path
    start_date: date
    end_date: date
    symbols_processed: int
    successful_symbols: int
    failed_symbols: int
    records_ingested: int
    qc_report: QCReport | None = None
    errors: tuple[str, ...] = ()


def bootstrap_breeze_ohlcv_history(
    start: date,
    end: date,
    *,
    data_dir: Path | str = "data",
    symbols: Sequence[str] | None = None,
    all_symbols: bool = False,
    master_file: Path | str = DEFAULT_BREEZE_MASTER_FILE,
    env_file: Path | str | None = None,
    limit: int | None = None,
    chunk_days: int = 365,
    request_sleep_seconds: float = DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS,
    run_qc: bool = True,
    ingester: BreezeHistoricalIngester | None = None,
) -> BreezeOHLCVBootstrapReport:
    """Bootstrap daily equity OHLCV history from Breeze."""

    if end < start:
        raise ValueError("end date must be on or after start date")
    if chunk_days <= 0:
        raise ValueError("chunk_days must be positive")
    if request_sleep_seconds < 0:
        raise ValueError("request_sleep_seconds must be non-negative")

    symbol_plans = resolve_breeze_symbol_plans(
        start=start,
        end=end,
        symbols=symbols,
        all_symbols=all_symbols,
        master_file=master_file,
        limit=limit,
    )

    active_ingester = ingester or BreezeHistoricalIngester(
        data_dir,
        env_file=env_file,
        request_sleep_seconds=request_sleep_seconds,
    )
    results = [
        active_ingester.ingest_symbol_history(
            plan.symbol,
            plan.start_date,
            plan.end_date,
            chunk_days=chunk_days,
        )
        for plan in symbol_plans
    ]
    successful_symbols = sum(1 for result in results if result.success)
    records_ingested = sum(result.records_ingested for result in results)
    qc_report = active_ingester.run_qc() if run_qc else None
    errors = tuple(
        f"{result.symbol}: {error}"
        for result in results
        for error in result.errors
    )

    return BreezeOHLCVBootstrapReport(
        data_dir=Path(data_dir),
        start_date=start,
        end_date=end,
        symbols_processed=len(symbol_plans),
        successful_symbols=successful_symbols,
        failed_symbols=len(symbol_plans) - successful_symbols,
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
    """CLI entry point for Breeze historical bootstrapping."""

    parser = argparse.ArgumentParser(
        description="Bootstrap Light OHLCV history from ICICI Breeze",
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
    symbol_group = parser.add_mutually_exclusive_group(required=True)
    symbol_group.add_argument(
        "--symbols",
        nargs="+",
        help="One or more cash-equity symbols to ingest from Breeze",
    )
    symbol_group.add_argument(
        "--all-symbols",
        action="store_true",
        help="Ingest all active symbols from the symbol master",
    )
    parser.add_argument(
        "--master-file",
        type=Path,
        default=DEFAULT_BREEZE_MASTER_FILE,
        help="Symbol master JSON used by --all-symbols and optional symbol resolution",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Optional KEY=value file with Breeze credentials",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Root data directory for raw and clean outputs",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional cap on resolved symbols (useful for smoke runs)",
    )
    parser.add_argument(
        "--chunk-days",
        type=int,
        default=365,
        help="Maximum calendar days per Breeze request",
    )
    parser.add_argument(
        "--sleep-seconds",
        type=float,
        default=DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS,
        help=(
            "Pause between symbol requests to reduce API pressure; defaults to "
            "0.75s to stay under ICICI's published 100 calls/minute limit"
        ),
    )
    parser.add_argument(
        "--skip-qc",
        action="store_true",
        help="Skip post-ingestion quality checks",
    )
    args = parser.parse_args(argv)

    try:
        report = bootstrap_breeze_ohlcv_history(
            args.start,
            args.end,
            data_dir=args.data_dir,
            symbols=args.symbols,
            all_symbols=args.all_symbols,
            master_file=args.master_file,
            env_file=args.env_file,
            limit=args.limit,
            chunk_days=args.chunk_days,
            request_sleep_seconds=args.sleep_seconds,
            run_qc=not args.skip_qc,
        )
    except (ConfigError, DataError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1

    print(
        "Bootstrapped "
        f"{report.records_ingested} records across {report.successful_symbols}/"
        f"{report.symbols_processed} symbols into {report.data_dir}."
    )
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

    if report.failed_symbols > 0:
        return 1
    if report.qc_report is not None and not report.qc_report.passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
