# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Breeze options historical ingestion."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

import pandas as pd

from light.core.types import OptionContract, OptionType
from light.data.bootstrap_breeze_options import bootstrap_breeze_options_history
from light.data.breeze_options_historical import (
    BreezeOptionsHistoricalIngester,
    option_expiry_parquet_path,
    resolve_breeze_option_plans,
)
from light.data.options_master import OptionsMaster

if TYPE_CHECKING:
    from pathlib import Path


class FakeBreezeClient:
    """Test double returning pre-built Breeze historical option responses."""

    def __init__(
        self, responses: dict[tuple[str, str, str, str, str, str], dict[str, Any]]
    ) -> None:
        self.responses = responses
        self.requests: list[dict[str, str]] = []

    def get_historical_data_v2(self, **kwargs: str) -> dict[str, Any]:
        self.requests.append(kwargs)
        key = (
            kwargs["stock_code"],
            kwargs["from_date"],
            kwargs["to_date"],
            kwargs["expiry_date"],
            kwargs["right"],
            kwargs["strike_price"],
        )
        return self.responses[key]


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
                "exchange_code": "NFO",
                **bar,
            }
            for bar in bars
        ],
    }


class TestBreezeOptionsHistoricalIngester:
    def test_ingests_contract_history_and_writes_canonical_parquet(
        self,
        tmp_path: Path,
    ) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        client = FakeBreezeClient(
            {
                (
                    "NIFTY",
                    "2025-01-01T00:00:00.000Z",
                    "2025-01-02T23:59:59.000Z",
                    "2025-02-27T07:00:00.000Z",
                    "call",
                    "23000",
                ): _make_history_response(
                    "NIFTY",
                    [
                        {
                            "datetime": "2025-01-01 00:00:00",
                            "open": 100.0,
                            "high": 105.0,
                            "low": 98.0,
                            "close": 102.0,
                            "volume": 10_000,
                            "open_interest": 50_000,
                        },
                        {
                            "datetime": "2025-01-02 00:00:00",
                            "open": 103.0,
                            "high": 107.0,
                            "low": 101.0,
                            "close": 106.0,
                            "volume": 10_500,
                            "open_interest": 51_000,
                        },
                    ],
                ),
            }
        )
        ingester = BreezeOptionsHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
        )

        result = ingester.ingest_contract_history(
            contract,
            date(2025, 1, 1),
            date(2025, 1, 2),
            chunk_days=10,
        )

        assert result.success
        assert result.records_ingested == 2
        assert len(result.raw_files) == 1
        parquet_path = tmp_path / "clean" / "options" / "nifty" / "2025" / "2025-02-27.parquet"
        assert parquet_path.exists()
        df = pd.read_parquet(parquet_path)
        assert df["symbol"].tolist() == ["NIFTY", "NIFTY"]
        assert df["option_type"].tolist() == ["CE", "CE"]
        assert df["contract_key"].tolist() == [
            contract.contract_key,
            contract.contract_key,
        ]

    def test_can_treat_empty_history_as_non_fatal(self, tmp_path: Path) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        client = FakeBreezeClient(
            {
                (
                    "NIFTY",
                    "2025-01-01T00:00:00.000Z",
                    "2025-01-02T23:59:59.000Z",
                    "2025-02-27T07:00:00.000Z",
                    "call",
                    "23000",
                ): _make_history_response("NIFTY", []),
            }
        )
        ingester = BreezeOptionsHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
        )

        result = ingester.ingest_contract_history(
            contract,
            date(2025, 1, 1),
            date(2025, 1, 2),
            chunk_days=10,
            empty_result_is_error=False,
        )

        assert result.success
        assert result.records_ingested == 0
        assert len(result.raw_files) == 1

    def test_resolve_plans_filters_master_contracts(self, tmp_path: Path) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        master.add_contract(
            OptionContract(
                underlying="NIFTY",
                expiry=date(2025, 2, 27),
                strike=23000.0,
                option_type=OptionType.CE,
                lot_size=25,
            )
        )
        master.add_contract(
            OptionContract(
                underlying="NIFTY",
                expiry=date(2025, 2, 27),
                strike=23000.0,
                option_type=OptionType.PE,
                lot_size=25,
            )
        )
        master.add_contract(
            OptionContract(
                underlying="BANKNIFTY",
                expiry=date(2025, 2, 27),
                strike=50000.0,
                option_type=OptionType.CE,
                lot_size=30,
            )
        )
        master.save()

        plans = resolve_breeze_option_plans(
            start=date(2025, 1, 1),
            end=date(2025, 2, 28),
            underlyings=["NIFTY"],
            master_file=master_file,
            expiries=[date(2025, 2, 27)],
            option_types=["PE"],
        )

        assert len(plans) == 1
        assert plans[0].contract.option_type is OptionType.PE
        assert plans[0].contract.underlying == "NIFTY"

    def test_resolve_plans_can_filter_by_strike(self, tmp_path: Path) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        for strike in (19800.0, 20200.0, 20600.0):
            master.add_contract(
                OptionContract(
                    underlying="NIFTY",
                    expiry=date(2025, 2, 27),
                    strike=strike,
                    option_type=OptionType.CE,
                    lot_size=25,
                )
            )
        master.save()

        plans = resolve_breeze_option_plans(
            start=date(2025, 2, 1),
            end=date(2025, 2, 27),
            underlyings=["NIFTY"],
            master_file=master_file,
            expiries=[date(2025, 2, 27)],
            option_types=["CE"],
            strikes=[20200.0],
        )

        assert len(plans) == 1
        assert plans[0].contract.strike == 20200.0

    def test_resolve_plans_can_limit_to_upcoming_expiries(self, tmp_path: Path) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        for expiry in (date(2025, 2, 6), date(2025, 2, 13), date(2025, 2, 27)):
            for option_type in (OptionType.CE, OptionType.PE):
                master.add_contract(
                    OptionContract(
                        underlying="NIFTY",
                        expiry=expiry,
                        strike=23000.0,
                        option_type=option_type,
                        lot_size=25,
                    )
                )
        master.save()

        plans = resolve_breeze_option_plans(
            start=date(2025, 2, 1),
            end=date(2025, 2, 28),
            underlyings=["NIFTY"],
            master_file=master_file,
            upcoming_expiries=2,
            expiry_reference_date=date(2025, 2, 7),
        )

        assert sorted({plan.contract.expiry for plan in plans}) == [
            date(2025, 2, 13),
            date(2025, 2, 27),
        ]

    def test_resolve_plans_can_filter_to_recent_and_future_expiries(
        self,
        tmp_path: Path,
    ) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        for expiry in (date(2025, 1, 30), date(2025, 2, 13), date(2025, 2, 27)):
            master.add_contract(
                OptionContract(
                    underlying="NIFTY",
                    expiry=expiry,
                    strike=23000.0,
                    option_type=OptionType.CE,
                    lot_size=25,
                )
            )
        master.save()

        plans = resolve_breeze_option_plans(
            start=date(2025, 1, 1),
            end=date(2025, 2, 28),
            underlyings=["NIFTY"],
            master_file=master_file,
            expiry_on_or_after=date(2025, 2, 1),
        )

        assert sorted({plan.contract.expiry for plan in plans}) == [
            date(2025, 2, 13),
            date(2025, 2, 27),
        ]

    def test_resolve_plans_resume_from_existing_data(self, tmp_path: Path) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        put = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.PE,
            lot_size=25,
        )
        master.add_contract(call)
        master.add_contract(put)
        master.save()

        parquet_path = option_expiry_parquet_path(
            tmp_path,
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
        )
        parquet_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "contract_key": [call.contract_key, call.contract_key, put.contract_key],
                "date": [
                    date(2025, 1, 1),
                    date(2025, 1, 3),
                    date(2025, 1, 5),
                ],
            }
        ).to_parquet(parquet_path)

        plans = resolve_breeze_option_plans(
            start=date(2025, 1, 1),
            end=date(2025, 1, 5),
            underlyings=["NIFTY"],
            master_file=master_file,
            data_dir=tmp_path,
            resume_existing=True,
        )

        assert len(plans) == 1
        assert plans[0].contract == call
        assert plans[0].start_date == date(2025, 1, 4)
        assert plans[0].end_date == date(2025, 1, 5)


