# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Bootstrap Light's options master from ICICI Direct SecurityMaster.zip."""

from __future__ import annotations

import argparse
import csv
import io
import logging
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import DataError
from light.core.types import Exchange, OptionContract, coerce_date, coerce_option_type
from light.data.icici_security_master import (
    DEFAULT_ICICI_SECURITY_MASTER_URL,
    load_icici_security_master_archive,
)
from light.data.options_master import (
    DEFAULT_OPTIONS_MASTER_FILE,
    OptionsMaster,
    normalize_options_underlying,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = logging.getLogger(__name__)

_FO_NSE_SCRIP_MASTER_FILENAME = "FONSEScripMaster.txt"
_SUPPORTED_INSTRUMENTS = frozenset({"OPTIDX"})
_LISTING_STATUS_LISTED = "listed"
_LISTING_STATUS_PRESERVED = "preserved"


@dataclass(frozen=True, slots=True)
class ICICIOptionsImportReport:
    """Summary of an ICICI options-master bootstrap run."""

    source: str
    refresh_date: date
    raw_rows: int
    imported_contracts: int
    skipped_rows: int
    merged_contracts: int
    preserved_existing_contracts: int
    output_path: Path


class ICICIOptionsMasterImporter:
    """Import Light's listed-option registry from ICICI's daily master archive."""

    def __init__(
        self,
        url: str = DEFAULT_ICICI_SECURITY_MASTER_URL,
        *,
        timeout_s: float = 30.0,
    ) -> None:
        self._url = url
        self._timeout_s = timeout_s

    def bootstrap_master(
        self,
        master_file: Path | str = DEFAULT_OPTIONS_MASTER_FILE,
        *,
        archive_path: Path | str | None = None,
        underlyings: Sequence[str] | None = None,
        as_of_date: date | None = None,
    ) -> ICICIOptionsImportReport:
        """Create or refresh ``options_master.json`` from ICICI data."""
        archive_bytes, source = load_icici_security_master_archive(
            url=self._url,
            timeout_s=self._timeout_s,
            archive_path=archive_path,
        )
        imported_entries, raw_rows, skipped_rows = self.parse_archive_bytes(
            archive_bytes,
            underlyings=underlyings,
        )
        master_path = Path(master_file)
        refresh_date = as_of_date or date.today()

        existing_master = OptionsMaster(master_path)
        existing_contracts = {
            contract.contract_key: contract for contract in existing_master.all_contracts()
        }
        merged_master = OptionsMaster(master_path, auto_load=False)

        imported_keys: set[str] = set()
        merged_count = 0
        for contract, metadata in imported_entries:
            imported_keys.add(contract.contract_key)
            existing_contract = existing_contracts.get(contract.contract_key)
            merged_metadata = _merge_listed_contract_metadata(
                existing_master.get_metadata(existing_contract)
                if existing_contract is not None
                else {},
                metadata,
                refresh_date=refresh_date,
            )
            if existing_contract is not None:
                merged_count += 1
            merged_master.add_contract(contract, metadata=merged_metadata)

        preserved_existing = 0
        for contract in existing_master.all_contracts():
            if contract.contract_key in imported_keys:
                continue
            preserved_existing += 1
            merged_master.add_contract(
                contract,
                metadata=_preserve_missing_contract_metadata(
                    existing_master.get_metadata(contract),
                    refresh_date=refresh_date,
                ),
            )

        merged_master.save()

        report = ICICIOptionsImportReport(
            source=source,
            refresh_date=refresh_date,
            raw_rows=raw_rows,
            imported_contracts=len(imported_entries),
            skipped_rows=skipped_rows,
            merged_contracts=merged_count,
            preserved_existing_contracts=preserved_existing,
            output_path=master_path,
        )
        logger.info(
            "Bootstrapped %s option contracts from %s into %s as of %s",
            report.imported_contracts,
            report.source,
            report.output_path,
            report.refresh_date.isoformat(),
        )
        return report

    def parse_archive_bytes(
        self,
        archive_bytes: bytes,
        *,
        underlyings: Sequence[str] | None = None,
    ) -> tuple[list[tuple[OptionContract, dict[str, Any]]], int, int]:
        """Parse index-option contracts from an ICICI SecurityMaster archive."""
        try:
            archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
        except zipfile.BadZipFile as exc:
            raise DataError("ICICI security master archive is not a valid ZIP file") from exc

        allowed_underlyings = (
            {normalize_options_underlying(underlying) for underlying in underlyings}
            if underlyings is not None
            else None
        )

        with archive:
            try:
                member = archive.open(_FO_NSE_SCRIP_MASTER_FILENAME)
            except KeyError as exc:
                raise DataError(
                    f"Archive does not contain required file {_FO_NSE_SCRIP_MASTER_FILENAME!r}"
                ) from exc

            with member, io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as text_stream:
                reader = csv.DictReader(text_stream, skipinitialspace=True)
                entries_by_key: dict[str, tuple[OptionContract, dict[str, Any]]] = {}
                raw_rows = 0
                for row in reader:
                    raw_rows += 1
                    parsed = _parse_option_row(row, allowed_underlyings)
                    if parsed is None:
                        continue
                    contract, metadata = parsed
                    entries_by_key[contract.contract_key] = (contract, metadata)

        entries = sorted(
            entries_by_key.values(),
            key=lambda item: (
                item[0].underlying,
                item[0].expiry,
                item[0].strike,
                item[0].option_type.value,
            ),
        )
        skipped_rows = raw_rows - len(entries)
        return entries, raw_rows, skipped_rows


def _parse_option_row(
    row: dict[str, str | None],
    allowed_underlyings: set[str] | None,
) -> tuple[OptionContract, dict[str, Any]] | None:
    instrument_name = _clean_field(row, "InstrumentName").upper()
    if instrument_name not in _SUPPORTED_INSTRUMENTS:
        return None

    candidate_underlyings = tuple(
        name
        for name in (
            _clean_field(row, "ShortName"),
            _clean_field(row, "ExchangeCode"),
            _clean_field(row, "CompanyName"),
        )
        if name
    )
    if not candidate_underlyings:
        return None

    if (
        allowed_underlyings is not None
        and not {normalize_options_underlying(candidate) for candidate in candidate_underlyings}
        & allowed_underlyings
    ):
        return None

    option_type = coerce_option_type(_clean_field(row, "OptionType"))
    expiry = coerce_date(_clean_field(row, "ExpiryDate"))
    strike = _parse_float(_clean_field(row, "StrikePrice"))
    lot_size = _parse_int(_clean_field(row, "LotSize"))
    if option_type is None or expiry is None or strike is None or lot_size is None:
        return None

    underlying = normalize_options_underlying(candidate_underlyings[0])
    contract = OptionContract(
        underlying=underlying,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        exchange=Exchange.NFO,
        lot_size=lot_size,
    )
    metadata: dict[str, Any] = {
        "token": _clean_field(row, "Token"),
        "short_name": _clean_field(row, "ShortName"),
        "exchange_code": _clean_field(row, "ExchangeCode"),
        "name": _clean_field(row, "CompanyName") or underlying,
        "instrument_name": instrument_name,
    }
    return contract, metadata


def _clean_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in metadata.items()
        if value not in ("", None)
    }


