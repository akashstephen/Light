"""Intraday bar data pipeline.

Ingests, stores, and serves 1-min / 5-min bar data for Nifty / BankNifty
universes.  Storage uses the same Parquet-per-year convention as daily
data, partitioned by ``{timeframe}/{YYYY}/{MM}.parquet`` with
(symbol, timestamp) as the composite key.

All timestamps are in IST (``Asia/Kolkata``).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from light.core.constants import MARKET_CLOSE, MARKET_OPEN, is_trading_day

if TYPE_CHECKING:
    from pathlib import Path

    import pandas as pd


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


class Timeframe(Enum):
    """Supported intraday bar intervals."""

    MIN_1 = "1min"
    MIN_5 = "5min"


@dataclass(frozen=True, slots=True)
class IntradayBar:
    """Single intraday OHLCV bar."""

    symbol: str
    timestamp: dt.datetime  # IST-aware
    open: float
    high: float
    low: float
    close: float
    volume: int
    timeframe: Timeframe


@dataclass(frozen=True, slots=True)
class IntradayQCReport:
    """Quality-check result for intraday data."""

    dataset: str
    checks_passed: int
    checks_failed: int
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.checks_failed == 0


@dataclass(frozen=True, slots=True)
class GapInfo:
    """Describes a gap in intraday data."""

    symbol: str
    expected: dt.datetime
    actual: dt.datetime | None
    gap_minutes: float


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

INTRADAY_SCHEMA = pa.schema(
    [  # type: ignore[arg-type]
        pa.field("symbol", pa.string()),
        pa.field("timestamp", pa.timestamp("us", tz="Asia/Kolkata")),
        pa.field("open", pa.float64()),
        pa.field("high", pa.float64()),
        pa.field("low", pa.float64()),
        pa.field("close", pa.float64()),
        pa.field("volume", pa.int64()),
    ]
)


# ---------------------------------------------------------------------------
# Intraday Store
# ---------------------------------------------------------------------------

_SESSION_START = MARKET_OPEN  # 09:15
_SESSION_END = MARKET_CLOSE  # 15:30


def _session_boundaries(
    date: dt.date,
) -> tuple[dt.datetime, dt.datetime]:
    """Return session start/end datetimes for a trading date."""
    start = dt.datetime.combine(date, _SESSION_START)
    end = dt.datetime.combine(date, _SESSION_END)
    return start, end


def _parquet_path(
    root: Path,
    timeframe: Timeframe,
    year: int,
    month: int,
) -> Path:
    return root / "intraday" / timeframe.value / str(year) / f"{month:02d}.parquet"


@dataclass
class IntradayStore:
    """Parquet-backed intraday bar storage.

    Directory layout::

        {root}/intraday/{timeframe}/{YYYY}/{MM}.parquet
    """

    root: Path
    _cache: dict[str, pa.Table] = field(default_factory=dict, repr=False)

    # -- write -----------------------------------------------------------

    def append_bars(self, bars: list[IntradayBar]) -> int:
        """Persist bars to Parquet, deduplicating on (symbol, timestamp).

        Returns number of new records written.
        """
        if not bars:
            return 0

        tf = bars[0].timeframe
        # Group by (year, month)
        groups: dict[tuple[int, int], list[IntradayBar]] = {}
        for b in bars:
            key = (b.timestamp.year, b.timestamp.month)
            groups.setdefault(key, []).append(b)

        total_new = 0
        for (year, month), group in groups.items():
            path = _parquet_path(self.root, tf, year, month)
            new_table = self._bars_to_table(group)

            if path.exists():
                existing = pq.read_table(path, schema=INTRADAY_SCHEMA)
                combined = pa.concat_tables([existing, new_table])
            else:
                combined = new_table

            deduped = self._dedup(combined)
            total_new += len(deduped) - (len(combined) - len(new_table))

            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(deduped, path, compression="snappy")

        self._cache.clear()
        return total_new

    # -- read ------------------------------------------------------------

    def get_bars(
        self,
        symbols: list[str],
        start: dt.datetime,
        end: dt.datetime,
        timeframe: Timeframe = Timeframe.MIN_1,
    ) -> pd.DataFrame:
        """Retrieve bars as a DataFrame sorted by (symbol, timestamp)."""
        import pandas as pd

        # Determine which month files to read
        tables: list[pa.Table] = []
        current = dt.date(start.year, start.month, 1)
        end_date = dt.date(end.year, end.month, 1)
        while current <= end_date:
            path = _parquet_path(self.root, timeframe, current.year, current.month)
            if path.exists():
                tables.append(pq.read_table(path, schema=INTRADAY_SCHEMA))
            # Advance to next month
            if current.month == 12:
                current = dt.date(current.year + 1, 1, 1)
            else:
                current = dt.date(current.year, current.month + 1, 1)

        if not tables:
            return pd.DataFrame(
                columns=["symbol", "timestamp", "open", "high", "low", "close", "volume"]
            )

        table = pa.concat_tables(tables)
        df = table.to_pandas()
        mask = (
            df["symbol"].isin(symbols)
            & (df["timestamp"] >= start)
            & (df["timestamp"] <= end)
        )
        result = df.loc[mask].sort_values(["symbol", "timestamp"]).reset_index(drop=True)
        return result

    # -- QC --------------------------------------------------------------

    def run_qc(
        self,
        symbols: list[str],
        date: dt.date,
        timeframe: Timeframe = Timeframe.MIN_1,
    ) -> IntradayQCReport:
        """Run quality checks on a single day's intraday data."""
        session_start, session_end = _session_boundaries(date)
        df = self.get_bars(symbols, session_start, session_end, timeframe)

        passed = 0
        failed = 0
        warnings: list[str] = []
        errors: list[str] = []

        # 1. Non-empty
        if df.empty:
            errors.append(f"No data for {date}")
            failed += 1
        else:
            passed += 1

        if not df.empty:
            # 2. No duplicates
            dupes = df.duplicated(subset=["symbol", "timestamp"])
            if dupes.any():
                errors.append(f"{dupes.sum()} duplicate bars")
                failed += 1
            else:
                passed += 1

            # 3. Positive prices
            for col in ("open", "high", "low", "close"):
                bad = (df[col] <= 0).sum()
                if bad > 0:
                    errors.append(f"{bad} non-positive {col} values")
                    failed += 1
                else:
                    passed += 1

            # 4. High >= Low
            bad_hl = (df["high"] < df["low"]).sum()
            if bad_hl > 0:
                errors.append(f"{bad_hl} bars with high < low")
                failed += 1
            else:
                passed += 1

            # 5. Non-negative volume
            bad_vol = (df["volume"] < 0).sum()
            if bad_vol > 0:
                errors.append(f"{bad_vol} negative volume bars")
                failed += 1
            else:
                passed += 1

            # 6. Session boundary check
            if not df.empty:
                for sym in df["symbol"].unique():
                    sym_df = df[df["symbol"] == sym]
                    ts_col = sym_df["timestamp"]
                    if hasattr(ts_col.iloc[0], "time"):
                        first_time = ts_col.iloc[0].time()
                        last_time = ts_col.iloc[-1].time()
                        open_time = _SESSION_START.replace(tzinfo=None)
                        close_time = _SESSION_END.replace(tzinfo=None)
                        if first_time < open_time:
                            warnings.append(
                                f"{sym}: bar before market open ({first_time})"
                            )
                        if last_time > close_time:
                            warnings.append(
                                f"{sym}: bar after market close ({last_time})"
                            )
                passed += 1

            # 7. Gap detection
            gaps = self.detect_gaps(symbols, date, timeframe)
            if gaps:
                warnings.append(f"{len(gaps)} gaps detected")
            passed += 1

        dataset = f"intraday-{timeframe.value}-{date.isoformat()}"
        return IntradayQCReport(
            dataset=dataset,
            checks_passed=passed,
            checks_failed=failed,
            warnings=tuple(warnings),
            errors=tuple(errors),
        )

    def detect_gaps(
        self,
        symbols: list[str],
        date: dt.date,
        timeframe: Timeframe = Timeframe.MIN_1,
    ) -> list[GapInfo]:
        """Detect missing bars within a trading session."""
        session_start, session_end = _session_boundaries(date)
        df = self.get_bars(symbols, session_start, session_end, timeframe)

        if df.empty:
            return []

        interval = 1 if timeframe == Timeframe.MIN_1 else 5
        gaps: list[GapInfo] = []

        for sym in df["symbol"].unique():
            sym_df = df[df["symbol"] == sym].sort_values("timestamp")
            timestamps = sym_df["timestamp"].tolist()

            for i in range(1, len(timestamps)):
                expected_delta = dt.timedelta(minutes=interval)
                actual_delta = timestamps[i] - timestamps[i - 1]
                if actual_delta > expected_delta * 1.5:
                    gap_min = actual_delta.total_seconds() / 60.0
                    expected_ts = timestamps[i - 1] + expected_delta
                    gaps.append(
                        GapInfo(
                            symbol=sym,
                            expected=expected_ts,
                            actual=timestamps[i],
                            gap_minutes=gap_min,
                        )
                    )

        return gaps

    # -- bar aggregation -------------------------------------------------

    @staticmethod
    def resample_1min_to_5min(
        bars_1min: list[IntradayBar],
    ) -> list[IntradayBar]:
        """Aggregate 1-min bars into 5-min bars."""
        if not bars_1min:
            return []

        # Group by (symbol, 5-min bucket)
        buckets: dict[tuple[str, dt.datetime], list[IntradayBar]] = {}
        for b in bars_1min:
            bucket_min = (b.timestamp.minute // 5) * 5
            bucket_ts = b.timestamp.replace(minute=bucket_min, second=0, microsecond=0)
            key = (b.symbol, bucket_ts)
            buckets.setdefault(key, []).append(b)

        result: list[IntradayBar] = []
        for (symbol, bucket_ts), group in sorted(buckets.items()):
            sorted_group = sorted(group, key=lambda x: x.timestamp)
            result.append(
                IntradayBar(
                    symbol=symbol,
                    timestamp=bucket_ts,
                    open=sorted_group[0].open,
                    high=max(b.high for b in sorted_group),
                    low=min(b.low for b in sorted_group),
                    close=sorted_group[-1].close,
                    volume=sum(b.volume for b in sorted_group),
                    timeframe=Timeframe.MIN_5,
                )
            )
        return result

    # -- internals -------------------------------------------------------

    @staticmethod
    def _bars_to_table(bars: list[IntradayBar]) -> pa.Table:
        arrays = {
            "symbol": [b.symbol for b in bars],
            "timestamp": [b.timestamp for b in bars],
            "open": [b.open for b in bars],
            "high": [b.high for b in bars],
            "low": [b.low for b in bars],
            "close": [b.close for b in bars],
            "volume": [b.volume for b in bars],
        }
        return pa.table(arrays, schema=INTRADAY_SCHEMA)  # type: ignore[arg-type]

    @staticmethod
    def _dedup(table: pa.Table) -> pa.Table:
        """Remove duplicate (symbol, timestamp) rows, keeping last."""
        df = table.to_pandas()
        df = df.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
        df = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
        return pa.Table.from_pandas(df, schema=INTRADAY_SCHEMA, preserve_index=False)


# ---------------------------------------------------------------------------
# Synthetic data generator (for tests / demo)
# ---------------------------------------------------------------------------


def generate_sample_bars(
    symbol: str,
    date: dt.date,
    timeframe: Timeframe = Timeframe.MIN_1,
    base_price: float = 24500.0,
    seed: int = 42,
) -> list[IntradayBar]:
    """Generate realistic synthetic intraday bars for testing."""
    if not is_trading_day(date):
        return []

    rng = np.random.default_rng(seed)
    interval = 1 if timeframe == Timeframe.MIN_1 else 5

    session_start, session_end = _session_boundaries(date)
    bars: list[IntradayBar] = []
    current = session_start
    price = base_price

    while current < session_end:
        returns = rng.normal(0, 0.001)
        o = price
        h = o * (1 + abs(rng.normal(0, 0.0005)))
        l = o * (1 - abs(rng.normal(0, 0.0005)))  # noqa: E741
        c = o * (1 + returns)
        h = max(h, o, c)
        l = min(l, o, c)  # noqa: E741
        vol = int(rng.integers(1000, 50000))

        bars.append(
            IntradayBar(
                symbol=symbol,
                timestamp=current,
                open=round(o, 2),
                high=round(h, 2),
                low=round(l, 2),
                close=round(c, 2),
                volume=vol,
                timeframe=timeframe,
            )
        )
        price = c
        current += dt.timedelta(minutes=interval)

    return bars