class TestBootstrapBreezeOptionsHistory:
    def test_bootstraps_contracts_from_master_and_runs_qc(
        self,
        tmp_path: Path,
    ) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        put = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.PE,
            lot_size=25,
        )
        master.add_contract(call)
        master.add_contract(put)
        master.save()

        client = FakeBreezeClient(
            {
                (
                    "NIFTY",
                    "2025-01-01T00:00:00.000Z",
                    "2025-01-01T23:59:59.000Z",
                    "2025-02-27T07:00:00.000Z",
                    "call",
                    "23000",
                ): _make_history_response(
                    "NIFTY",
                    [
                        {
                            "datetime": "2025-01-01 00:00:00",
                            "open": 100.0,
                            "high": 102.0,
                            "low": 99.0,
                            "close": 101.0,
                            "volume": 10_000,
                            "open_interest": 50_000,
                        }
                    ],
                ),
                (
                    "NIFTY",
                    "2025-01-01T00:00:00.000Z",
                    "2025-01-01T23:59:59.000Z",
                    "2025-02-27T07:00:00.000Z",
                    "put",
                    "23000",
                ): _make_history_response(
                    "NIFTY",
                    [
                        {
                            "datetime": "2025-01-01 00:00:00",
                            "open": 95.0,
                            "high": 97.0,
                            "low": 94.0,
                            "close": 96.0,
                            "volume": 9_500,
                            "open_interest": 48_000,
                        }
                    ],
                ),
            }
        )
        ingester = BreezeOptionsHistoricalIngester(
            tmp_path,
            breeze_client=client,
            request_sleep_seconds=0.0,
        )

        report = bootstrap_breeze_options_history(
            date(2025, 1, 1),
            date(2025, 1, 1),
            data_dir=tmp_path,
            underlyings=["NIFTY"],
            master_file=master_file,
            ingester=ingester,
        )

        assert report.contracts_processed == 2
        assert report.successful_contracts == 2
        assert report.failed_contracts == 0
        assert report.records_ingested == 2
        assert report.qc_report is not None
        assert report.qc_report.passed