def _merge_listed_contract_metadata(
    existing_metadata: dict[str, Any],
    imported_metadata: dict[str, Any],
    *,
    refresh_date: date,
) -> dict[str, Any]:
    refresh_iso = refresh_date.isoformat()
    merged = _clean_metadata(existing_metadata)
    merged.update(_clean_metadata(imported_metadata))

    first_seen = merged.get("first_seen_on", refresh_iso)
    merged["first_seen_on"] = str(first_seen)
    merged["last_seen_on"] = refresh_iso
    merged["listing_status"] = _LISTING_STATUS_LISTED
    merged.pop("preserved_on", None)
    return merged


def _preserve_missing_contract_metadata(
    existing_metadata: dict[str, Any],
    *,
    refresh_date: date,
) -> dict[str, Any]:
    refresh_iso = refresh_date.isoformat()
    preserved = _clean_metadata(existing_metadata)

    last_seen = preserved.get("last_seen_on")
    first_seen = preserved.get("first_seen_on")
    if first_seen is None:
        preserved["first_seen_on"] = str(last_seen or refresh_iso)
    if last_seen is None:
        preserved["last_seen_on"] = str(preserved["first_seen_on"])

    preserved["listing_status"] = _LISTING_STATUS_PRESERVED
    preserved.setdefault("preserved_on", refresh_iso)
    return preserved


def _clean_field(row: dict[str, str | None], field: str) -> str:
    value = row.get(field)
    return value.strip() if value is not None else ""


def _parse_float(value: str) -> float | None:
    if not value:
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def _parse_int(value: str) -> int | None:
    if not value:
        return None
    try:
        parsed = int(float(value))
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for options-master bootstrapping."""
    parser = argparse.ArgumentParser(
        description="Bootstrap Light's options master from ICICI SecurityMaster.zip",
    )
    parser.add_argument(
        "--archive-path",
        type=Path,
        help="Use an existing SecurityMaster.zip file instead of downloading from ICICI",
    )
    parser.add_argument(
        "--master-file",
        type=Path,
        default=Path(DEFAULT_OPTIONS_MASTER_FILE),
        help="Destination JSON path for the generated options master",
    )
    parser.add_argument(
        "--underlying",
        action="append",
        dest="underlyings",
        help="Limit the imported contracts to one or more underlyings (repeatable)",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_ICICI_SECURITY_MASTER_URL,
        help="ICICI security master URL used when --archive-path is omitted",
    )
    args = parser.parse_args(argv)

    report = ICICIOptionsMasterImporter(url=args.url).bootstrap_master(
        master_file=args.master_file,
        archive_path=args.archive_path,
        underlyings=args.underlyings,
    )

    print(
        "Bootstrapped "
        f"{report.imported_contracts} option contracts from {report.source} "
        f"into {report.output_path} "
        "("
        f"as_of={report.refresh_date.isoformat()}, "
        f"merged={report.merged_contracts}, "
        f"preserved_existing={report.preserved_existing_contracts}, "
        f"skipped={report.skipped_rows}"
        ")."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
