# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Breeze bootstrap smoke verification."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING

import light.data.bootstrap_verification as bootstrap_verification
from light.core.errors import ConfigError
from light.core.types import QCReport
from light.data.bootstrap_verification import BootstrapVerificationReport

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class TestVerifyBreezeEquityBootstrap:
    def test_wraps_equity_bootstrap_report(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            bootstrap_verification,
            "bootstrap_breeze_ohlcv_history",
            lambda start, end, **kwargs: type(
                "Report",
                (),
                {
                    "data_dir": tmp_path,
                    "start_date": start,
                    "end_date": end,
                    "symbols_processed": 1,
                    "successful_symbols": 1,
                    "failed_symbols": 0,
                    "records_ingested": 42,
                    "qc_report": QCReport(
                        dataset="ohlcv_equity",
                        checks_passed=5,
                        checks_failed=0,
                        warnings=(),
                        errors=(),
                    ),
                    "errors": (),
                },
            )(),
        )

        report = bootstrap_verification.verify_breeze_equity_bootstrap(
            date(2025, 3, 3),
            date(2025, 3, 3),
            symbols=["RELIANCE"],
            data_dir=tmp_path,
        )

        assert report == BootstrapVerificationReport(
            dataset="equity",
            data_dir=tmp_path,
            start_date=date(2025, 3, 3),
            end_date=date(2025, 3, 3),
            entities_processed=1,
            successful_entities=1,
            failed_entities=0,
            records_ingested=42,
            qc_passed=True,
            qc_checks_passed=5,
            qc_checks_failed=0,
            errors=(),
        )


