# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Intraday bar data pipeline.

Ingests, stores, and serves 1-min / 5-min bar data for cash instruments and
contract-aware Nifty weekly options. Storage uses the same Parquet-per-year
convention as daily data, partitioned by ``{timeframe}/{YYYY}/{MM}.parquet``.

All timestamps are in IST (``Asia/Kolkata``).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from light.core.constants import (
    IST,
    MARKET_CLOSE,
    MARKET_OPEN,
    get_nifty_weekly_expiry,
    is_trading_day,
)
from light.core.types import (
    Exchange,
    OptionContract,
    OptionType,
    coerce_date,
    coerce_exchange,
    coerce_option_type,
    make_instrument_key,
)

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
    """Single intraday OHLCV bar.

    For options, ``symbol`` should remain the canonical underlying (for example
    ``"NIFTY"``) while contract identity lives in the option metadata fields.
    """

    symbol: str
    timestamp: dt.datetime  # IST-aware
    open: float
    high: float
    low: float
    close: float
    volume: int
    timeframe: Timeframe
    underlying: str | None = None
    expiry: dt.date | None = None
    strike: float | None = None
    option_type: OptionType | None = None
    exchange: Exchange | None = None
    lot_size: int = 1

    def __post_init__(self) -> None:
        has_option_metadata = any(
            value is not None
            for value in (self.expiry, self.strike, self.option_type, self.underlying)
        )
        if self.option_type is None:
            if self.expiry is not None or self.strike is not None:
                msg = "Option intraday bars require option_type, expiry, and strike metadata"
                raise ValueError(msg)
            if self.lot_size <= 0:
                raise ValueError(f"IntradayBar lot_size must be positive, got {self.lot_size}")
            return

        if self.expiry is None or self.strike is None:
            msg = "Option intraday bars require option_type, expiry, and strike metadata"
            raise ValueError(msg)
        if self.lot_size <= 0:
            raise ValueError(f"IntradayBar lot_size must be positive, got {self.lot_size}")
        if self.underlying is None:
            object.__setattr__(self, "underlying", self.symbol)
        if self.exchange is None:
            object.__setattr__(self, "exchange", Exchange.NFO)
        if not has_option_metadata:
            object.__setattr__(self, "lot_size", 1)

    @property
    def option_contract(self) -> OptionContract | None:
        option_type = coerce_option_type(self.option_type)
        if option_type is None or self.expiry is None or self.strike is None:
            return None
        return OptionContract(
            underlying=self.underlying or self.symbol,
            expiry=self.expiry,
            strike=self.strike,
            option_type=option_type,
            exchange=self.exchange or Exchange.NFO,
            lot_size=self.lot_size,
        )

    @property
    def contract_key(self) -> str | None:
        contract = self.option_contract
        return None if contract is None else contract.contract_key

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)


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
    instrument_key: str
    expected: dt.datetime
    actual: dt.datetime | None
    gap_minutes: float


@dataclass(frozen=True, slots=True)
class IntradaySessionWindow:
    """Trading and square-off boundaries for an intraday session."""

    trade_date: dt.date
    session_start: dt.datetime
    session_end: dt.datetime
    tradable_end: dt.datetime
    is_expiry_session: bool = False


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


_INTRADAY_COLUMNS = [
    "symbol",
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "underlying",
    "expiry",
    "strike",
    "option_type",
    "exchange",
    "lot_size",
    "contract_key",
]
OPTIONS_INTRADAY_SQUARE_OFF = dt.time(15, 20, tzinfo=IST)

INTRADAY_SCHEMA = pa.schema(
    [  # type: ignore[arg-type]
        pa.field("symbol", pa.string()),
        pa.field("timestamp", pa.timestamp("us", tz="Asia/Kolkata")),
        pa.field("open", pa.float64()),
        pa.field("high", pa.float64()),
        pa.field("low", pa.float64()),
        pa.field("close", pa.float64()),
        pa.field("volume", pa.int64()),
        pa.field("underlying", pa.string()),
        pa.field("expiry", pa.date32()),
        pa.field("strike", pa.float64()),
        pa.field("option_type", pa.string()),
        pa.field("exchange", pa.string()),
        pa.field("lot_size", pa.int64()),
        pa.field("contract_key", pa.string()),
    ]
)


# ---------------------------------------------------------------------------
# Intraday Store
# ---------------------------------------------------------------------------


