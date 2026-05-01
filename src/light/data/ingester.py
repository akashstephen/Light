# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""DataIngester — downloads NSE bhavcopies and stores as Parquet.

Pipeline:
    1. Download raw CSV/ZIP from NSE website
    2. Parse into standardized schema
    3. Write to data/raw/{date}.csv (audit trail)
    4. Clean and write to data/clean/ohlcv/equity/{YYYY}.parquet
    5. Run QC checks
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from light.core.constants import is_trading_day
from light.core.errors import DataError
from light.core.types import IngestionResult, QCReport

logger = logging.getLogger(__name__)

# NSE Bhavcopy schema
OHLCV_SCHEMA = pa.schema(
    {  # type: ignore[arg-type]
        "symbol": pa.string(),
        "date": pa.date32(),
        "open": pa.float64(),
        "high": pa.float64(),
        "low": pa.float64(),
        "close": pa.float64(),
        "volume": pa.int64(),
        "adjusted_close": pa.float64(),
    }
)

OPTIONS_CHAIN_SCHEMA = pa.schema(
    {  # type: ignore[arg-type]
        "symbol": pa.string(),
        "underlying": pa.string(),
        "date": pa.date32(),
        "expiry": pa.date32(),
        "strike": pa.float64(),
        "option_type": pa.string(),
        "exchange": pa.string(),
        "lot_size": pa.int64(),
        "contract_key": pa.string(),
        "open": pa.float64(),
        "high": pa.float64(),
        "low": pa.float64(),
        "close": pa.float64(),
        "volume": pa.int64(),
        "open_interest": pa.int64(),
    }
)

# Series to include (EQ = equity, BE = book entry/T-group)
VALID_SERIES = {"EQ", "BE"}


