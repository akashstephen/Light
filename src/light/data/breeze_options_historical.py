"""Historical Breeze options ingestion into Light's canonical options layout."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from light.core.errors import ConfigError, DataError
from light.core.types import OptionContract, OptionType, QCReport, coerce_option_type
from light.data.breeze_historical import (
    SUPPORTED_BREEZE_INTERVAL,
    _coerce_float,
    _coerce_int,
    _extract_breeze_error,
    _format_breeze_timestamp,
    _parse_breeze_date,
    _sanitize_symbol,
    configure_breeze_client,
    load_breeze_credentials,
)
from light.data.ingester import OPTIONS_CHAIN_SCHEMA, DataIngester
from light.data.options_master import (
    DEFAULT_OPTIONS_MASTER_FILE,
    OptionsMaster,
    normalize_options_underlying,
    options_underlying_dirname,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

logger = logging.getLogger(__name__)

SUPPORTED_BREEZE_OPTIONS_PRODUCT_TYPE = "options"
SUPPORTED_BREEZE_OPTIONS_EXCHANGES = frozenset({"NFO", "BFO"})


@dataclass(frozen=True, slots=True)
class BreezeOptionPlan:
    """Resolved contract request for a single historical pull."""

    contract: OptionContract
    start_date: date
    end_date: date


@dataclass(frozen=True, slots=True)
class BreezeOptionsHistoricalIngestionResult:
    """Summary of a historical pull for one option contract."""

    contract: OptionContract
    start_date: date
    end_date: date
    records_ingested: int
    raw_files: tuple[Path, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


def resolve_breeze_option_plans(
    *,
    start: date,
    end: date,
    underlyings: Sequence[str],
    master_file: Path | str = DEFAULT_OPTIONS_MASTER_FILE,
    expiries: Sequence[date] | None = None,
    option_types: Sequence[str] | None = None,
    limit: int | None = None,
) -> list[BreezeOptionPlan]:
    """Resolve master entries into Breeze option-contract pull plans."""
    if end < start:
        raise ValueError("end date must be on or after start date")
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")

    normalized_underlyings = [
        normalize_options_underlying(underlying) for underlying in underlyings if underlying.strip()
    ]
    if not normalized_underlyings:
        raise ValueError("Provide at least one underlying")

    master_path = Path(master_file)
    if not master_path.exists():
        msg = f"Options master not found: {master_path}"
        raise ConfigError(msg)

    master = OptionsMaster(master_path)
    expiry_filter = set(expiries or ())
    option_type_filter = {
        normalized
        for normalized in (coerce_option_type(option_type) for option_type in option_types or ())
        if normalized is not None
    }

    plans: list[BreezeOptionPlan] = []
    seen: set[str] = set()
    for underlying in normalized_underlyings:
        for contract in master.all_contracts(underlying=underlying):
            if contract.contract_key in seen:
                continue
            if expiry_filter and contract.expiry not in expiry_filter:
                continue
            if option_type_filter and contract.option_type not in option_type_filter:
                continue
            effective_end = min(end, contract.expiry)
            if start > effective_end:
                continue
            seen.add(contract.contract_key)
            plans.append(
                BreezeOptionPlan(
                    contract=contract,
                    start_date=start,
                    end_date=effective_end,
                )
            )

    plans.sort(
        key=lambda plan: (
            plan.contract.underlying,
            plan.contract.expiry,
            plan.contract.strike,
            plan.contract.option_type.value,
        )
    )
    if limit is not None:
        plans = plans[:limit]
    if not plans:
        msg = "No option contracts resolved for Breeze historical ingestion"
        raise ConfigError(msg)
    return plans


class BreezeOptionsHistoricalIngester(DataIngester):
    """Downloads Breeze daily options history into canonical per-expiry Parquet."""

    def __init__(
        self,
        data_dir: Path | str = "data",
        *,
        credentials: dict[str, str] | None = None,
        env_file: Path | str | None = None,
        breeze_client: Any = None,
        client_factory: Callable[[str], Any] | None = None,
        request_sleep_seconds: float = 0.25,
    ) -> None:
        super().__init__(data_dir)
        if request_sleep_seconds < 0:
            raise ValueError("request_sleep_seconds must be non-negative")
        self._credentials = credentials
        self._env_file = Path(env_file) if env_file is not None else None
        self._client = breeze_client
        self._client_factory = client_factory
        self.request_sleep_seconds = request_sleep_seconds
        self.options_dir = self.clean_dir / "options"
        self.options_dir.mkdir(parents=True, exist_ok=True)
        self.raw_breeze_dir = self.raw_dir / "breeze" / "options"
        self.raw_breeze_dir.mkdir(parents=True, exist_ok=True)

    def ingest_contract_history(
        self,
        contract: OptionContract,
        start: date,
        end: date,
        *,
        chunk_days: int = 365,
        interval: str = SUPPORTED_BREEZE_INTERVAL,
        product_type: str = SUPPORTED_BREEZE_OPTIONS_PRODUCT_TYPE,
    ) -> BreezeOptionsHistoricalIngestionResult:
        """Download daily history for a single listed option contract."""
        if end < start:
            raise ValueError("end date must be on or after start date")
        if chunk_days <= 0:
            raise ValueError("chunk_days must be positive")
        if interval != SUPPORTED_BREEZE_INTERVAL:
            msg = (
                "Only daily Breeze options ingestion is supported today; "
                f"expected {SUPPORTED_BREEZE_INTERVAL!r}, got {interval!r}"
            )
            raise ValueError(msg)
        if contract.exchange.value not in SUPPORTED_BREEZE_OPTIONS_EXCHANGES:
            msg = (
                "Only listed F&O exchanges are supported today; "
                f"expected one of {sorted(SUPPORTED_BREEZE_OPTIONS_EXCHANGES)!r}, "
                f"got {contract.exchange.value!r}"
            )
            raise ValueError(msg)
        if product_type.lower() != SUPPORTED_BREEZE_OPTIONS_PRODUCT_TYPE:
            msg = (
                "Only Breeze options history is supported today; "
                f"expected {SUPPORTED_BREEZE_OPTIONS_PRODUCT_TYPE!r}, got {product_type!r}"
            )
            raise ValueError(msg)

        client = self._ensure_client()
        records: list[dict[str, Any]] = []
        raw_files: list[Path] = []
        errors: list[str] = []
        current_start = start
        effective_end = min(end, contract.expiry)

        while current_start <= effective_end:
            current_end = min(
                current_start + timedelta(days=chunk_days - 1),
                effective_end,
            )
            request_payload = {
                "interval": interval,
                "from_date": _format_breeze_timestamp(current_start, end_of_day=False),
                "to_date": _format_breeze_timestamp(current_end, end_of_day=True),
                "stock_code": contract.underlying,
                "exchange_code": contract.exchange.value,
                "product_type": product_type.lower(),
                "expiry_date": _format_breeze_option_expiry(contract.expiry),
                "right": _format_breeze_right(contract.option_type),
                "strike_price": _format_breeze_strike(contract.strike),
            }

            try:
                response = client.get_historical_data_v2(**request_payload)
            except Exception as exc:
                errors.append(
                    f"{current_start.isoformat()}..{current_end.isoformat()}: Request failed: {exc}"
                )
                current_start = current_end + timedelta(days=1)
                continue

            raw_files.append(
                self._write_raw_chunk(
                    contract=contract,
                    start=current_start,
                    end=current_end,
                    request_payload=request_payload,
                    response=response,
                )
            )

            chunk_error = _extract_breeze_error(response)
            if chunk_error is not None:
                errors.append(
                    f"{current_start.isoformat()}..{current_end.isoformat()}: {chunk_error}"
                )
                current_start = current_end + timedelta(days=1)
                continue

            try:
                records.extend(
                    self._normalize_breeze_response(
                        response=response,
                        contract=contract,
                    )
                )
            except DataError as exc:
                errors.append(f"{current_start.isoformat()}..{current_end.isoformat()}: {exc}")

            current_start = current_end + timedelta(days=1)
            if current_start <= effective_end and self.request_sleep_seconds > 0:
                time.sleep(self.request_sleep_seconds)

        if records:
            self._write_records(records)
        else:
            errors.append(
                "No historical data returned for "
                f"{contract.contract_key} between {start.isoformat()} "
                f"and {effective_end.isoformat()}"
            )

        return BreezeOptionsHistoricalIngestionResult(
            contract=contract,
            start_date=start,
            end_date=effective_end,
            records_ingested=len(records),
            raw_files=tuple(raw_files),
            errors=tuple(errors),
        )

    def run_qc(self, dataset: str = "options_chain") -> QCReport:
        """Run quality checks on cleaned canonical options data."""
        parquet_files = sorted(self.options_dir.rglob("*.parquet"))
        if not parquet_files:
            return QCReport(
                dataset=dataset,
                checks_passed=0,
                checks_failed=1,
                warnings=(),
                errors=("No parquet files found",),
            )

        frames = [pd.read_parquet(path) for path in parquet_files]
        df = pd.concat(frames, ignore_index=True)
        df["date"] = pd.to_datetime(df["date"])
        df["expiry"] = pd.to_datetime(df["expiry"])

        checks_passed = 0
        checks_failed = 0
        errors: list[str] = []

        required_columns = {
            "symbol",
            "underlying",
            "date",
            "expiry",
            "strike",
            "option_type",
            "exchange",
            "lot_size",
            "contract_key",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "open_interest",
        }
        missing_columns = required_columns - set(df.columns)
        if missing_columns:
            errors.append("Missing required options columns: " + ", ".join(sorted(missing_columns)))
            checks_failed += 1
        else:
            checks_passed += 1

        duplicate_rows = int(df.duplicated(subset=["contract_key", "date"], keep=False).sum())
        if duplicate_rows > 0:
            errors.append(f"Found {duplicate_rows} duplicate (contract_key, date) rows")
            checks_failed += 1
        else:
            checks_passed += 1

        invalid_option_types = int(
            (~df["option_type"].astype(str).str.upper().isin({"CE", "PE"})).sum()
        )
        if invalid_option_types > 0:
            errors.append(f"Found {invalid_option_types} rows with invalid option_type")
            checks_failed += 1
        else:
            checks_passed += 1

        if int((df["strike"] <= 0).sum()) > 0:
            errors.append("Found rows with non-positive strike")
            checks_failed += 1
        else:
            checks_passed += 1

        if int((df["lot_size"] <= 0).sum()) > 0:
            errors.append("Found rows with non-positive lot_size")
            checks_failed += 1
        else:
            checks_passed += 1

        if int((df["expiry"] < df["date"]).sum()) > 0:
            errors.append("Found rows after contract expiry")
            checks_failed += 1
        else:
            checks_passed += 1

        if int((df["volume"] < 0).sum()) > 0:
            errors.append("Found rows with negative volume")
            checks_failed += 1
        else:
            checks_passed += 1

        if int((df["open_interest"] < 0).sum()) > 0:
            errors.append("Found rows with negative open_interest")
            checks_failed += 1
        else:
            checks_passed += 1

        return QCReport(
            dataset=dataset,
            checks_passed=checks_passed,
            checks_failed=checks_failed,
            warnings=(),
            errors=tuple(errors),
        )

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client

        credentials = self._credentials or load_breeze_credentials(env_file=self._env_file)

        if self._client_factory is None:
            try:
                from breeze_connect import BreezeConnect
            except ImportError as exc:
                msg = "breeze-connect not installed; run uv sync --extra broker"
                raise DataError(msg) from exc
            client = BreezeConnect(api_key=credentials["api_key"])
        else:
            client = self._client_factory(credentials["api_key"])

        configure_breeze_client(client, credentials=credentials)
        self._client = client
        return client

    def _write_raw_chunk(
        self,
        *,
        contract: OptionContract,
        start: date,
        end: date,
        request_payload: dict[str, str],
        response: Any,
    ) -> Path:
        contract_dir = (
            self.raw_breeze_dir
            / options_underlying_dirname(contract.underlying)
            / contract.expiry.isoformat()
            / _sanitize_symbol(contract.contract_key)
        )
        contract_dir.mkdir(parents=True, exist_ok=True)
        path = contract_dir / f"{start.isoformat()}_{end.isoformat()}.json"
        payload = {
            "requested_at": datetime.now(UTC).isoformat(),
            "request": request_payload,
            "response": response,
        }
        path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
        return path

    def _normalize_breeze_response(
        self,
        *,
        response: Any,
        contract: OptionContract,
    ) -> list[dict[str, Any]]:
        if not isinstance(response, dict):
            msg = f"Expected Breeze response dict, got {type(response).__name__}"
            raise DataError(msg)

        success_payload = response.get("Success")
        if success_payload is None:
            return []
        if not isinstance(success_payload, list):
            msg = "Expected Breeze Success payload to be a list"
            raise DataError(msg)

        records: list[dict[str, Any]] = []
        for row in success_payload:
            if not isinstance(row, dict):
                logger.warning(
                    "Skipping Breeze row for %s with unexpected type %s",
                    contract.contract_key,
                    type(row).__name__,
                )
                continue
            try:
                records.append(
                    _normalize_breeze_option_row(
                        row=row,
                        contract=contract,
                    )
                )
            except DataError as exc:
                logger.warning(
                    "Skipping Breeze row for %s: %s",
                    contract.contract_key,
                    exc,
                )
        return records

    def _write_records(self, records: Sequence[dict[str, Any]]) -> None:
        by_path: dict[Path, list[dict[str, Any]]] = {}
        for record in records:
            parquet_path = self._parquet_path_for_record(record)
            by_path.setdefault(parquet_path, []).append(record)

        for parquet_path, path_records in by_path.items():
            parquet_path.parent.mkdir(parents=True, exist_ok=True)
            new_df = pd.DataFrame(path_records)
            new_df["date"] = pd.to_datetime(new_df["date"])
            new_df["expiry"] = pd.to_datetime(new_df["expiry"])

            if parquet_path.exists():
                existing_df = pd.read_parquet(parquet_path)
                existing_df["date"] = pd.to_datetime(existing_df["date"])
                existing_df["expiry"] = pd.to_datetime(existing_df["expiry"])
                combined = pd.concat([existing_df, new_df], ignore_index=True)
                combined = combined.drop_duplicates(
                    subset=["contract_key", "date"],
                    keep="last",
                )
            else:
                combined = new_df

            combined = combined.sort_values(["date", "strike", "option_type"]).reset_index(
                drop=True
            )

            tmp_path = parquet_path.with_suffix(".tmp")
            table = pa.Table.from_pandas(combined, schema=OPTIONS_CHAIN_SCHEMA)
            pq.write_table(table, tmp_path, compression="snappy")
            tmp_path.rename(parquet_path)

    def _parquet_path_for_record(self, record: dict[str, Any]) -> Path:
        expiry = record["expiry"]
        if not isinstance(expiry, date):
            msg = f"Invalid expiry type in options record: {type(expiry).__name__}"
            raise DataError(msg)
        underlying = str(record["underlying"])
        return (
            self.options_dir
            / options_underlying_dirname(underlying)
            / str(expiry.year)
            / f"{expiry.isoformat()}.parquet"
        )


def _normalize_breeze_option_row(
    *,
    row: dict[str, Any],
    contract: OptionContract,
) -> dict[str, Any]:
    timestamp = _require_str(row, "datetime", contract.contract_key)
    bar_date = _parse_breeze_date(timestamp)
    open_interest = _coerce_int(
        row.get("open_interest", row.get("oi", 0)),
        field_name="open_interest",
        symbol=contract.contract_key,
        timestamp=timestamp,
    )
    return {
        "symbol": contract.underlying,
        "underlying": contract.underlying,
        "date": bar_date,
        "expiry": contract.expiry,
        "strike": contract.strike,
        "option_type": contract.option_type.value,
        "exchange": contract.exchange.value,
        "lot_size": contract.lot_size,
        "contract_key": contract.contract_key,
        "open": _coerce_float(
            row.get("open"),
            field_name="open",
            symbol=contract.contract_key,
            timestamp=timestamp,
        ),
        "high": _coerce_float(
            row.get("high"),
            field_name="high",
            symbol=contract.contract_key,
            timestamp=timestamp,
        ),
        "low": _coerce_float(
            row.get("low"),
            field_name="low",
            symbol=contract.contract_key,
            timestamp=timestamp,
        ),
        "close": _coerce_float(
            row.get("close"),
            field_name="close",
            symbol=contract.contract_key,
            timestamp=timestamp,
        ),
        "volume": _coerce_int(
            row.get("volume", 0),
            field_name="volume",
            symbol=contract.contract_key,
            timestamp=timestamp,
        ),
        "open_interest": open_interest,
    }


def _require_str(row: dict[str, Any], key: str, contract_key: str) -> str:
    value = row.get(key)
    if isinstance(value, str) and value.strip():
        return value
    msg = f"Missing {key!r} for {contract_key}"
    raise DataError(msg)


def _format_breeze_option_expiry(expiry: date) -> str:
    return f"{expiry.isoformat()}T07:00:00.000Z"


def _format_breeze_right(option_type: OptionType) -> str:
    return "call" if option_type is OptionType.CE else "put"


def _format_breeze_strike(strike: float) -> str:
    return f"{strike:g}"
