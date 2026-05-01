# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""CLI-friendly bootstrap for historical Breeze options ingestion."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from light.core.errors import ConfigError, DataError
from light.data.breeze_historical import DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS
from light.data.breeze_options_historical import (
    BreezeOptionPlan,
    BreezeOptionsHistoricalIngester,
    resolve_breeze_option_plans,
)
from light.data.options_master import DEFAULT_OPTIONS_MASTER_FILE

if TYPE_CHECKING:
    from collections.abc import Sequence

    from light.core.types import QCReport


@dataclass(frozen=True, slots=True)
class BreezeOptionsBootstrapReport:
    """Summary of a Breeze-backed historical options bootstrap."""

    data_dir: Path
    start_date: date
    end_date: date
    contracts_processed: int
    successful_contracts: int
    failed_contracts: int
    records_ingested: int
    qc_report: QCReport | None = None
    errors: tuple[str, ...] = ()


def bootstrap_breeze_options_history(
    start: date,
    end: date,
    *,
    data_dir: Path | str = "data",
    underlyings: Sequence[str],
    master_file: Path | str = DEFAULT_OPTIONS_MASTER_FILE,
    expiry_on_or_after: date | None = None,
    expiries: Sequence[date] | None = None,
    upcoming_expiries: int | None = None,
    option_types: Sequence[str] | None = None,
    strikes: Sequence[float] | None = None,
    env_file: Path | str | None = None,
    limit: int | None = None,
    chunk_days: int = 365,
    request_sleep_seconds: float = DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS,
    resume_existing: bool = False,
    resume_overlap_days: int = 0,
    empty_result_is_error: bool = True,
    run_qc: bool = True,
    ingester: BreezeOptionsHistoricalIngester | None = None,
) -> BreezeOptionsBootstrapReport:
    """Bootstrap daily options history from Breeze."""
    if end < start:
        raise ValueError("end date must be on or after start date")
    if chunk_days <= 0:
        raise ValueError("chunk_days must be positive")
    if request_sleep_seconds < 0:
        raise ValueError("request_sleep_seconds must be non-negative")

    option_plans: list[BreezeOptionPlan] = resolve_breeze_option_plans(
        start=start,
        end=end,
        underlyings=underlyings,
        master_file=master_file,
        expiry_on_or_after=expiry_on_or_after,
        expiries=expiries,
        upcoming_expiries=upcoming_expiries,
        option_types=option_types,
        strikes=strikes,
        limit=limit,
        data_dir=data_dir,
        resume_existing=resume_existing,
        resume_overlap_days=resume_overlap_days,
    )

    active_ingester = ingester or BreezeOptionsHistoricalIngester(
        data_dir,
        env_file=env_file,
        request_sleep_seconds=request_sleep_seconds,
    )
    results = [
        active_ingester.ingest_contract_history(
            plan.contract,
            plan.start_date,
            plan.end_date,
            chunk_days=chunk_days,
            empty_result_is_error=empty_result_is_error,
        )
        for plan in option_plans
    ]
    successful_contracts = sum(1 for result in results if result.success)
    records_ingested = sum(result.records_ingested for result in results)
    qc_report = active_ingester.run_qc() if run_qc else None
    errors = tuple(
        f"{result.contract.contract_key}: {error}" for result in results for error in result.errors
    )

    return BreezeOptionsBootstrapReport(
        data_dir=Path(data_dir),
        start_date=start,
        end_date=end,
        contracts_processed=len(option_plans),
        successful_contracts=successful_contracts,
        failed_contracts=len(option_plans) - successful_contracts,
        records_ingested=records_ingested,
        qc_report=qc_report,
        errors=errors,
    )


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected ISO date YYYY-MM-DD, got {value!r}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Breeze options bootstrapping."""
    parser = argparse.ArgumentParser(
        description="Bootstrap Light options history from ICICI Breeze",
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
        "--underlying",
        action="append",
        required=True,
        dest="underlyings",
        help="Underlying to ingest from the options master (repeatable)",
    )
    expiry_group = parser.add_mutually_exclusive_group()
    expiry_group.add_argument(
        "--expiry-on-or-after",
        type=_parse_iso_date,
        help=(
            "Only plan contracts whose expiry is on or after this date; useful "
            "for rolling archive maintenance runs"
        ),
    )
    expiry_group.add_argument(
        "--expiry",
        action="append",
        dest="expiries",
        type=_parse_iso_date,
        help="Optional expiry filter in YYYY-MM-DD format (repeatable)",
    )
    expiry_group.add_argument(
        "--upcoming-expiries",
        type=int,
        help="Optionally limit collection to the nearest N expiries on or after --end",
    )
    parser.add_argument(
        "--option-type",
        action="append",
        dest="option_types",
        choices=["CE", "PE"],
        help="Optional option type filter (repeatable)",
    )
    parser.add_argument(
        "--strike",
        action="append",
        dest="strikes",
        type=float,
        help="Optional strike filter (repeatable)",
    )
    parser.add_argument(
        "--master-file",
        type=Path,
        default=Path(DEFAULT_OPTIONS_MASTER_FILE),
        help="Options master JSON used to resolve listed contracts",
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
        help="Optional cap on resolved contracts (useful for smoke runs)",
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
            "Pause between contract requests to reduce API pressure; defaults to "
            "0.75s to stay under ICICI's published 100 calls/minute limit"
        ),
    )
    parser.add_argument(
        "--resume-existing",
        action="store_true",
        help=(
            "Skip fully-covered contracts and resume partially collected ones "
            "from existing Parquet data"
        ),
    )
    parser.add_argument(
        "--resume-overlap-days",
        type=int,
        default=0,
        help=(
            "When resuming existing chains, re-pull this many trailing days to "
            "refresh recent data"
        ),
    )
    parser.add_argument(
        "--allow-empty-contracts",
        action="store_true",
        help="Treat contracts with no returned bars as skips instead of hard failures",
    )
    parser.add_argument(
        "--skip-qc",
        action="store_true",
        help="Skip post-ingestion quality checks",
    )
    args = parser.parse_args(argv)

    try:
        report = bootstrap_breeze_options_history(
            args.start,
            args.end,
            data_dir=args.data_dir,
            underlyings=args.underlyings,
            master_file=args.master_file,
            expiry_on_or_after=args.expiry_on_or_after,
            expiries=args.expiries,
            upcoming_expiries=args.upcoming_expiries,
            option_types=args.option_types,
            strikes=args.strikes,
            env_file=args.env_file,
            limit=args.limit,
            chunk_days=args.chunk_days,
            request_sleep_seconds=args.sleep_seconds,
            resume_existing=args.resume_existing,
            resume_overlap_days=args.resume_overlap_days,
            empty_result_is_error=not args.allow_empty_contracts,
            run_qc=not args.skip_qc,
        )
    except (ConfigError, DataError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1

    print(
        "Bootstrapped "
        f"{report.records_ingested} records across {report.successful_contracts}/"
        f"{report.contracts_processed} option contracts into {report.data_dir}."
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

    if report.failed_contracts > 0:
        return 1
    if report.qc_report is not None and not report.qc_report.passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
