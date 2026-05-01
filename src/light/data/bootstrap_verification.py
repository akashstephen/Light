# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Smoke verification for Breeze-backed bootstrap workflows."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import ConfigError, DataError
from light.data.bootstrap_breeze_ohlcv import bootstrap_breeze_ohlcv_history
from light.data.bootstrap_breeze_options import bootstrap_breeze_options_history
from light.data.options_master import DEFAULT_OPTIONS_MASTER_FILE

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class BootstrapVerificationReport:
    """Normalized summary of a Breeze smoke-verification run."""

    dataset: str
    data_dir: Path
    start_date: date
    end_date: date
    entities_processed: int
    successful_entities: int
    failed_entities: int
    records_ingested: int
    qc_passed: bool | None
    qc_checks_passed: int | None
    qc_checks_failed: int | None
    errors: tuple[str, ...] = ()


def verify_breeze_equity_bootstrap(
    start: date,
    end: date,
    *,
    symbols: Sequence[str],
    data_dir: Path | str = "data",
    env_file: Path | str | None = None,
    run_qc: bool = True,
) -> BootstrapVerificationReport:
    """Run a small Breeze equity bootstrap to verify auth, writes, and QC."""

    report = bootstrap_breeze_ohlcv_history(
        start,
        end,
        data_dir=data_dir,
        symbols=symbols,
        all_symbols=False,
        env_file=env_file,
        run_qc=run_qc,
    )
    successful_entities = report.successful_symbols
    failed_entities = report.failed_symbols
    errors = report.errors
    if report.records_ingested == 0:
        successful_entities = 0
        failed_entities = max(report.symbols_processed, 1)
        errors = (
            *errors,
            "Verification ingested zero equity bars; choose a trading day "
            "with available cash-market data.",
        )
    return BootstrapVerificationReport(
        dataset="equity",
        data_dir=report.data_dir,
        start_date=report.start_date,
        end_date=report.end_date,
        entities_processed=report.symbols_processed,
        successful_entities=successful_entities,
        failed_entities=failed_entities,
        records_ingested=report.records_ingested,
        qc_passed=report.qc_report.passed if report.qc_report is not None else None,
        qc_checks_passed=(
            report.qc_report.checks_passed if report.qc_report is not None else None
        ),
        qc_checks_failed=(
            report.qc_report.checks_failed if report.qc_report is not None else None
        ),
        errors=errors,
    )


