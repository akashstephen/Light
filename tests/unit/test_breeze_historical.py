# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Breeze historical data ingestion."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

import pandas as pd
import pytest

import light.data.bootstrap_breeze_ohlcv as bootstrap_breeze_ohlcv
from light.core.errors import ConfigError
from light.core.types import QCReport, Symbol
from light.data.bootstrap_breeze_ohlcv import (
    BreezeOHLCVBootstrapReport,
    bootstrap_breeze_ohlcv_history,
)
from light.data.breeze_historical import (
    BreezeHistoricalIngester,
    configure_breeze_client,
    load_breeze_credentials,
)
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from pathlib import Path


class FakeBreezeClient:
    """Test double returning pre-built Breeze historical responses."""

    def __init__(self, responses: dict[tuple[str, str, str], dict[str, Any]]) -> None:
        self.responses = responses
        self.requests: list[dict[str, str]] = []

    def get_historical_data_v2(self, **kwargs: str) -> dict[str, Any]:
        self.requests.append(kwargs)
        key = (
            kwargs["stock_code"],
            kwargs["from_date"],
            kwargs["to_date"],
        )
        return self.responses[key]


class FakeSessionClient:
    def __init__(self) -> None:
        self.api_key = "test-key"
        self.secret_key: str | None = None
        self.user_id: str | None = None
        self.session_key: str | None = None
        self.api_handler: Any = None
        self.generated_with: tuple[str, str] | None = None
        self.stock_scripts_loaded = False

    def get_stock_script_list(self) -> None:
        self.stock_scripts_loaded = True

    def generate_session(self, api_secret: str, session_token: str) -> None:
        self.generated_with = (api_secret, session_token)


def _make_history_response(
    symbol: str,
    bars: list[dict[str, str | float | int]],
) -> dict[str, Any]:
    return {
        "Error": None,
        "Status": 200,
        "Success": [
            {
                "stock_code": symbol,
                "exchange_code": "NSE",
                **bar,
            }
            for bar in bars
        ],
    }


def _identity_symbol_resolver(symbol: str, exchange: str) -> str:
    del exchange
    return symbol


class TestLoadBreezeCredentials:
    def test_reads_credentials_from_env_file_and_env(self, tmp_path: Path) -> None:
        env_file = tmp_path / "breeze.env"
        env_file.write_text(
            "\n".join(
                [
                    "# comment",
                    "export BREEZE_API_KEY='file-key'",
                    "BREEZE_API_SECRET=file-secret",
                    "BREEZE_API_SESSION=file-api-session",
                    "",
                ]
            )
        )

        credentials = load_breeze_credentials(
            env_file=env_file,
            environ={
                "BREEZE_API_KEY": "env-key",
                "BREEZE_API_SECRET": "env-secret",
                "BREEZE_SESSION_TOKEN": "env-session-token",
            },
        )

        assert credentials == {
            "api_key": "env-key",
            "api_secret": "env-secret",
            "session_token": "env-session-token",
            "api_session": "file-api-session",
        }

    def test_raises_for_missing_credentials(self, tmp_path: Path) -> None:
        env_file = tmp_path / "breeze.env"
        env_file.write_text("BREEZE_API_KEY=file-key\n")

        with pytest.raises(ConfigError, match="Missing Breeze credentials"):
            load_breeze_credentials(env_file=env_file, environ={})

    def test_reads_credentials_from_breeze_env_file_env_var(
        self,
        tmp_path: Path,
    ) -> None:
        env_file = tmp_path / "custom-breeze.env"
        env_file.write_text(
            "\n".join(
                [
                    "BREEZE_API_KEY=file-key",
                    "BREEZE_API_SECRET=file-secret",
                    "BREEZE_API_SESSION=file-api-session",
                    "",
                ]
            )
        )

        credentials = load_breeze_credentials(
            environ={"BREEZE_ENV_FILE": str(env_file)}
        )

        assert credentials == {
            "api_key": "file-key",
            "api_secret": "file-secret",
            "session_token": "",
            "api_session": "file-api-session",
        }

    def test_prefers_session_token_for_unattended_jobs(self, tmp_path: Path) -> None:
        env_file = tmp_path / "breeze.env"
        env_file.write_text(
            "\n".join(
                [
                    "BREEZE_API_KEY=file-key",
                    "BREEZE_API_SECRET=file-secret",
                    "BREEZE_SESSION_TOKEN=file-session-token",
                    "",
                ]
            )
        )

        credentials = load_breeze_credentials(env_file=env_file, environ={})

        assert credentials == {
            "api_key": "file-key",
            "api_secret": "file-secret",
            "session_token": "file-session-token",
            "api_session": "",
        }

    def test_parses_shell_escaped_values_written_by_setup_script(self, tmp_path: Path) -> None:
        env_file = tmp_path / "breeze.env"
        env_file.write_text(
            "\n".join(
                [
                    r"BREEZE_API_KEY=TEST_API_KEY_12345",
                    "BREEZE_API_SECRET='secret value'",
                    "BREEZE_SESSION_TOKEN=session-token",
                    "",
                ]
            )
        )

        credentials = load_breeze_credentials(env_file=env_file, environ={})

        assert credentials == {
            "api_key": "TEST_API_KEY_12345",
            "api_secret": "secret value",
            "session_token": "session-token",
            "api_session": "",
        }


