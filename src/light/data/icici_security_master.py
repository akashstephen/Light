# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Bootstrap Light symbol metadata from ICICI Direct SecurityMaster.zip."""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from light.core.errors import DataError
from light.core.types import Symbol
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

logger = logging.getLogger(__name__)

DEFAULT_ICICI_SECURITY_MASTER_URL = (
    "https://directlink.icicidirect.com/NewSecurityMaster/SecurityMaster.zip"
)
_NSE_SCRIP_MASTER_FILENAME = "NSEScripMaster.txt"
_SUPPORTED_EQUITY_SERIES = frozenset({"EQ", "BE"})
_DATE_FORMATS = ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y")


def load_icici_security_master_archive(
    *,
    url: str = DEFAULT_ICICI_SECURITY_MASTER_URL,
    timeout_s: float = 30.0,
    archive_path: Path | str | None = None,
) -> tuple[bytes, str]:
    """Load the ICICI security-master archive from disk or over HTTP."""
    if archive_path is not None:
        path = Path(archive_path)
        try:
            return path.read_bytes(), str(path)
        except OSError as exc:
            raise DataError(f"Failed to read ICICI security master archive {path}: {exc}") from exc

    try:
        with urlopen(url, timeout=timeout_s) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise DataError(f"ICICI security master download failed with HTTP status {status}")
            return response.read(), url
    except HTTPError as exc:
        raise DataError(f"ICICI security master download failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise DataError(f"ICICI security master download failed: {exc.reason}") from exc
    except OSError as exc:
        raise DataError(f"ICICI security master download failed: {exc}") from exc


@dataclass(frozen=True, slots=True)
class ICICISymbolImportReport:
    """Summary of a symbol-master bootstrap run."""

    source: str
    raw_rows: int
    imported_symbols: int
    skipped_rows: int
    merged_symbols: int
    preserved_existing_symbols: int
    output_path: Path


class ICICISecurityMasterImporter:
    """Import Light's symbol master from ICICI Direct's daily security master."""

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
        master_file: Path | str = "config/instruments/symbol_master.json",
        *,
        archive_path: Path | str | None = None,
    ) -> ICICISymbolImportReport:
        """Create or refresh ``symbol_master.json`` from ICICI data."""
        archive_bytes, source = self._load_archive(archive_path)
        imported_symbols, raw_rows, skipped_rows = self.parse_archive_bytes(archive_bytes)
        master_path = Path(master_file)

        existing_master = SymbolMaster(master_path)
        existing_by_isin = {symbol.isin: symbol for symbol in existing_master.all_symbols()}

        merged_symbols: dict[str, Symbol] = {}
        merged_count = 0
        for imported in imported_symbols:
            existing = existing_by_isin.pop(imported.isin, None)
            if existing is not None:
                merged_count += 1
            merged_symbols[imported.isin] = _merge_symbol(existing, imported)

        preserved_existing_symbols = len(existing_by_isin)
        merged_symbols.update(existing_by_isin)
        _write_symbol_master(master_path, merged_symbols.values())

        report = ICICISymbolImportReport(
            source=source,
            raw_rows=raw_rows,
            imported_symbols=len(imported_symbols),
            skipped_rows=skipped_rows,
            merged_symbols=merged_count,
            preserved_existing_symbols=preserved_existing_symbols,
            output_path=master_path,
        )
        logger.info(
            "Bootstrapped %s symbols from %s into %s",
            report.imported_symbols,
            report.source,
            report.output_path,
        )
        return report

    def parse_archive_bytes(
        self,
        archive_bytes: bytes,
    ) -> tuple[list[Symbol], int, int]:
        """Parse NSE equity rows from an ICICI SecurityMaster archive."""
        try:
            archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
        except zipfile.BadZipFile as exc:
            raise DataError("ICICI security master archive is not a valid ZIP file") from exc

        with archive:
            try:
                member = archive.open(_NSE_SCRIP_MASTER_FILENAME)
            except KeyError as exc:
                raise DataError(
                    f"Archive does not contain required file {_NSE_SCRIP_MASTER_FILENAME!r}"
                ) from exc

            with member, io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as text_stream:
                reader = csv.DictReader(text_stream, skipinitialspace=True)
                symbols_by_isin: dict[str, Symbol] = {}
                raw_rows = 0
                for row in reader:
                    raw_rows += 1
                    parsed = _parse_symbol_row(row)
                    if parsed is None:
                        continue
                    symbols_by_isin[parsed.isin] = parsed

        symbols = sorted(symbols_by_isin.values(), key=lambda symbol: symbol.nse_symbol)
        skipped_rows = raw_rows - len(symbols)
        return symbols, raw_rows, skipped_rows

    def _load_archive(
        self,
        archive_path: Path | str | None,
    ) -> tuple[bytes, str]:
        return load_icici_security_master_archive(
            url=self._url,
            timeout_s=self._timeout_s,
            archive_path=archive_path,
        )