_SESSION_START = MARKET_OPEN  # 09:15
_SESSION_END = MARKET_CLOSE  # 15:30


def _is_missing_value(value: object) -> bool:
    if value is None:
        return True
    try:
        import pandas as pd

        return bool(pd.isna(cast("Any", value)))
    except TypeError:
        return False


def _as_ist_datetime(value: object) -> dt.datetime:
    import pandas as pd

    timestamp = (
        value
        if isinstance(value, dt.datetime)
        else pd.Timestamp(cast("Any", value)).to_pydatetime()
    )
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=IST)
    return timestamp.astimezone(IST)


def _session_boundaries(
    date: dt.date,
) -> tuple[dt.datetime, dt.datetime]:
    """Return session start/end datetimes for a trading date."""
    start = dt.datetime.combine(date, _SESSION_START)
    end = dt.datetime.combine(date, _SESSION_END)
    return start, end


def get_intraday_session_window(
    trade_date: dt.date,
    option_contract: OptionContract | None = None,
) -> IntradaySessionWindow:
    """Return the tradable window for a session.

    Cash instruments trade through the full market close. Option bars remain
    queryable until 15:30, but the tradable session ends at 15:20 to provide a
    conservative forced square-off buffer for intraday positions.
    """
    session_start, session_end = _session_boundaries(trade_date)
    tradable_end = session_end
    is_expiry_session = False
    if option_contract is not None:
        tradable_end = min(
            session_end,
            dt.datetime.combine(trade_date, OPTIONS_INTRADAY_SQUARE_OFF),
        )
        is_expiry_session = option_contract.expiry == trade_date
    return IntradaySessionWindow(
        trade_date=trade_date,
        session_start=session_start,
        session_end=session_end,
        tradable_end=tradable_end,
        is_expiry_session=is_expiry_session,
    )


def _row_option_contract(row: pd.Series) -> OptionContract | None:
    option_type = coerce_option_type(
        None if _is_missing_value(row.get("option_type")) else row.get("option_type")
    )
    if option_type is None:
        return None

    expiry = coerce_date(None if _is_missing_value(row.get("expiry")) else row.get("expiry"))
    raw_strike = row.get("strike")
    if expiry is None or _is_missing_value(raw_strike):
        msg = "Option intraday rows require expiry and strike metadata"
        raise ValueError(msg)

    exchange = (
        coerce_exchange(None if _is_missing_value(row.get("exchange")) else row.get("exchange"))
        or Exchange.NFO
    )
    raw_lot_size = row.get("lot_size")
    lot_size = 1 if _is_missing_value(raw_lot_size) else int(float(cast("Any", raw_lot_size)))
    underlying = row.get("underlying")
    return OptionContract(
        underlying=str(row["symbol"]) if _is_missing_value(underlying) else str(underlying),
        expiry=expiry,
        strike=float(cast("Any", raw_strike)),
        option_type=option_type,
        exchange=exchange,
        lot_size=lot_size,
    )


def _option_contract_key_from_row(row: pd.Series) -> str | None:
    existing = row.get("contract_key")
    if not _is_missing_value(existing):
        text = str(existing).strip()
        if text:
            return text
    contract = _row_option_contract(row)
    return None if contract is None else contract.contract_key


