# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for ICICI-based options-master bootstrapping."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from typing import TYPE_CHECKING

from light.core.types import Exchange, OptionContract, OptionType
from light.data.icici_options_master import ICICIOptionsMasterImporter
from light.data.options_master import OptionsMaster

if TYPE_CHECKING:
    from pathlib import Path

_FIELDS = [
    "Token",
    "InstrumentName",
    "ShortName",
    "ExpiryDate",
    "StrikePrice",
    "OptionType",
    "LotSize",
    "CompanyName",
    "ExchangeCode",
]


def _write_icici_options_archive(path: Path, rows: list[dict[str, str]]) -> Path:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_FIELDS)
    writer.writeheader()
    writer.writerows(rows)

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("FONSEScripMaster.txt", buffer.getvalue())
    return path


class TestParseArchiveBytes:
    def test_uses_short_name_as_canonical_underlying(self, tmp_path: Path) -> None:
        archive = _write_icici_options_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "1001",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "NIFTY",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "23000",
                    "OptionType": "CE",
                    "LotSize": "25",
                    "CompanyName": "NIFTY 50",
                    "ExchangeCode": "NIFTY 50",
                }
            ],
        )

        entries, raw_rows, skipped_rows = ICICIOptionsMasterImporter().parse_archive_bytes(
            archive.read_bytes()
        )

        assert raw_rows == 1
        assert skipped_rows == 0
        contract, metadata = entries[0]
        assert contract == OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        assert metadata["exchange_code"] == "NIFTY 50"
        assert metadata["name"] == "NIFTY 50"

    def test_filters_to_requested_underlyings_and_optidx_only(
        self,
        tmp_path: Path,
    ) -> None:
        archive = _write_icici_options_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "1001",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "NIFTY",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "23000",
                    "OptionType": "CE",
                    "LotSize": "25",
                    "CompanyName": "NIFTY 50",
                    "ExchangeCode": "NIFTY 50",
                },
                {
                    "Token": "1002",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "CNXBAN",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "50000",
                    "OptionType": "CE",
                    "LotSize": "30",
                    "CompanyName": "NIFTY BANK",
                    "ExchangeCode": "NIFTY BANK",
                },
                {
                    "Token": "1003",
                    "InstrumentName": "OPTSTK",
                    "ShortName": "RELIANCE",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "3000",
                    "OptionType": "CE",
                    "LotSize": "250",
                    "CompanyName": "RELIANCE INDUSTRIES",
                    "ExchangeCode": "RELIANCE",
                },
            ],
        )

        entries, raw_rows, skipped_rows = ICICIOptionsMasterImporter().parse_archive_bytes(
            archive.read_bytes(),
            underlyings=["NIFTY"],
        )

        assert raw_rows == 3
        assert skipped_rows == 2
        assert [contract.underlying for contract, _ in entries] == ["NIFTY"]


class TestBootstrapMaster:
    def test_merges_existing_entries_and_preserves_historical_contracts(
        self,
        tmp_path: Path,
    ) -> None:
        master_file = tmp_path / "options_master.json"
        master = OptionsMaster(master_file)
        existing_current = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        historical = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 1, 30),
            strike=22000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        master.add_contract(
            existing_current,
            metadata={
                "tag": "manual",
                "first_seen_on": "2025-01-15",
                "last_seen_on": "2025-01-15",
                "listing_status": "preserved",
                "preserved_on": "2025-01-31",
            },
        )
        master.add_contract(
            historical,
            metadata={
                "tag": "historical",
                "first_seen_on": "2025-01-10",
                "last_seen_on": "2025-01-10",
            },
        )
        master.save()

        archive = _write_icici_options_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "2001",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "NIFTY",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "23000",
                    "OptionType": "CE",
                    "LotSize": "25",
                    "CompanyName": "NIFTY 50",
                    "ExchangeCode": "NIFTY 50",
                },
                {
                    "Token": "2002",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "NIFTY",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "23000",
                    "OptionType": "PE",
                    "LotSize": "25",
                    "CompanyName": "NIFTY 50",
                    "ExchangeCode": "NIFTY 50",
                },
            ],
        )

        report = ICICIOptionsMasterImporter().bootstrap_master(
            master_file=master_file,
            archive_path=archive,
            underlyings=["NIFTY"],
            as_of_date=date(2025, 2, 1),
        )

        assert report.refresh_date == date(2025, 2, 1)
        assert report.imported_contracts == 2
        assert report.merged_contracts == 1
        assert report.preserved_existing_contracts == 1

        reloaded = OptionsMaster(master_file)
        assert len(reloaded.all_contracts(underlying="NIFTY")) == 3
        current_metadata = reloaded.get_metadata(existing_current)
        assert current_metadata["tag"] == "manual"
        assert current_metadata["first_seen_on"] == "2025-01-15"
        assert current_metadata["last_seen_on"] == "2025-02-01"
        assert current_metadata["listing_status"] == "listed"
        assert "preserved_on" not in current_metadata

        historical_metadata = reloaded.get_metadata(historical)
        assert historical_metadata["tag"] == "historical"
        assert historical_metadata["first_seen_on"] == "2025-01-10"
        assert historical_metadata["last_seen_on"] == "2025-01-10"
        assert historical_metadata["listing_status"] == "preserved"
        assert historical_metadata["preserved_on"] == "2025-02-01"

    def test_stamps_listing_tracking_metadata_for_new_contracts(
        self,
        tmp_path: Path,
    ) -> None:
        master_file = tmp_path / "options_master.json"
        archive = _write_icici_options_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "2001",
                    "InstrumentName": "OPTIDX",
                    "ShortName": "NIFTY",
                    "ExpiryDate": "27-Feb-2025",
                    "StrikePrice": "23000",
                    "OptionType": "CE",
                    "LotSize": "25",
                    "CompanyName": "NIFTY 50",
                    "ExchangeCode": "NIFTY 50",
                }
            ],
        )

        ICICIOptionsMasterImporter().bootstrap_master(
            master_file=master_file,
            archive_path=archive,
            underlyings=["NIFTY"],
            as_of_date=date(2025, 2, 1),
        )

        contract = OptionsMaster(master_file).lookup(
            "NIFTY",
            date(2025, 2, 27),
            23000.0,
            OptionType.CE,
        )
        metadata = OptionsMaster(master_file).get_metadata(contract)
        assert metadata["first_seen_on"] == "2025-02-01"
        assert metadata["last_seen_on"] == "2025-02-01"
        assert metadata["listing_status"] == "listed"
        assert "preserved_on" not in metadata
