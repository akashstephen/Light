"""DataStore — read-only interface to cleaned market data.

Backed by Parquet files organized as:
    data/clean/ohlcv/equity/{YYYY}.parquet
    data/clean/futures/{underlying}/{YYYY}.parquet
    data/clean/options/{underlying}/{YYYY}/{expiry}.parquet
    data/clean/vix/{YYYY}.parquet

All reads go through DuckDB for efficient columnar queries.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

from light.core.errors import DataNotFoundError

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

logger = logging.getLogger(__name__)


class DataStore:
    """Read-only interface to cleaned market data.

    Implements DataStoreProtocol. Backed by Parquet + DuckDB.
    """

    def __init__(self, data_dir: Path | str = "data/clean") -> None:
        self.data_dir = Path(data_dir)
        self._conn = duckdb.connect(":memory:")
        self._registered_views: set[str] = set()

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

        parquet_files = self._find_parquet_files(
            ohlcv_dir, start_date.year, end_date.year
        )
        if not parquet_files:
            msg = (
                f"No parquet files found for years "
                f"{start_date.year}-{end_date.year}"
            )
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
            msg = (
                f"No data found for symbols {symbols} "
                f"between {start_date} and {end_date}"
            )
            raise DataNotFoundError(msg)

        if not adjusted and "adjusted_close" in result.columns:
            result = result.drop(columns=["adjusted_close"])

        result["date"] = pd.to_datetime(result["date"]).dt.date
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

        parquet_files = self._find_parquet_files(
            futures_dir, start_date.year, end_date.year
        )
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

    def get_vix(self, start_date: date, end_date: date) -> pd.DataFrame:
        """Retrieve India VIX daily series."""
        import pandas as pd

        vix_dir = self.data_dir / "vix"
        if not vix_dir.exists():
            msg = "VIX data directory not found"
            raise DataNotFoundError(msg)

        parquet_files = self._find_parquet_files(
            vix_dir, start_date.year, end_date.year
        )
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

    def _find_parquet_files(
        self, directory: Path, start_year: int, end_year: int
    ) -> list[Path]:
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

    def _register_parquet_view(
        self, view_name: str, parquet_files: list[Path]
    ) -> None:
        """Register a DuckDB view over parquet files (idempotent)."""
        file_key = f"{view_name}:{','.join(str(f) for f in parquet_files)}"
        if file_key in self._registered_views:
            return

        file_list = ", ".join(f"'{f}'" for f in parquet_files)
        self._conn.execute(
            f"CREATE OR REPLACE VIEW {view_name} AS "
            f"SELECT * FROM read_parquet([{file_list}])"
        )
        self._registered_views.add(file_key)

    @staticmethod
    def _sql_list(values: list[str]) -> str:
        """Convert Python list to SQL IN-clause string."""
        escaped = [v.replace("'", "''") for v in values]
        return ", ".join(f"'{v}'" for v in escaped)