def verify_breeze_options_bootstrap(
    start: date,
    end: date,
    *,
    underlying: str,
    data_dir: Path | str = "data",
    env_file: Path | str | None = None,
    master_file: Path | str = DEFAULT_OPTIONS_MASTER_FILE,
    expiry: date | None = None,
    upcoming_expiries: int | None = 1,
    option_type: str | None = None,
    strikes: Sequence[float] | None = None,
    limit: int | None = 1,
    allow_empty_contracts: bool = False,
    run_qc: bool = True,
) -> BootstrapVerificationReport:
    """Run a small Breeze options bootstrap to verify auth, writes, and QC."""

    selected_upcoming_expiries = None if expiry is not None else upcoming_expiries
    selected_expiries = [expiry] if expiry is not None else None
    selected_option_types = [option_type] if option_type is not None else None
    report = bootstrap_breeze_options_history(
        start,
        end,
        data_dir=data_dir,
        underlyings=[underlying],
        master_file=master_file,
        expiries=selected_expiries,
        upcoming_expiries=selected_upcoming_expiries,
        option_types=selected_option_types,
        strikes=strikes,
        env_file=env_file,
        limit=limit,
        empty_result_is_error=not allow_empty_contracts,
        run_qc=run_qc,
    )
    successful_entities = report.successful_contracts
    failed_entities = report.failed_contracts
    errors = report.errors
    if report.records_ingested == 0:
        successful_entities = 0
        failed_entities = max(report.contracts_processed, 1)
        errors = (
            *errors,
            "Verification ingested zero option bars; choose a trading day or "
            "target a liquid contract with "
            "--expiry/--option-type/--strike.",
        )
    return BootstrapVerificationReport(
        dataset="options",
        data_dir=report.data_dir,
        start_date=report.start_date,
        end_date=report.end_date,
        entities_processed=report.contracts_processed,
        successful_entities=successful_entities,
        failed_entities=failed_entities,
        records_ingested=report.records_ingested,
        qc_passed=report.qc_report.passed if report.qc_report is not None else None,
        qc_checks_passed=(
            report.qc_report.checks_passed if report.qc_report is not None else None
        ),
        qc_checks_failed=(
            report.qc_report.checks_failed if report.qc_report is not None else None
        ),
        errors=errors,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for smoke bootstrap verification."""

    parser = argparse.ArgumentParser(
        description="Run a small Breeze bootstrap smoke check",
    )
    subparsers = parser.add_subparsers(dest="dataset", required=True)

    equity = subparsers.add_parser(
        "equity",
        help="Verify Breeze-backed equity OHLCV ingestion",
    )
    _add_shared_args(equity)
    equity.add_argument(
        "--symbol",
        action="append",
        required=True,
        dest="symbols",
        help="Equity symbol to verify (repeatable)",
    )

    options = subparsers.add_parser(
        "options",
        help="Verify Breeze-backed options ingestion",
    )
    _add_shared_args(options)
    options.add_argument(
        "--underlying",
        required=True,
        help="Underlying whose option chain should be smoke-tested",
    )
    options.add_argument(
        "--master-file",
        type=Path,
        default=Path(DEFAULT_OPTIONS_MASTER_FILE),
        help="Options master JSON used to resolve listed contracts",
    )
    expiry_group = options.add_mutually_exclusive_group()
    expiry_group.add_argument(
        "--expiry",
        type=_parse_iso_date,
        help="Specific expiry to verify in YYYY-MM-DD format",
    )
    expiry_group.add_argument(
        "--upcoming-expiries",
        type=int,
        default=1,
        help="Smoke-test the nearest N expiries on or after --end (default: 1)",
    )
    options.add_argument(
        "--option-type",
        choices=["CE", "PE"],
        help="Optional option type filter",
    )
    options.add_argument(
        "--strike",
        action="append",
        dest="strikes",
        type=float,
        help="Optional strike filter (repeatable)",
    )
    options.add_argument(
        "--limit",
        type=int,
        default=1,
        help="Maximum contracts to verify (default: 1)",
    )
    options.add_argument(
        "--allow-empty-contracts",
        action="store_true",
        help="Treat empty option histories as skips instead of hard failures",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Breeze bootstrap verification."""

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.dataset == "equity":
            report = verify_breeze_equity_bootstrap(
                args.start,
                args.end,
                symbols=args.symbols,
                data_dir=args.data_dir,
                env_file=args.env_file,
                run_qc=not args.skip_qc,
            )
        else:
            report = verify_breeze_options_bootstrap(
                args.start,
                args.end,
                underlying=args.underlying,
                data_dir=args.data_dir,
                env_file=args.env_file,
                master_file=args.master_file,
                expiry=args.expiry,
                upcoming_expiries=args.upcoming_expiries,
                option_type=args.option_type,
                strikes=args.strikes,
                limit=args.limit,
                allow_empty_contracts=args.allow_empty_contracts,
                run_qc=not args.skip_qc,
            )
    except (ConfigError, DataError, ValueError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Error: {exc}")
        return 1

    if args.as_json:
        print(json.dumps(_json_safe_report(report)))
    else:
        _print_report(report)

    if not _verification_ok(report):
        return 1
    return 0


def _add_shared_args(parser: argparse.ArgumentParser) -> None:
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
        "--skip-qc",
        action="store_true",
        help="Skip post-ingestion quality checks",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable output",
    )


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Expected ISO date YYYY-MM-DD, got {value!r}"
        ) from exc


def _print_report(report: BootstrapVerificationReport) -> None:
    entity_label = "symbols" if report.dataset == "equity" else "option contracts"
    print(
        "Verified Breeze "
        f"{report.dataset} bootstrap: {report.records_ingested} records across "
        f"{report.successful_entities}/{report.entities_processed} {entity_label} "
        f"into {report.data_dir}."
    )
    if report.qc_passed is not None:
        print(
            "QC "
            f"{'passed' if report.qc_passed else 'failed'}: "
            f"{report.qc_checks_passed} checks passed, "
            f"{report.qc_checks_failed} failed."
        )
    for error in report.errors:
        print(f"Verification error: {error}")


def _json_safe_report(report: BootstrapVerificationReport) -> dict[str, Any]:
    payload = asdict(report)
    payload["ok"] = _verification_ok(report)
    payload["data_dir"] = str(report.data_dir)
    payload["start_date"] = report.start_date.isoformat()
    payload["end_date"] = report.end_date.isoformat()
    return payload


def _verification_ok(report: BootstrapVerificationReport) -> bool:
    if report.failed_entities > 0:
        return False
    if report.qc_passed is False:
        return False
    return report.records_ingested > 0


if __name__ == "__main__":
    raise SystemExit(main())