class TestConfigureBreezeClient:
    def test_seeds_client_directly_from_session_token(self) -> None:
        client = FakeSessionClient()

        configure_breeze_client(
            client,
            credentials={
                "api_key": "key",
                "api_secret": "secret",
                "session_token": "dXNlcjpwZXJzaXN0ZW50LXNlc3Npb24=",
                "api_session": "",
            },
            api_handler_factory=lambda seeded_client: {"seeded": seeded_client.session_key},
        )

        assert client.generated_with is None
        assert client.secret_key == "secret"
        assert client.user_id == "user"
        assert client.session_key == "persistent-session"
        assert client.stock_scripts_loaded is True
        assert client.api_handler == {"seeded": "persistent-session"}

    def test_falls_back_to_api_session_exchange(self) -> None:
        client = FakeSessionClient()

        configure_breeze_client(
            client,
            credentials={
                "api_key": "key",
                "api_secret": "secret",
                "session_token": "not-a-base64-session-token",
                "api_session": "fresh-api-session",
            },
            api_handler_factory=lambda _: None,
        )

        assert client.generated_with == ("secret", "fresh-api-session")


class TestBreezeHistoricalIngester:
    def test_ingests_daily_history_and_writes_canonical_parquet(
        self,
        tmp_path: Path,
    ) -> None:
        client = FakeBreezeClient(
            {
                (
                    "RELIANCE",
                    "2025-03-03T00:00:00.000Z",
                    "2025-03-04T23:59:59.000Z",
                ): _make_history_response(
                    "RELIANCE",
                    [
                        {
                            "datetime": "2025-03-03 00:00:00",
                            "open": 2500.0,
                            "high": 2525.0,
                            "low": 2490.0,
                            "close": 2510.0,
                            "volume": 5_000_000,
                        },
                        {
                            "datetime": "2025-03-04 00:00:00",
                            "open": 2512.0,
                            "high": 2530.0,
                            "low": 2501.0,
                            "close": 2520.0,
                            "volume": 4_800_000,
                        },
                    ],
                ),
            }
        )
        ingester = BreezeHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
            symbol_resolver=_identity_symbol_resolver,
        )

        result = ingester.ingest_symbol_history(
            "RELIANCE",
            date(2025, 3, 3),
            date(2025, 3, 4),
            chunk_days=10,
        )

        assert result.success
        assert result.records_ingested == 2
        assert len(result.raw_files) == 1
        parquet_path = tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet"
        assert parquet_path.exists()
        df = pd.read_parquet(parquet_path)
        assert df["symbol"].tolist() == ["RELIANCE", "RELIANCE"]
        assert df["close"].tolist() == [2510.0, 2520.0]

    def test_writes_cross_year_ranges_to_separate_year_files(
        self,
        tmp_path: Path,
    ) -> None:
        client = FakeBreezeClient(
            {
                (
                    "INFY",
                    "2024-12-31T00:00:00.000Z",
                    "2025-01-01T23:59:59.000Z",
                ): _make_history_response(
                    "INFY",
                    [
                        {
                            "datetime": "2024-12-31 00:00:00",
                            "open": 1500.0,
                            "high": 1510.0,
                            "low": 1490.0,
                            "close": 1505.0,
                            "volume": 2_000_000,
                        },
                        {
                            "datetime": "2025-01-01 00:00:00",
                            "open": 1510.0,
                            "high": 1520.0,
                            "low": 1500.0,
                            "close": 1515.0,
                            "volume": 2_100_000,
                        },
                    ],
                ),
            }
        )
        ingester = BreezeHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
            symbol_resolver=_identity_symbol_resolver,
        )

        result = ingester.ingest_symbol_history(
            "INFY",
            date(2024, 12, 31),
            date(2025, 1, 1),
            chunk_days=10,
        )

        assert result.success
        assert (tmp_path / "clean" / "ohlcv" / "equity" / "2024.parquet").exists()
        assert (tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet").exists()

    def test_resolves_icici_short_code_but_keeps_canonical_symbol(
        self,
        tmp_path: Path,
    ) -> None:
        client = FakeBreezeClient(
            {
                (
                    "RELIND",
                    "2025-03-03T00:00:00.000Z",
                    "2025-03-03T23:59:59.000Z",
                ): _make_history_response(
                    "RELIND",
                    [
                        {
                            "datetime": "2025-03-03 00:00:00",
                            "open": 2500.0,
                            "high": 2525.0,
                            "low": 2490.0,
                            "close": 2510.0,
                            "volume": 5_000_000,
                        }
                    ],
                ),
            }
        )
        ingester = BreezeHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
            symbol_resolver=lambda symbol, exchange: "RELIND",
        )

        result = ingester.ingest_symbol_history(
            "RELIANCE",
            date(2025, 3, 3),
            date(2025, 3, 3),
            chunk_days=10,
        )

        assert result.success
        assert result.symbol == "RELIANCE"
        assert client.requests[0]["stock_code"] == "RELIND"
        df = pd.read_parquet(tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet")
        assert df["symbol"].tolist() == ["RELIANCE"]

    def test_collects_broker_errors_per_symbol(self, tmp_path: Path) -> None:
        client = FakeBreezeClient(
            {
                (
                    "SBIN",
                    "2025-03-03T00:00:00.000Z",
                    "2025-03-03T23:59:59.000Z",
                ): {
                    "Error": "invalid stock code",
                    "Status": 400,
                    "Success": [],
                },
            }
        )
        ingester = BreezeHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
            symbol_resolver=_identity_symbol_resolver,
        )

        result = ingester.ingest_symbol_history(
            "SBIN",
            date(2025, 3, 3),
            date(2025, 3, 3),
            chunk_days=1,
        )

        assert not result.success
        assert result.records_ingested == 0
        assert result.errors == (
            "2025-03-03..2025-03-03: invalid stock code",
            "No historical data returned for SBIN between 2025-03-03 and 2025-03-03",
        )


