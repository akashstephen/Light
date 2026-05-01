# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for ICICI-based symbol-master bootstrapping."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from typing import TYPE_CHECKING

from light.core.types import Symbol
from light.data.icici_security_master import (
    ICICISecurityMasterImporter,
    load_icici_equity_code_maps,
    resolve_icici_equity_broker_code,
    resolve_icici_equity_symbol,
)
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from pathlib import Path

_FIELDS = [
    "Token",
    "ShortName",
    "Series",
    "CompanyName",
    "DateOfListing",
    "DateOfDeListing",
    "ISINCode",
    "ExchangeCode",
]


def _write_icici_archive(path: Path, rows: list[dict[str, str]]) -> Path:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_FIELDS)
    writer.writeheader()
    writer.writerows(rows)

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("NSEScripMaster.txt", buffer.getvalue())
    return path


class TestParseArchiveBytes:
    def test_uses_exchange_code_as_canonical_symbol(self, tmp_path: Path) -> None:
        archive = _write_icici_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "2885",
                    "ShortName": "RELIND",
                    "Series": "EQ",
                    "CompanyName": "RELIANCE INDUSTRIES",
                    "DateOfListing": "01-Jan-2000",
                    "DateOfDeListing": "",
                    "ISINCode": "INE002A01018",
                    "ExchangeCode": "RELIANCE",
                }
            ],
        )

        symbols, raw_rows, skipped_rows = ICICISecurityMasterImporter().parse_archive_bytes(
            archive.read_bytes()
        )

        assert raw_rows == 1
        assert skipped_rows == 0
        assert len(symbols) == 1
        assert symbols[0].nse_symbol == "RELIANCE"
        assert symbols[0].isin == "INE002A01018"
        assert symbols[0].name == "RELIANCE INDUSTRIES"
        assert symbols[0].listing_date == date(2000, 1, 1)

    def test_skips_non_equity_and_incomplete_rows(self, tmp_path: Path) -> None:
        archive = _write_icici_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "1",
                    "ShortName": "GOOD",
                    "Series": "EQ",
                    "CompanyName": "GOOD LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE000A01010",
                    "ExchangeCode": "GOOD",
                },
                {
                    "Token": "2",
                    "ShortName": "SME1",
                    "Series": "SM",
                    "CompanyName": "SME LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE000A01011",
                    "ExchangeCode": "SME1",
                },
                {
                    "Token": "3",
                    "ShortName": "NOISIN",
                    "Series": "EQ",
                    "CompanyName": "NO ISIN LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "",
                    "ExchangeCode": "NOISIN",
                },
                {
                    "Token": "4",
                    "ShortName": "NOSYM",
                    "Series": "BE",
                    "CompanyName": "NO SYMBOL LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE000A01012",
                    "ExchangeCode": "",
                },
            ],
        )

        symbols, raw_rows, skipped_rows = ICICISecurityMasterImporter().parse_archive_bytes(
            archive.read_bytes()
        )

        assert raw_rows == 4
        assert skipped_rows == 3
        assert [symbol.nse_symbol for symbol in symbols] == ["GOOD"]


class TestBootstrapMaster:
    def test_merges_existing_metadata_and_preserves_orphans(self, tmp_path: Path) -> None:
        master_file = tmp_path / "symbol_master.json"
        master = SymbolMaster(master_file)

        master.add_symbol(
            Symbol(
                nse_symbol="HDFC",
                isin="INE040A01034",
                name="HDFC Bank Limited",
                sector="Banking",
                listing_date=date(1998, 1, 1),
            )
        )
        master.add_symbol(
            Symbol(
                nse_symbol="OLDSTOCK",
                isin="INE999Z01010",
                name="Old Delisted Company",
                sector="Manufacturing",
            )
        )
        master.save()

        archive = _write_icici_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "10",
                    "ShortName": "HDFBAN",
                    "Series": "EQ",
                    "CompanyName": "HDFC BANK LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE040A01034",
                    "ExchangeCode": "HDFCBANK",
                },
                {
                    "Token": "11",
                    "ShortName": "RELIND",
                    "Series": "EQ",
                    "CompanyName": "RELIANCE INDUSTRIES",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE002A01018",
                    "ExchangeCode": "RELIANCE",
                },
            ],
        )

        report = ICICISecurityMasterImporter().bootstrap_master(
            master_file=master_file,
            archive_path=archive,
        )

        assert report.imported_symbols == 2
        assert report.merged_symbols == 1
        assert report.preserved_existing_symbols == 1

        reloaded = SymbolMaster(master_file)
        hdfc_bank = reloaded.lookup("HDFCBANK")
        assert hdfc_bank.sector == "Banking"
        assert hdfc_bank.listing_date == date(1998, 1, 1)
        assert hdfc_bank.previous_symbols == ("HDFC",)
        assert reloaded.lookup("HDFC").isin == "INE040A01034"
        assert reloaded.lookup("OLDSTOCK").isin == "INE999Z01010"
        assert reloaded.lookup("RELIANCE").isin == "INE002A01018"


class TestICICIEquityCodeMaps:
    def test_loads_short_name_to_exchange_code_mapping(self, tmp_path: Path) -> None:
        archive = _write_icici_archive(
            tmp_path / "SecurityMaster.zip",
            [
                {
                    "Token": "47",
                    "ShortName": "RELIND",
                    "Series": "EQ",
                    "CompanyName": "RELIANCE INDUSTRIES",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE002A01018",
                    "ExchangeCode": "RELIANCE",
                },
                {
                    "Token": "48",
                    "ShortName": "INFTEC",
                    "Series": "EQ",
                    "CompanyName": "INFOSYS LIMITED",
                    "DateOfListing": "",
                    "DateOfDeListing": "",
                    "ISINCode": "INE009A01021",
                    "ExchangeCode": "INFY",
                },
            ],
        )

        broker_by_symbol, symbol_by_broker = load_icici_equity_code_maps(
            archive_path=archive
        )

        assert broker_by_symbol["RELIANCE"] == "RELIND"
        assert broker_by_symbol["INFY"] == "INFTEC"
        assert symbol_by_broker["RELIND"] == "RELIANCE"
        assert symbol_by_broker["INFTEC"] == "INFY"
        assert resolve_icici_equity_broker_code("RELIANCE", archive_path=archive) == "RELIND"
        assert resolve_icici_equity_symbol("RELIND", archive_path=archive) == "RELIANCE"