def load_icici_equity_code_maps(
    *,
    url: str = DEFAULT_ICICI_SECURITY_MASTER_URL,
    timeout_s: float = 30.0,
    archive_path: Path | str | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Load ICICI equity short-code mappings keyed by canonical NSE symbol."""

    archive_key = str(Path(archive_path).expanduser()) if archive_path is not None else None
    broker_by_symbol, symbol_by_broker = _cached_icici_equity_code_maps(
        url=url,
        timeout_s=timeout_s,
        archive_path=archive_key,
    )
    return dict(broker_by_symbol), dict(symbol_by_broker)


def resolve_icici_equity_broker_code(
    symbol: str,
    *,
    url: str = DEFAULT_ICICI_SECURITY_MASTER_URL,
    timeout_s: float = 30.0,
    archive_path: Path | str | None = None,
) -> str:
    """Resolve a canonical NSE symbol into ICICI's short broker code."""

    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        return normalized_symbol

    broker_by_symbol, _ = load_icici_equity_code_maps(
        url=url,
        timeout_s=timeout_s,
        archive_path=archive_path,
    )
    return broker_by_symbol.get(normalized_symbol, normalized_symbol)


def resolve_icici_equity_symbol(
    broker_code: str,
    *,
    url: str = DEFAULT_ICICI_SECURITY_MASTER_URL,
    timeout_s: float = 30.0,
    archive_path: Path | str | None = None,
) -> str:
    """Resolve an ICICI short broker code back into a canonical NSE symbol."""

    normalized_code = broker_code.strip().upper()
    if not normalized_code:
        return normalized_code

    _, symbol_by_broker = load_icici_equity_code_maps(
        url=url,
        timeout_s=timeout_s,
        archive_path=archive_path,
    )
    return symbol_by_broker.get(normalized_code, normalized_code)


def _parse_symbol_row(row: dict[str, str | None]) -> Symbol | None:
    series = _clean_field(row, "Series")
    if series not in _SUPPORTED_EQUITY_SERIES:
        return None

    isin = _clean_field(row, "ISINCode").upper()
    nse_symbol = _clean_field(row, "ExchangeCode").upper()
    if not isin or not nse_symbol:
        return None

    return Symbol(
        nse_symbol=nse_symbol,
        isin=isin,
        name=_clean_field(row, "CompanyName") or nse_symbol,
        sector="",
        listing_date=_parse_optional_date(_clean_field(row, "DateOfListing")),
        delisting_date=_parse_optional_date(_clean_field(row, "DateOfDeListing")),
    )


def _clean_field(row: dict[str, str | None], field: str) -> str:
    value = row.get(field)
    return value.strip() if value is not None else ""


def _parse_optional_date(value: str) -> date | None:
    if not value:
        return None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    raise DataError(f"Unsupported ICICI security master date format: {value!r}")


def _merge_symbol(existing: Symbol | None, imported: Symbol) -> Symbol:
    if existing is None:
        return imported

    previous_symbols = list(existing.previous_symbols)
    if existing.nse_symbol != imported.nse_symbol:
        previous_symbols.insert(0, existing.nse_symbol)

    return Symbol(
        nse_symbol=imported.nse_symbol,
        isin=imported.isin,
        name=imported.name or existing.name,
        sector=existing.sector or imported.sector,
        listing_date=imported.listing_date or existing.listing_date,
        delisting_date=imported.delisting_date or existing.delisting_date,
        previous_symbols=_ordered_unique(
            symbol
            for symbol in [*previous_symbols, *imported.previous_symbols]
            if symbol and symbol != imported.nse_symbol
        ),
    )


def _ordered_unique(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return tuple(ordered)


@lru_cache(maxsize=8)
def _cached_icici_equity_code_maps(
    *,
    url: str,
    timeout_s: float,
    archive_path: str | None,
) -> tuple[dict[str, str], dict[str, str]]:
    archive_bytes, _ = load_icici_security_master_archive(
        url=url,
        timeout_s=timeout_s,
        archive_path=archive_path,
    )
    return _parse_icici_equity_code_maps(archive_bytes)


def _parse_icici_equity_code_maps(archive_bytes: bytes) -> tuple[dict[str, str], dict[str, str]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise DataError("ICICI security master archive is not a valid ZIP file") from exc

    broker_by_symbol: dict[str, str] = {}
    symbol_by_broker: dict[str, str] = {}
    with archive:
        try:
            member = archive.open(_NSE_SCRIP_MASTER_FILENAME)
        except KeyError as exc:
            raise DataError(
                f"Archive does not contain required file {_NSE_SCRIP_MASTER_FILENAME!r}"
            ) from exc

        with member, io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as text_stream:
            reader = csv.DictReader(text_stream, skipinitialspace=True)
            for row in reader:
                series = _clean_field(row, "Series")
                if series not in _SUPPORTED_EQUITY_SERIES:
                    continue

                broker_code = _clean_field(row, "ShortName").upper()
                symbol = _clean_field(row, "ExchangeCode").upper()
                if not broker_code or not symbol:
                    continue

                broker_by_symbol.setdefault(symbol, broker_code)
                symbol_by_broker.setdefault(broker_code, symbol)

    return broker_by_symbol, symbol_by_broker


def _write_symbol_master(master_file: Path, symbols: Iterable[Symbol]) -> None:
    master_file.parent.mkdir(parents=True, exist_ok=True)
    data: list[dict[str, Any]] = []

    for symbol in sorted(symbols, key=lambda item: item.nse_symbol):
        entry: dict[str, Any] = {
            "nse_symbol": symbol.nse_symbol,
            "isin": symbol.isin,
            "name": symbol.name,
            "sector": symbol.sector,
        }
        if symbol.listing_date is not None:
            entry["listing_date"] = symbol.listing_date.isoformat()
        if symbol.delisting_date is not None:
            entry["delisting_date"] = symbol.delisting_date.isoformat()
        if symbol.previous_symbols:
            entry["previous_symbols"] = list(symbol.previous_symbols)
        data.append(entry)

    master_file.write_text(json.dumps(data, indent=2) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for symbol-master bootstrapping."""
    parser = argparse.ArgumentParser(
        description="Bootstrap Light's symbol master from ICICI SecurityMaster.zip",
    )
    parser.add_argument(
        "--archive-path",
        type=Path,
        help="Use an existing SecurityMaster.zip file instead of downloading from ICICI",
    )
    parser.add_argument(
        "--master-file",
        type=Path,
        default=Path("config/instruments/symbol_master.json"),
        help="Destination JSON path for the generated symbol master",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_ICICI_SECURITY_MASTER_URL,
        help="ICICI security master URL used when --archive-path is omitted",
    )
    args = parser.parse_args(argv)

    report = ICICISecurityMasterImporter(url=args.url).bootstrap_master(
        master_file=args.master_file,
        archive_path=args.archive_path,
    )

    print(
        "Bootstrapped "
        f"{report.imported_symbols} symbols from {report.source} "
        f"into {report.output_path} "
        f"(merged={report.merged_symbols}, preserved_existing={report.preserved_existing_symbols}, "
        f"skipped={report.skipped_rows})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