class TestBootstrapBreezeOHLCVHistory:
    def test_bootstraps_symbols_from_master_and_runs_qc(
        self,
        tmp_path: Path,
    ) -> None:
        master_file = tmp_path / "symbol_master.json"
        master = SymbolMaster(master_file)
        master.add_symbol(
            Symbol(
                nse_symbol="INFY",
                isin="INE009A01021",
                name="Infosys Limited",
            )
        )
        master.add_symbol(
            Symbol(
                nse_symbol="RELIANCE",
                isin="INE002A01018",
                name="Reliance Industries Limited",
            )
        )
        master.save()

        client = FakeBreezeClient(
            {
                (
                    "INFY",
                    "2025-03-03T00:00:00.000Z",
                    "2025-03-03T23:59:59.000Z",
                ): _make_history_response(
                    "INFY",
                    [
                        {
                            "datetime": "2025-03-03 00:00:00",
                            "open": 1500.0,
                            "high": 1510.0,
                            "low": 1490.0,
                            "close": 1505.0,
                            "volume": 2_000_000,
                        }
                    ],
                ),
                (
                    "RELIANCE",
                    "2025-03-03T00:00:00.000Z",
                    "2025-03-03T23:59:59.000Z",
                ): _make_history_response(
                    "RELIANCE",
                    [
                        {
                            "datetime": "2025-03-03 00:00:00",
                            "open": 2500.0,
                            "high": 2520.0,
                            "low": 2490.0,
                            "close": 2510.0,
                            "volume": 5_000_000,
                        }
                    ],
                ),
            }
        )
        ingester = BreezeHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
            symbol_resolver=_identity_symbol_resolver,
        )

        report = bootstrap_breeze_ohlcv_history(
            date(2025, 3, 3),
            date(2025, 3, 3),
            data_dir=tmp_path,
            all_symbols=True,
            master_file=master_file,
            ingester=ingester,
        )

        assert report.symbols_processed == 2
        assert report.successful_symbols == 2
        assert report.failed_symbols == 0
        assert report.records_ingested == 2
        assert report.qc_report is not None
        assert report.qc_report.passed
        assert report.errors == ()


class TestBootstrapBreezeMain:
    def test_returns_zero_when_ingestion_and_qc_pass(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        report = BreezeOHLCVBootstrapReport(
            data_dir=tmp_path,
            start_date=date(2025, 3, 3),
            end_date=date(2025, 3, 3),
            symbols_processed=2,
            successful_symbols=2,
            failed_symbols=0,
            records_ingested=200,
            qc_report=QCReport(
                dataset="ohlcv_equity",
                checks_passed=9,
                checks_failed=0,
                warnings=(),
                errors=(),
            ),
        )
        monkeypatch.setattr(
            bootstrap_breeze_ohlcv,
            "bootstrap_breeze_ohlcv_history",
            lambda start, end, **kwargs: report,
        )

        exit_code = bootstrap_breeze_ohlcv.main(
            [
                "--start",
                "2025-03-03",
                "--end",
                "2025-03-03",
                "--symbols",
                "RELIANCE",
                "INFY",
                "--data-dir",
                str(tmp_path),
            ]
        )

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Bootstrapped 200 records across 2/2 symbols" in captured.out
        assert "QC passed: 9 checks passed, 0 failed." in captured.out

    def test_returns_one_when_bootstrap_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            bootstrap_breeze_ohlcv,
            "bootstrap_breeze_ohlcv_history",
            lambda start, end, **kwargs: (_ for _ in ()).throw(
                ConfigError("Missing Breeze credentials")
            ),
        )

        exit_code = bootstrap_breeze_ohlcv.main(
            [
                "--start",
                "2025-03-03",
                "--end",
                "2025-03-03",
                "--symbols",
                "RELIANCE",
                "--data-dir",
                str(tmp_path),
            ]
        )

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error: Missing Breeze credentials" in captured.out