def _normalize_option_type_value(value: object) -> str | None:
    if _is_missing_value(value):
        return None
    option_type = coerce_option_type(cast("Any", value))
    return None if option_type is None else option_type.value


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
        """Persist bars to Parquet, deduplicating on instrument identity + timestamp.

        Returns number of new records written.
        """
        if not bars:
            return 0

        tf = bars[0].timeframe
        groups: dict[tuple[int, int], list[IntradayBar]] = {}
        for bar in bars:
            key = (bar.timestamp.year, bar.timestamp.month)
            groups.setdefault(key, []).append(bar)

        total_new = 0
        for (year, month), group in groups.items():
            path = _parquet_path(self.root, tf, year, month)
            new_table = self._bars_to_table(group)

            if path.exists():
                existing = self._read_table(path)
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
        """Retrieve bars as a DataFrame sorted by instrument and timestamp."""
        df = self._load_frame(start, end, timeframe)
        if df.empty:
            return df

        mask = (
            df["symbol"].isin(symbols)
            & (df["timestamp"] >= start)
            & (df["timestamp"] <= end)
        )
        result = df.loc[mask].copy()
        return self._sort_frame(result)

    def get_option_bars(
        self,
        contracts: list[OptionContract],
        start: dt.datetime,
        end: dt.datetime,
        timeframe: Timeframe = Timeframe.MIN_1,
        *,
        tradable_only: bool = True,
    ) -> pd.DataFrame:
        """Retrieve intraday bars for specific option contracts."""
        if not contracts:
            return self._empty_frame()

        df = self._load_frame(start, end, timeframe)
        if df.empty:
            return df

        contract_keys = {contract.contract_key for contract in contracts}
        mask = (
            df["contract_key"].isin(contract_keys)
            & (df["timestamp"] >= start)
            & (df["timestamp"] <= end)
        )
        result = df.loc[mask].copy()
        if tradable_only:
            result = self._filter_tradable_option_rows(result)
        return self._sort_frame(result)

    def get_nifty_weekly_option_bars(
        self,
        trade_date: dt.date,
        strike: float,
        option_type: OptionType,
        timeframe: Timeframe = Timeframe.MIN_1,
        *,
        start: dt.datetime | None = None,
        end: dt.datetime | None = None,
        tradable_only: bool = True,
    ) -> pd.DataFrame:
        """Retrieve bars for the current Nifty weekly-expiry contract."""
        contract = OptionContract(
            underlying="NIFTY",
            expiry=get_nifty_weekly_expiry(trade_date),
            strike=strike,
            option_type=option_type,
            exchange=Exchange.NFO,
        )
        session = get_intraday_session_window(trade_date, option_contract=contract)
        return self.get_option_bars(
            [contract],
            start=session.session_start if start is None else start,
            end=session.session_end if end is None else end,
            timeframe=timeframe,
            tradable_only=tradable_only,
        )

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

        if df.empty:
            errors.append(f"No data for {date}")
            failed += 1
        else:
            passed += 1

        if not df.empty:
            instrument_df = df.copy()
            instrument_df["_instrument_key"] = self._instrument_keys(instrument_df)

            dupes = instrument_df.duplicated(subset=["_instrument_key", "timestamp"])
            if dupes.any():
                errors.append(f"{dupes.sum()} duplicate bars")
                failed += 1
            else:
                passed += 1

            for col in ("open", "high", "low", "close"):
                bad = int((instrument_df[col] <= 0).sum())
                if bad > 0:
                    errors.append(f"{bad} non-positive {col} values")
                    failed += 1
                else:
                    passed += 1

            bad_hl = int((instrument_df["high"] < instrument_df["low"]).sum())
            if bad_hl > 0:
                errors.append(f"{bad_hl} bars with high < low")
                failed += 1
            else:
                passed += 1

            bad_vol = int((instrument_df["volume"] < 0).sum())
            if bad_vol > 0:
                errors.append(f"{bad_vol} negative volume bars")
                failed += 1
            else:
                passed += 1

            for instrument_key, group in instrument_df.groupby("_instrument_key", sort=False):
                ordered = group.sort_values("timestamp")
                ts_col = ordered["timestamp"]
                first_time = ts_col.iloc[0].time()
                last_time = ts_col.iloc[-1].time()
                option_contract = _row_option_contract(ordered.iloc[0])
                session = get_intraday_session_window(date, option_contract=option_contract)
                open_time = session.session_start.time().replace(tzinfo=None)
                boundary_time = (
                    session.tradable_end.time().replace(tzinfo=None)
                    if option_contract is not None
                    else session.session_end.time().replace(tzinfo=None)
                )
                if first_time < open_time:
                    warnings.append(
                        f"{instrument_key}: bar before market open ({first_time})"
                    )
                if last_time > boundary_time:
                    label = "options square-off" if option_contract is not None else "market close"
                    warnings.append(
                        f"{instrument_key}: bar after {label} ({last_time})"
                    )
            passed += 1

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
        instrument_df = df.copy()
        instrument_df["_instrument_key"] = self._instrument_keys(instrument_df)

        for instrument_key, group in instrument_df.groupby("_instrument_key", sort=False):
            ordered = group.sort_values("timestamp")
            timestamps = ordered["timestamp"].tolist()
            symbol = str(ordered["symbol"].iloc[0])

            for i in range(1, len(timestamps)):
                expected_delta = dt.timedelta(minutes=interval)
                actual_delta = timestamps[i] - timestamps[i - 1]
                if actual_delta > expected_delta * 1.5:
                    gap_min = actual_delta.total_seconds() / 60.0
                    expected_ts = timestamps[i - 1] + expected_delta
                    gaps.append(
                        GapInfo(
                            symbol=symbol,
                            instrument_key=str(instrument_key),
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

        buckets: dict[tuple[str, dt.datetime], list[IntradayBar]] = {}
        for bar in bars_1min:
            bucket_min = (bar.timestamp.minute // 5) * 5
            bucket_ts = bar.timestamp.replace(minute=bucket_min, second=0, microsecond=0)
            key = (bar.instrument_key, bucket_ts)
            buckets.setdefault(key, []).append(bar)

        result: list[IntradayBar] = []
        for (_, bucket_ts), group in sorted(buckets.items()):
            sorted_group = sorted(group, key=lambda item: item.timestamp)
            first = sorted_group[0]
            result.append(
                IntradayBar(
                    symbol=first.symbol,
                    timestamp=bucket_ts,
                    open=first.open,
                    high=max(bar.high for bar in sorted_group),
                    low=min(bar.low for bar in sorted_group),
                    close=sorted_group[-1].close,
                    volume=sum(bar.volume for bar in sorted_group),
                    timeframe=Timeframe.MIN_5,
                    underlying=first.underlying,
                    expiry=first.expiry,
                    strike=first.strike,
                    option_type=first.option_type,
                    exchange=first.exchange,
                    lot_size=first.lot_size,
                )
            )
        return result

    # -- internals -------------------------------------------------------

    def _load_frame(
        self,
        start: dt.datetime,
        end: dt.datetime,
        timeframe: Timeframe,
    ) -> pd.DataFrame:
        tables: list[pa.Table] = []
        current = dt.date(start.year, start.month, 1)
        end_date = dt.date(end.year, end.month, 1)
        while current <= end_date:
            path = _parquet_path(self.root, timeframe, current.year, current.month)
            if path.exists():
                tables.append(self._read_table(path))
            if current.month == 12:
                current = dt.date(current.year + 1, 1, 1)
            else:
                current = dt.date(current.year, current.month + 1, 1)

        if not tables:
            return self._empty_frame()

        frame = pa.concat_tables(tables).to_pandas()
        return self._normalize_frame(frame)

    @staticmethod
    def _empty_frame() -> pd.DataFrame:
        import pandas as pd

        return pd.DataFrame(columns=_INTRADAY_COLUMNS)

    @staticmethod
    def _bars_to_table(bars: list[IntradayBar]) -> pa.Table:
        arrays = {
            "symbol": [bar.symbol for bar in bars],
            "timestamp": [bar.timestamp for bar in bars],
            "open": [bar.open for bar in bars],
            "high": [bar.high for bar in bars],
            "low": [bar.low for bar in bars],
            "close": [bar.close for bar in bars],
            "volume": [bar.volume for bar in bars],
            "underlying": [bar.underlying for bar in bars],
            "expiry": [bar.expiry for bar in bars],
            "strike": [bar.strike for bar in bars],
            "option_type": [
                None if bar.option_type is None else bar.option_type.value for bar in bars
            ],
            "exchange": [
                None if bar.exchange is None else bar.exchange.value for bar in bars
            ],
            "lot_size": [bar.lot_size for bar in bars],
            "contract_key": [bar.contract_key for bar in bars],
        }
        return pa.table(arrays, schema=INTRADAY_SCHEMA)  # type: ignore[arg-type]

    @classmethod
    def _read_table(cls, path: Path) -> pa.Table:
        table = pq.read_table(path)
        frame = cls._normalize_frame(table.to_pandas())
        return pa.Table.from_pandas(frame, schema=INTRADAY_SCHEMA, preserve_index=False)

    @classmethod
    def _dedup(cls, table: pa.Table) -> pa.Table:
        """Remove duplicate rows, keeping the last bar per instrument/timestamp."""
        df = cls._normalize_frame(table.to_pandas())
        df["_instrument_key"] = cls._instrument_keys(df)
        df = df.drop_duplicates(subset=["_instrument_key", "timestamp"], keep="last")
        df = cls._sort_frame(df.drop(columns="_instrument_key"))
        return pa.Table.from_pandas(df, schema=INTRADAY_SCHEMA, preserve_index=False)

    @staticmethod
    def _normalize_frame(frame: pd.DataFrame) -> pd.DataFrame:
        normalized = frame.copy()
        for column in _INTRADAY_COLUMNS:
            if column not in normalized:
                normalized[column] = None

        if normalized.empty:
            return normalized[_INTRADAY_COLUMNS].reset_index(drop=True)

        normalized["symbol"] = normalized["symbol"].astype(str)
        normalized["expiry"] = normalized["expiry"].apply(coerce_date)
        normalized["strike"] = normalized["strike"].apply(
            lambda value: None if _is_missing_value(value) else float(value)
        )
        normalized["option_type"] = normalized["option_type"].apply(
            _normalize_option_type_value
        )
        normalized["underlying"] = normalized["underlying"].apply(
            lambda value: None
            if _is_missing_value(value) or not str(value).strip()
            else str(value).strip()
        )
        option_mask = normalized["option_type"].notna()
        missing_underlying = option_mask & normalized["underlying"].isna()
        normalized.loc[missing_underlying, "underlying"] = normalized.loc[
            missing_underlying, "symbol"
        ]
        normalized["exchange"] = normalized["exchange"].apply(
            lambda value: None
            if _is_missing_value(value)
            else (coerce_exchange(value) or Exchange.NSE).value
        )
        normalized.loc[option_mask & normalized["exchange"].isna(), "exchange"] = (
            Exchange.NFO.value
        )
        normalized["lot_size"] = normalized["lot_size"].apply(
            lambda value: 1 if _is_missing_value(value) else int(float(value))
        )
        normalized["contract_key"] = [
            _option_contract_key_from_row(normalized.iloc[index])
            for index in range(len(normalized))
        ]
        return normalized[_INTRADAY_COLUMNS].reset_index(drop=True)

    @staticmethod
    def _instrument_keys(frame: pd.DataFrame) -> pd.Series:
        contract_keys = frame["contract_key"].fillna("").astype(str).str.strip()
        return contract_keys.where(contract_keys != "", frame["symbol"].astype(str))

    @classmethod
    def _sort_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame.reset_index(drop=True)
        ordered = frame.copy()
        ordered["_instrument_key"] = cls._instrument_keys(ordered)
        ordered = ordered.sort_values(["_instrument_key", "timestamp"])
        return ordered.drop(columns="_instrument_key").reset_index(drop=True)

    @staticmethod
    def _filter_tradable_option_rows(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame.reset_index(drop=True)

        tradable_mask = frame.apply(
            lambda row: _as_ist_datetime(row["timestamp"])
            <= get_intraday_session_window(
                _as_ist_datetime(row["timestamp"]).date(),
                option_contract=_row_option_contract(row),
            ).tradable_end,
            axis=1,
        )
        return frame.loc[tradable_mask].reset_index(drop=True)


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
        open_price = price
        high_price = open_price * (1 + abs(rng.normal(0, 0.0005)))
        low_price = open_price * (1 - abs(rng.normal(0, 0.0005)))
        close_price = open_price * (1 + returns)
        high_price = max(high_price, open_price, close_price)
        low_price = min(low_price, open_price, close_price)
        volume = int(rng.integers(1000, 50000))

        bars.append(
            IntradayBar(
                symbol=symbol,
                timestamp=current,
                open=round(open_price, 2),
                high=round(high_price, 2),
                low=round(low_price, 2),
                close=round(close_price, 2),
                volume=volume,
                timeframe=timeframe,
            )
        )
        price = close_price
        current += dt.timedelta(minutes=interval)

    return bars


def generate_sample_option_bars(
    contract: OptionContract,
    date: dt.date,
    timeframe: Timeframe = Timeframe.MIN_1,
    base_price: float = 250.0,
    seed: int = 42,
) -> list[IntradayBar]:
    """Generate synthetic intraday bars for a single option contract."""
    base_bars = generate_sample_bars(
        symbol=contract.underlying,
        date=date,
        timeframe=timeframe,
        base_price=base_price,
        seed=seed,
    )
    return [
        IntradayBar(
            symbol=contract.underlying,
            timestamp=bar.timestamp,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            timeframe=bar.timeframe,
            underlying=contract.underlying,
            expiry=contract.expiry,
            strike=contract.strike,
            option_type=contract.option_type,
            exchange=contract.exchange,
            lot_size=contract.lot_size,
        )
        for bar in base_bars
    ]