class DataIngester:
    """Downloads and processes NSE bhavcopies into Parquet.

    Implements DataIngesterProtocol.
    """

    def __init__(
        self,
        data_dir: Path | str = "data",
        *,
        downloader: BhavcopyDownloader | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.raw_dir = self.data_dir / "raw"
        self.clean_dir = self.data_dir / "clean"
        self.ohlcv_dir = self.clean_dir / "ohlcv" / "equity"
        self.downloader = downloader or BhavcopyDownloader()

        for d in [self.raw_dir, self.ohlcv_dir]:
            d.mkdir(parents=True, exist_ok=True)

    def ingest_bhavcopy(self, target_date: date) -> IngestionResult:
        """Download and process a single day's bhavcopy.

        Returns IngestionResult with status and record count.
        """
        errors: list[str] = []

        if not is_trading_day(target_date):
            return IngestionResult(
                date=target_date,
                records_ingested=0,
                source="nse_bhavcopy",
                checksum="",
                errors=("Not a trading day",),
            )

        try:
            raw_content = self.downloader.download(target_date)
        except Exception as e:
            logger.exception("Download failed for %s", target_date)
            return IngestionResult(
                date=target_date,
                records_ingested=0,
                source="nse_bhavcopy",
                checksum="",
                errors=(f"Download failed: {e}",),
            )

        # Save raw file
        raw_path = self.raw_dir / f"{target_date.isoformat()}.csv"
        raw_path.write_text(raw_content)
        checksum = hashlib.sha256(raw_content.encode()).hexdigest()

        # Parse CSV
        try:
            records = self._parse_bhavcopy(raw_content, target_date)
        except Exception as e:
            logger.exception("Parse failed for %s", target_date)
            return IngestionResult(
                date=target_date,
                records_ingested=0,
                source="nse_bhavcopy",
                checksum=checksum,
                errors=(f"Parse failed: {e}",),
            )

        if not records:
            return IngestionResult(
                date=target_date,
                records_ingested=0,
                source="nse_bhavcopy",
                checksum=checksum,
                errors=("No valid records in bhavcopy",),
            )

        # Append to yearly parquet
        self._write_to_parquet(records, target_date)

        logger.info("Ingested %d records for %s", len(records), target_date)
        return IngestionResult(
            date=target_date,
            records_ingested=len(records),
            source="nse_bhavcopy",
            checksum=checksum,
            errors=tuple(errors),
        )

    def ingest_date_range(self, start: date, end: date) -> list[IngestionResult]:
        """Ingest all trading days in [start, end] range."""
        results: list[IngestionResult] = []
        current = start

        while current <= end:
            result = self.ingest_bhavcopy(current)
            results.append(result)
            current += timedelta(days=1)

        successes = sum(1 for r in results if r.success)
        logger.info(
            "Ingested %d/%d days from %s to %s",
            successes,
            len(results),
            start,
            end,
        )
        return results

    def run_qc(self, dataset: str = "ohlcv_equity") -> QCReport:
        """Run quality checks on cleaned data.

        Checks:
        1. No duplicate (symbol, date) pairs
        2. No negative or zero prices for trading records
        3. high >= low for all records
        4. high >= open and high >= close
        5. low <= open and low <= close
        6. Volume is non-negative
        """
        import pandas as pd

        checks_passed = 0
        checks_failed = 0
        warnings: list[str] = []
        qc_errors: list[str] = []

        parquet_files = sorted(self.ohlcv_dir.glob("*.parquet"))
        if not parquet_files:
            return QCReport(
                dataset=dataset,
                checks_passed=0,
                checks_failed=1,
                warnings=(),
                errors=("No parquet files found",),
            )

        # Load all data
        dfs = [pd.read_parquet(f) for f in parquet_files]
        df = pd.concat(dfs, ignore_index=True)

        # Check 1: No duplicates
        dupes = df.duplicated(subset=["symbol", "date"], keep=False)
        n_dupes = dupes.sum()
        if n_dupes > 0:
            qc_errors.append(f"Found {n_dupes} duplicate (symbol, date) rows")
            checks_failed += 1
        else:
            checks_passed += 1

        # Check 2: No negative or zero prices
        price_cols = ["open", "high", "low", "close"]
        for col in price_cols:
            neg_count = (df[col] <= 0).sum()
            if neg_count > 0:
                qc_errors.append(f"{neg_count} records with {col} <= 0")
                checks_failed += 1
            else:
                checks_passed += 1

        # Check 3: high >= low
        bad_hl = (df["high"] < df["low"]).sum()
        if bad_hl > 0:
            qc_errors.append(f"{bad_hl} records where high < low")
            checks_failed += 1
        else:
            checks_passed += 1

        # Check 4: high >= open and high >= close
        bad_ho = (df["high"] < df["open"]).sum()
        bad_hc = (df["high"] < df["close"]).sum()
        if bad_ho + bad_hc > 0:
            qc_errors.append(f"{bad_ho + bad_hc} records where high < open or close")
            checks_failed += 1
        else:
            checks_passed += 1

        # Check 5: low <= open and low <= close
        bad_lo = (df["low"] > df["open"]).sum()
        bad_lc = (df["low"] > df["close"]).sum()
        if bad_lo + bad_lc > 0:
            qc_errors.append(f"{bad_lo + bad_lc} records where low > open or close")
            checks_failed += 1
        else:
            checks_passed += 1

        # Check 6: Volume non-negative
        neg_vol = (df["volume"] < 0).sum()
        if neg_vol > 0:
            qc_errors.append(f"{neg_vol} records with negative volume")
            checks_failed += 1
        else:
            checks_passed += 1

        # Warnings for potential issues
        zero_vol = (df["volume"] == 0).sum()
        if zero_vol > 0:
            pct = zero_vol / len(df) * 100
            warnings.append(f"{zero_vol} records ({pct:.1f}%) with zero volume")

        return QCReport(
            dataset=dataset,
            checks_passed=checks_passed,
            checks_failed=checks_failed,
            warnings=tuple(warnings),
            errors=tuple(qc_errors),
        )

    # ── Private methods ──────────────────────────────────────────────────────

    def _parse_bhavcopy(self, content: str, target_date: date) -> list[dict[str, Any]]:
        """Parse NSE bhavcopy CSV into list of record dicts."""
        records: list[dict[str, Any]] = []
        reader = csv.DictReader(io.StringIO(content))

        for row in reader:
            # Strip whitespace from keys and values
            row = {k.strip(): v.strip() if isinstance(v, str) else "" for k, v in row.items() if k}

            # Filter to equity series only
            series = _get_bhavcopy_value(row, "SERIES", "SctySrs", default="")
            if series not in VALID_SERIES:
                continue

            try:
                close_price = _parse_bhavcopy_float(row, "CLOSE", "ClsPric")
                record = {
                    "symbol": _get_bhavcopy_value(row, "SYMBOL", "TckrSymb"),
                    "date": target_date,
                    "open": _parse_bhavcopy_float(row, "OPEN", "OpnPric"),
                    "high": _parse_bhavcopy_float(row, "HIGH", "HghPric"),
                    "low": _parse_bhavcopy_float(row, "LOW", "LwPric"),
                    "close": close_price,
                    "volume": _parse_bhavcopy_int(
                        row,
                        "TOTTRDQTY",
                        "TOTRDQTY",
                        "TtlTradgVol",
                        default="0",
                    ),
                    "adjusted_close": close_price,  # placeholder: pre-adjustment
                }
                records.append(record)
            except (KeyError, ValueError) as e:
                logger.warning("Skipping row in %s bhavcopy: %s", target_date, e)

        return records

    def _write_to_parquet(self, records: list[dict[str, Any]], target_date: date) -> Path:
        """Append records to yearly parquet file.

        If the year file exists, reads it, appends new records
        (deduplicating on symbol+date), and rewrites.
        """
        import pandas as pd

        year = target_date.year
        parquet_path = self.ohlcv_dir / f"{year}.parquet"

        new_df = pd.DataFrame(records)
        new_df["date"] = pd.to_datetime(new_df["date"])

        if parquet_path.exists():
            existing_df = pd.read_parquet(parquet_path)
            # Ensure consistent datetime types for merge
            existing_df["date"] = pd.to_datetime(existing_df["date"])
            combined = pd.concat([existing_df, new_df], ignore_index=True)
            combined = combined.drop_duplicates(subset=["symbol", "date"], keep="last")
        else:
            combined = new_df

        combined["date"] = pd.to_datetime(combined["date"])
        combined = combined.sort_values(["symbol", "date"]).reset_index(drop=True)

        tmp_path = parquet_path.with_suffix(".tmp")
        table = pa.Table.from_pandas(combined, schema=OHLCV_SCHEMA)
        pq.write_table(table, tmp_path, compression="snappy")
        tmp_path.rename(parquet_path)

        logger.debug("Wrote %d records to %s", len(combined), parquet_path)
        return parquet_path


class BhavcopyDownloader:
    """Downloads NSE bhavcopies. Separated for testability.

    In tests, replace with a FakeDownloader that returns
    pre-built CSV content.
    """

    NSE_BHAVCOPY_URL = (
        "https://nsearchives.nseindia.com/content/cm/"
        "BhavCopy_NSE_CM_0_0_0_{date:%Y%m%d}_F_0000.csv.zip"
    )

    def download(self, target_date: date) -> str:
        """Download bhavcopy CSV for a given date.

        Downloads ZIP, extracts CSV, returns content as string.
        Raises DataError on failure.
        """
        import urllib.request

        url = self._build_url(target_date)
        logger.info("Downloading bhavcopy from %s", url)

        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Accept": "application/zip,text/csv,*/*",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                zip_data = resp.read()
        except Exception as e:
            msg = f"Failed to download bhavcopy for {target_date}: {e}"
            raise DataError(msg) from e

        try:
            with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
                csv_names = [n for n in zf.namelist() if n.endswith(".csv")]
                if not csv_names:
                    msg = f"No CSV file in bhavcopy ZIP for {target_date}"
                    raise DataError(msg)
                return zf.read(csv_names[0]).decode("utf-8-sig")
        except zipfile.BadZipFile as e:
            msg = f"Invalid ZIP file for {target_date}: {e}"
            raise DataError(msg) from e

    def _build_url(self, target_date: date) -> str:
        """Build NSE bhavcopy URL for a given date."""
        return self.NSE_BHAVCOPY_URL.format(date=target_date)


def _get_bhavcopy_value(
    row: dict[str, str],
    *field_names: str,
    default: str | None = None,
) -> str:
    """Return the first non-empty bhavcopy field value across schema variants."""
    for field_name in field_names:
        value = row.get(field_name)
        if value is not None and value != "":
            return value
    if default is not None:
        return default
    msg = f"Missing bhavcopy field(s): {', '.join(field_names)}"
    raise KeyError(msg)


def _parse_bhavcopy_float(row: dict[str, str], *field_names: str) -> float:
    """Parse a float field from either the legacy or modern NSE schema."""
    return float(_get_bhavcopy_value(row, *field_names).replace(",", ""))


def _parse_bhavcopy_int(
    row: dict[str, str],
    *field_names: str,
    default: str | None = None,
) -> int:
    """Parse an integer field from either the legacy or modern NSE schema."""
    value = _get_bhavcopy_value(row, *field_names, default=default)
    return int(float(value.replace(",", "")))
