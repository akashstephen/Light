# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""DataStore — read-only interface to cleaned market data.

Backed by Parquet files organized as:
    data/clean/ohlcv/equity/{YYYY}.parquet
    data/clean/futures/{underlying}/{YYYY}.parquet
    data/clean/options/{underlying_slug}/{YYYY}/{expiry}.parquet
    data/clean/vix/{YYYY}.parquet

All reads go through DuckDB for efficient columnar queries.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

from light.core.errors import DataError, DataNotFoundError, SymbolNotFoundError
from light.core.types import coerce_option_type
from light.data.options_master import options_underlying_dirname
from light.data.symbol_master import (
    DEFAULT_ADJUSTMENT_DIRNAME,
    LEGACY_ADJUSTMENT_DIRNAME,
    SymbolMaster,
)

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

logger = logging.getLogger(__name__)


class DataStore:
    """Read-only interface to cleaned market data.

    Implements DataStoreProtocol. Backed by Parquet + DuckDB.
    """

    def __init__(
        self,
        data_dir: Path | str = "data/clean",
        *,
        symbol_master: SymbolMaster | None = None,
        adjustment_dir: Path | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._conn = duckdb.connect(":memory:")
        self._registered_views: set[str] = set()
        self._symbol_master = symbol_master or self._load_default_symbol_master()
        self._adjustment_dir = self._resolve_adjustment_dir(adjustment_dir)

    def close(self) -> None:
        """Close DuckDB connection."""
        self._conn.close()

    # ── DataStoreProtocol ────────────────────────────────────────────────────

    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        """Retrieve OHLCV data for given symbols and date range.

        Returns DataFrame with columns:
            symbol, date, open, high, low, close, volume, [adjusted_close]
        Sorted by (symbol, date).

        Raises DataNotFoundError if no data found for any requested symbol.
        """
        import pandas as pd

        ohlcv_dir = self.data_dir / "ohlcv" / "equity"
        if not ohlcv_dir.exists():
            msg = f"OHLCV directory not found: {ohlcv_dir}"
            raise DataNotFoundError(msg)

        parquet_files = self._find_parquet_files(ohlcv_dir, start_date.year, end_date.year)
        if not parquet_files:
            msg = f"No parquet files found for years {start_date.year}-{end_date.year}"
            raise DataNotFoundError(msg)

        self._register_parquet_view("ohlcv_equity", parquet_files)

        query = f"""
            SELECT symbol, date, open, high, low, close, volume,
                   adjusted_close
            FROM ohlcv_equity
            WHERE symbol IN ({self._sql_list(symbols)})
              AND date >= '{start_date.isoformat()}'
              AND date <= '{end_date.isoformat()}'
            ORDER BY symbol, date
        """

        result = self._conn.execute(query).fetchdf()

        if result.empty:
            msg = f"No data found for symbols {symbols} between {start_date} and {end_date}"
            raise DataNotFoundError(msg)

        result["date"] = pd.to_datetime(result["date"]).dt.date
        if adjusted:
            return self._apply_adjusted_view(result)

        if "adjusted_close" in result.columns:
            result = result.drop(columns=["adjusted_close"])
        return result

    def available_symbols(self, as_of: date | None = None) -> list[str]:
        """List all NSE symbols available in the data store.

        If as_of is provided, returns symbols that were trading on that date.
        """
        ohlcv_dir = self.data_dir / "ohlcv" / "equity"
        if not ohlcv_dir.exists():
            return []

        parquet_files = list(ohlcv_dir.glob("*.parquet"))
        if not parquet_files:
            return []

        self._register_parquet_view("ohlcv_equity", parquet_files)

        if as_of is not None:
            query = f"""
                SELECT DISTINCT symbol
                FROM ohlcv_equity
                WHERE date = '{as_of.isoformat()}'
                ORDER BY symbol
            """
        else:
            query = """
                SELECT DISTINCT symbol
                FROM ohlcv_equity
                ORDER BY symbol
            """

        result = self._conn.execute(query).fetchdf()
        return result["symbol"].tolist()

    # ── Extended data access ─────────────────────────────────────────────────

    def get_futures_chain(
        self,
        underlying: str,
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """Retrieve futures data for an underlying.

        Returns: date, expiry, symbol, open, high, low, close,
                 volume, open_interest
        """
        futures_dir = self.data_dir / "futures" / underlying.lower()
        if not futures_dir.exists():
            msg = f"Futures data not found for {underlying}"
            raise DataNotFoundError(msg)

        parquet_files = self._find_parquet_files(futures_dir, start_date.year, end_date.year)
        if not parquet_files:
            msg = f"No futures parquet files for {underlying}"
            raise DataNotFoundError(msg)

        view_name = f"futures_{underlying.lower()}"
        self._register_parquet_view(view_name, parquet_files)

        query = f"""
            SELECT *
            FROM {view_name}
            WHERE date >= '{start_date.isoformat()}'
              AND date <= '{end_date.isoformat()}'
            ORDER BY date, expiry
        """

        return self._conn.execute(query).fetchdf()

    def get_options_chain(
        self,
        underlying: str,
        start_date: date,
        end_date: date,
        *,
        expiry: date | None = None,
        option_type: str | None = None,
    ) -> pd.DataFrame:
        """Retrieve options-chain data for an underlying."""
        import pandas as pd

        underlying_dir = self.data_dir / "options" / options_underlying_dirname(underlying)
        if not underlying_dir.exists():
            msg = f"Options data not found for {underlying}"
            raise DataNotFoundError(msg)

        parquet_files = self._find_options_parquet_files(
            underlying_dir,
            start_date,
            end_date,
            expiry=expiry,
        )
        if not parquet_files:
            msg = f"No options parquet files found for {underlying}"
            raise DataNotFoundError(msg)

        view_name = f"options_{options_underlying_dirname(underlying)}"
        self._register_parquet_view(view_name, parquet_files)

        filters = [
            f"date >= '{start_date.isoformat()}'",
            f"date <= '{end_date.isoformat()}'",
        ]
        if expiry is not None:
            filters.append(f"expiry = '{expiry.isoformat()}'")
        normalized_option_type = coerce_option_type(option_type)
        if normalized_option_type is not None:
            filters.append(f"UPPER(option_type) = '{normalized_option_type.value}'")

        query = f"""
            SELECT *
            FROM {view_name}
            WHERE {" AND ".join(filters)}
            ORDER BY date, expiry, strike, option_type
        """
        result = self._conn.execute(query).fetchdf()

        if result.empty:
            msg = f"No options data found for {underlying} between {start_date} and {end_date}"
            raise DataNotFoundError(msg)

        self._validate_options_frame(result, underlying=underlying)
        result["date"] = pd.to_datetime(result["date"]).dt.date
        result["expiry"] = pd.to_datetime(result["expiry"]).dt.date
        result["option_type"] = result["option_type"].astype(str).str.upper()
        return result

    def list_options_expiries(
        self,
        underlying: str,
        start_date: date,
        end_date: date,
    ) -> list[date]:
        """List all expiries with stored options data for an underlying."""
        import pandas as pd

        underlying_dir = self.data_dir / "options" / options_underlying_dirname(underlying)
        if not underlying_dir.exists():
            return []

        parquet_files = self._find_options_parquet_files(
            underlying_dir,
            start_date,
            end_date,
        )
        if not parquet_files:
            return []

        view_name = f"options_{options_underlying_dirname(underlying)}"
        self._register_parquet_view(view_name, parquet_files)
        result = self._conn.execute(
            f"""
                SELECT DISTINCT expiry
                FROM {view_name}
                WHERE date >= '{start_date.isoformat()}'
                  AND date <= '{end_date.isoformat()}'
                ORDER BY expiry
            """
        ).fetchdf()
        if result.empty:
            return []
        expiries = pd.to_datetime(result["expiry"]).dt.date
        return expiries.tolist()

    def get_vix(self, start_date: date, end_date: date) -> pd.DataFrame:
        """Retrieve India VIX daily series."""
        import pandas as pd

        vix_dir = self.data_dir / "vix"
        if not vix_dir.exists():
            msg = "VIX data directory not found"
            raise DataNotFoundError(msg)

        parquet_files = self._find_parquet_files(vix_dir, start_date.year, end_date.year)
        if not parquet_files:
            msg = "No VIX parquet files found"
            raise DataNotFoundError(msg)

        self._register_parquet_view("vix", parquet_files)

        query = f"""
            SELECT date, close as vix_close
            FROM vix
            WHERE date >= '{start_date.isoformat()}'
              AND date <= '{end_date.isoformat()}'
            ORDER BY date
        """

        result = self._conn.execute(query).fetchdf()
        result["date"] = pd.to_datetime(result["date"]).dt.date
        return result

    # ── Private helpers ──────────────────────────────────────────────────────

    def _find_parquet_files(self, directory: Path, start_year: int, end_year: int) -> list[Path]:
        """Find parquet files for a range of years.

        Looks for files named {YYYY}.parquet. If none match the year
        pattern, falls back to all .parquet files in the directory.
        """
        year_files = []
        for year in range(start_year, end_year + 1):
            f = directory / f"{year}.parquet"
            if f.exists():
                year_files.append(f)

        if year_files:
            return year_files

        # Fallback: use all parquet files
        return sorted(directory.glob("*.parquet"))

    def _find_options_parquet_files(
        self,
        underlying_dir: Path,
        start_date: date,
        end_date: date,
        *,
        expiry: date | None = None,
    ) -> list[Path]:
        """Find per-expiry options parquet files for a date range."""
        if expiry is not None:
            expiry_file = underlying_dir / str(expiry.year) / f"{expiry.isoformat()}.parquet"
            return [expiry_file] if expiry_file.exists() else []

        parquet_files: list[Path] = []
        for year in range(start_date.year, end_date.year + 1):
            year_dir = underlying_dir / str(year)
            if year_dir.exists():
                parquet_files.extend(sorted(year_dir.glob("*.parquet")))

        if parquet_files:
            return parquet_files

        return sorted(underlying_dir.rglob("*.parquet"))

    def _register_parquet_view(self, view_name: str, parquet_files: list[Path]) -> None:
        """Register a DuckDB view over parquet files (idempotent)."""
        file_key = f"{view_name}:{','.join(str(f) for f in parquet_files)}"
        if file_key in self._registered_views:
            return

        file_list = ", ".join(f"'{f}'" for f in parquet_files)
        self._conn.execute(
            f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet([{file_list}])"
        )
        self._registered_views.add(file_key)

    def _validate_options_frame(
        self,
        frame: pd.DataFrame,
        *,
        underlying: str,
    ) -> None:
        """Validate the minimum canonical schema for options-chain reads."""
        required_columns = {
            "symbol",
            "date",
            "expiry",
            "strike",
            "option_type",
            "exchange",
            "lot_size",
            "open",
            "high",
            "low",
            "close",
            "volume",
        }
        missing_columns = required_columns - set(frame.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise DataError(f"Options data for {underlying} is missing required columns: {missing}")

        duplicate_mask = frame.duplicated(
            subset=["date", "expiry", "strike", "option_type"],
            keep=False,
        )
        duplicate_count = int(duplicate_mask.sum())
        if duplicate_count > 0:
            raise DataError(
                "Options data for "
                f"{underlying} contains {duplicate_count} "
                "duplicate contract/date rows"
            )

        if (frame["strike"] <= 0).any():
            raise DataError(f"Options data for {underlying} contains non-positive strikes")
        if (frame["lot_size"] <= 0).any():
            raise DataError(f"Options data for {underlying} contains non-positive lot sizes")
        if (frame["expiry"] < frame["date"]).any():
            raise DataError(f"Options data for {underlying} contains rows after contract expiry")

    @staticmethod
    def _sql_list(values: list[str]) -> str:
        """Convert Python list to SQL IN-clause string."""
        escaped = [v.replace("'", "''") for v in values]
        return ", ".join(f"'{v}'" for v in escaped)

    def _apply_adjusted_view(self, raw: pd.DataFrame) -> pd.DataFrame:
        """Apply factor-backed adjustments when symbol metadata is configured."""
        import pandas as pd

        if raw.empty:
            return raw

        result = raw.copy()
        if "adjusted_close" not in result.columns:
            result["adjusted_close"] = result["close"]

        if self._symbol_master is None or self._adjustment_dir is None:
            result["adjusted_close"] = result["close"]
            return result

        adjusted_frames: list[pd.DataFrame] = []
        for raw_symbol, group in result.groupby("symbol", sort=False):
            symbol = str(raw_symbol)
            try:
                factors = self._symbol_master.get_adjustment_factors(
                    symbol,
                    adjustment_dir=self._adjustment_dir,
                )
            except SymbolNotFoundError:
                fallback = group.copy()
                fallback["adjusted_close"] = fallback["close"]
                adjusted_frames.append(fallback)
                continue

            if factors.empty:
                fallback = group.copy()
                fallback["adjusted_close"] = fallback["close"]
                adjusted_frames.append(fallback)
                continue

            adjusted_frames.append(SymbolMaster._apply_adjustments(group, factors))

        combined = pd.concat(adjusted_frames, ignore_index=True)
        combined["date"] = pd.to_datetime(combined["date"]).dt.date
        return combined.sort_values(["symbol", "date"]).reset_index(drop=True)

    def _load_default_symbol_master(self) -> SymbolMaster | None:
        """Load the repo symbol master when available."""
        master = SymbolMaster()
        return master if master.all_symbols() else None

    def _resolve_adjustment_dir(
        self,
        adjustment_dir: Path | str | None,
    ) -> Path | None:
        """Find the canonical or legacy adjustment-factor directory."""
        if adjustment_dir is not None:
            return Path(adjustment_dir)

        for name in (DEFAULT_ADJUSTMENT_DIRNAME, LEGACY_ADJUSTMENT_DIRNAME):
            candidate = self.data_dir / name
            if candidate.exists():
                return candidate
        return None