class TestVerifyBreezeOptionsBootstrap:
    def test_wraps_options_bootstrap_report(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            bootstrap_verification,
            "bootstrap_breeze_options_history",
            lambda start, end, **kwargs: type(
                "Report",
                (),
                {
                    "data_dir": tmp_path,
                    "start_date": start,
                    "end_date": end,
                    "contracts_processed": 1,
                    "successful_contracts": 1,
                    "failed_contracts": 0,
                    "records_ingested": 7,
                    "qc_report": QCReport(
                        dataset="options_chain",
                        checks_passed=4,
                        checks_failed=0,
                        warnings=(),
                        errors=(),
                    ),
                    "errors": (),
                },
            )(),
        )

        report = bootstrap_verification.verify_breeze_options_bootstrap(
            date(2025, 4, 1),
            date(2025, 4, 2),
            underlying="NIFTY",
            data_dir=tmp_path,
        )

        assert report == BootstrapVerificationReport(
            dataset="options",
            data_dir=tmp_path,
            start_date=date(2025, 4, 1),
            end_date=date(2025, 4, 2),
            entities_processed=1,
            successful_entities=1,
            failed_entities=0,
            records_ingested=7,
            qc_passed=True,
            qc_checks_passed=4,
            qc_checks_failed=0,
            errors=(),
        )

    def test_forwards_strike_filters_and_flags_zero_record_verification(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        captured: dict[str, object] = {}

        def _fake_bootstrap(start: date, end: date, **kwargs: object) -> object:
            del start, end
            captured.update(kwargs)
            return type(
                "Report",
                (),
                {
                    "data_dir": tmp_path,
                    "start_date": date(2025, 4, 2),
                    "end_date": date(2025, 4, 2),
                    "contracts_processed": 1,
                    "successful_contracts": 1,
                    "failed_contracts": 0,
                    "records_ingested": 0,
                    "qc_report": QCReport(
                        dataset="options_chain",
                        checks_passed=4,
                        checks_failed=0,
                        warnings=(),
                        errors=(),
                    ),
                    "errors": (),
                },
            )()

        monkeypatch.setattr(
            bootstrap_verification,
            "bootstrap_breeze_options_history",
            _fake_bootstrap,
        )

        report = bootstrap_verification.verify_breeze_options_bootstrap(
            date(2025, 4, 2),
            date(2025, 4, 2),
            underlying="NIFTY",
            data_dir=tmp_path,
            expiry=date(2025, 4, 3),
            option_type="CE",
            strikes=[23000.0],
            allow_empty_contracts=True,
        )

        assert captured["strikes"] == [23000.0]
        assert report.successful_entities == 0
        assert report.failed_entities == 1
        assert report.records_ingested == 0
        assert report.errors == (
            "Verification ingested zero option bars; choose a trading day or "
            "target a liquid contract with --expiry/--option-type/--strike.",
        )


class TestBootstrapVerificationMain:
    def test_equity_main_returns_zero_and_prints_json(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            bootstrap_verification,
            "verify_breeze_equity_bootstrap",
            lambda *args, **kwargs: BootstrapVerificationReport(
                dataset="equity",
                data_dir=tmp_path,
                start_date=date(2025, 3, 3),
                end_date=date(2025, 3, 3),
                entities_processed=1,
                successful_entities=1,
                failed_entities=0,
                records_ingested=12,
                qc_passed=True,
                qc_checks_passed=3,
                qc_checks_failed=0,
                errors=(),
            ),
        )

        exit_code = bootstrap_verification.main(
            [
                "equity",
                "--start",
                "2025-03-03",
                "--end",
                "2025-03-03",
                "--symbol",
                "RELIANCE",
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 0
        assert payload["ok"] is True
        assert payload["dataset"] == "equity"
        assert payload["records_ingested"] == 12

    def test_options_main_returns_one_when_verification_fails(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def _raise_failure(*args: object, **kwargs: object) -> BootstrapVerificationReport:
            raise ConfigError("Missing Breeze credentials")

        monkeypatch.setattr(
            bootstrap_verification,
            "verify_breeze_options_bootstrap",
            _raise_failure,
        )

        exit_code = bootstrap_verification.main(
            [
                "options",
                "--start",
                "2025-04-01",
                "--end",
                "2025-04-02",
                "--underlying",
                "NIFTY",
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 1
        assert payload == {"ok": False, "error": "Missing Breeze credentials"}

    def test_options_main_returns_one_when_report_has_failures(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            bootstrap_verification,
            "verify_breeze_options_bootstrap",
            lambda *args, **kwargs: BootstrapVerificationReport(
                dataset="options",
                data_dir=tmp_path,
                start_date=date(2025, 4, 1),
                end_date=date(2025, 4, 2),
                entities_processed=1,
                successful_entities=0,
                failed_entities=1,
                records_ingested=0,
                qc_passed=True,
                qc_checks_passed=4,
                qc_checks_failed=0,
                errors=("NIFTY-2025-04-03-23000-CE: auth failed",),
            ),
        )

        exit_code = bootstrap_verification.main(
            [
                "options",
                "--start",
                "2025-04-01",
                "--end",
                "2025-04-02",
                "--underlying",
                "NIFTY",
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 1
        assert payload["ok"] is False
        assert payload["failed_entities"] == 1

    def test_options_main_returns_one_when_zero_records_are_ingested(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            bootstrap_verification,
            "verify_breeze_options_bootstrap",
            lambda *args, **kwargs: BootstrapVerificationReport(
                dataset="options",
                data_dir=tmp_path,
                start_date=date(2025, 4, 2),
                end_date=date(2025, 4, 2),
                entities_processed=20,
                successful_entities=0,
                failed_entities=20,
                records_ingested=0,
                qc_passed=True,
                qc_checks_passed=8,
                qc_checks_failed=0,
                errors=(
                    "Verification ingested zero option bars; choose a trading day or "
                    "target a liquid contract with --expiry/--option-type/--strike.",
                ),
            ),
        )

        exit_code = bootstrap_verification.main(
            [
                "options",
                "--start",
                "2025-04-02",
                "--end",
                "2025-04-02",
                "--underlying",
                "NIFTY",
                "--json",
            ]
        )

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 1
        assert payload["ok"] is False
        assert payload["records_ingested"] == 0
