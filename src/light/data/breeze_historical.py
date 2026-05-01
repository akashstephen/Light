# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Historical Breeze OHLCV ingestion into Light's canonical equity layout."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import shlex
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import ConfigError, DataError, SymbolNotFoundError
from light.data.icici_security_master import resolve_icici_equity_broker_code
from light.data.ingester import DataIngester
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


logger = logging.getLogger(__name__)

BREEZE_REQUIRED_ENV_VARS = (
    "BREEZE_API_KEY",
    "BREEZE_API_SECRET",
)
BREEZE_SESSION_ENV_VARS = (
    "BREEZE_SESSION_TOKEN",
    "BREEZE_API_SESSION",
)
DEFAULT_BREEZE_USER_ENV_FILE = Path("~/.config/light/breeze.env")
DEFAULT_BREEZE_ENV_FILE = Path("/etc/light/breeze.env")
DEFAULT_BREEZE_MASTER_FILE = Path("config/instruments/symbol_master.json")
SUPPORTED_BREEZE_INTERVAL = "1day"
SUPPORTED_BREEZE_EXCHANGES = frozenset({"NSE", "BSE"})
SUPPORTED_BREEZE_PRODUCT_TYPE = "cash"
DEFAULT_BREEZE_RATE_LIMIT_PER_MINUTE = 100
DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS = 0.75


def _default_breeze_symbol_resolver(symbol: str, exchange_code: str) -> str:
    normalized_symbol = symbol.strip().upper()
    if exchange_code.upper() in SUPPORTED_BREEZE_EXCHANGES:
        try:
            return resolve_icici_equity_broker_code(normalized_symbol)
        except DataError:
            return normalized_symbol
    return normalized_symbol


@dataclass(frozen=True, slots=True)
class BreezeSymbolPlan:
    """Resolved symbol request for a single historical pull."""

    symbol: str
    start_date: date
    end_date: date


@dataclass(frozen=True, slots=True)
class BreezeHistoricalIngestionResult:
    """Summary of a historical pull for one symbol."""

    symbol: str
    start_date: date
    end_date: date
    records_ingested: int
    raw_files: tuple[Path, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


def load_breeze_credentials(
    *,
    env_file: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Load Breeze credentials from env and an optional KEY=value file."""

    merged: dict[str, str] = {}
    source_env = environ or os.environ
    file_path = resolve_breeze_env_file(env_file=env_file, environ=source_env)

    if file_path is not None:
        merged.update(_parse_env_file(file_path))

    for key in (*BREEZE_REQUIRED_ENV_VARS, *BREEZE_SESSION_ENV_VARS):
        value = source_env.get(key)
        if value:
            merged[key] = value

    missing = [key for key in BREEZE_REQUIRED_ENV_VARS if not merged.get(key)]
    session_token = merged.get("BREEZE_SESSION_TOKEN", "")
    api_session = merged.get("BREEZE_API_SESSION", "")
    if not session_token and not api_session:
        missing.append("BREEZE_SESSION_TOKEN or BREEZE_API_SESSION")
    if missing:
        msg = (
            "Missing Breeze credentials: "
            f"{', '.join(missing)}. Set them in the environment"
        )
        if file_path is not None:
            msg += f" or in {file_path}"
        raise ConfigError(msg)

    return {
        "api_key": merged["BREEZE_API_KEY"],
        "api_secret": merged["BREEZE_API_SECRET"],
        "session_token": session_token,
        "api_session": api_session,
    }


def resolve_breeze_env_file(
    *,
    env_file: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    """Resolve the Breeze env file path from explicit args, env var, or defaults."""

    source_env = environ or os.environ
    if env_file is not None:
        return Path(env_file).expanduser()

    env_file_override = source_env.get("BREEZE_ENV_FILE", "").strip()
    if env_file_override:
        return Path(env_file_override).expanduser()

    for candidate in (
        DEFAULT_BREEZE_USER_ENV_FILE,
        DEFAULT_BREEZE_ENV_FILE,
    ):
        expanded_candidate = candidate.expanduser()
        if expanded_candidate.exists():
            return expanded_candidate
    return None


def configure_breeze_client(
    client: Any,
    *,
    credentials: Mapping[str, str],
    api_handler_factory: Callable[[Any], Any] | None = None,
) -> None:
    """Initialize a Breeze client from a durable session token or login API session."""

    session_token = credentials.get("session_token", "").strip()
    api_session = credentials.get("api_session", "").strip()
    if not session_token and not api_session:
        raise ConfigError(
            "Missing Breeze session credential. Set BREEZE_SESSION_TOKEN or BREEZE_API_SESSION."
        )

    if session_token and _can_seed_breeze_client(client):
        try:
            _seed_breeze_client_from_session_token(
                client,
                api_secret=credentials["api_secret"],
                session_token=session_token,
                api_handler_factory=api_handler_factory,
            )
            return
        except ConfigError:
            # Older env files may still store the login API_Session under this name.
            pass

    token_for_generate = api_session or session_token
    client.generate_session(
        api_secret=credentials["api_secret"],
        session_token=token_for_generate,
    )


def _can_seed_breeze_client(client: Any) -> bool:
    return hasattr(client, "api_key") and hasattr(client, "get_stock_script_list")


def _seed_breeze_client_from_session_token(
    client: Any,
    *,
    api_secret: str,
    session_token: str,
    api_handler_factory: Callable[[Any], Any] | None = None,
) -> None:
    user_id, session_key = _decode_breeze_session_token(session_token)
    if api_handler_factory is None:
        try:
            from breeze_connect.breeze_connect import ApificationBreeze
        except ImportError as exc:
            msg = "breeze-connect not installed; run uv sync --extra broker"
            raise DataError(msg) from exc
        api_handler_factory = ApificationBreeze

    client.secret_key = api_secret
    client.user_id = user_id
    client.session_key = session_key
    client.get_stock_script_list()
    client.api_handler = api_handler_factory(client)


def _decode_breeze_session_token(session_token: str) -> tuple[str, str]:
    try:
        decoded = base64.b64decode(session_token.encode("ascii")).decode("ascii")
    except (UnicodeEncodeError, UnicodeDecodeError, binascii.Error) as exc:
        msg = "BREEZE_SESSION_TOKEN is not a valid Breeze session token"
        raise ConfigError(msg) from exc

    user_id, separator, session_key = decoded.partition(":")
    if not user_id or not separator or not session_key:
        msg = "BREEZE_SESSION_TOKEN did not decode to the expected user_id:session_key shape"
        raise ConfigError(msg)
    return user_id, session_key


def resolve_breeze_symbol_plans(
    *,
    start: date,
    end: date,
    symbols: Sequence[str] | None = None,
    all_symbols: bool = False,
    master_file: Path | str = DEFAULT_BREEZE_MASTER_FILE,
    limit: int | None = None,
) -> list[BreezeSymbolPlan]:
    """Resolve explicit symbols or all active master entries into pull plans."""

    if end < start:
        raise ValueError("end date must be on or after start date")
    if not symbols and not all_symbols:
        raise ValueError("Provide symbols or set all_symbols=True")
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")

    master_path = Path(master_file)
    master: SymbolMaster | None = None
    if all_symbols:
        if not master_path.exists():
            msg = f"Symbol master not found: {master_path}"
            raise ConfigError(msg)
        master = SymbolMaster(master_path)
    elif master_path.exists():
        master = SymbolMaster(master_path)

    plans: list[BreezeSymbolPlan] = []
    if all_symbols:
        assert master is not None
        master_symbols = sorted(
            master.all_symbols(as_of=end),
            key=lambda symbol: symbol.nse_symbol,
        )
        if limit is not None:
            master_symbols = master_symbols[:limit]
        for symbol in master_symbols:
            effective_start = max(start, symbol.listing_date or start)
            effective_end = min(end, symbol.delisting_date or end)
            if effective_start <= effective_end:
                plans.append(
                    BreezeSymbolPlan(
                        symbol=symbol.nse_symbol,
                        start_date=effective_start,
                        end_date=effective_end,
                    )
                )
        if not plans:
            msg = f"No active symbols found in {master_path}"
            raise ConfigError(msg)
        return plans

    seen: set[str] = set()
    explicit_symbols = [symbol.strip().upper() for symbol in symbols or ()]
    if limit is not None:
        explicit_symbols = explicit_symbols[:limit]
    for raw_symbol in explicit_symbols:
        if not raw_symbol:
            continue

        resolved_symbol = raw_symbol
        listing_date: date | None = None
        delisting_date: date | None = None
        if master is not None:
            try:
                symbol_record = master.lookup(raw_symbol)
            except SymbolNotFoundError:
                symbol_record = None
            if symbol_record is not None:
                resolved_symbol = symbol_record.nse_symbol
                listing_date = symbol_record.listing_date
                delisting_date = symbol_record.delisting_date

        effective_start = max(start, listing_date or start)
        effective_end = min(end, delisting_date or end)
        if effective_start > effective_end or resolved_symbol in seen:
            continue
        seen.add(resolved_symbol)
        plans.append(
            BreezeSymbolPlan(
                symbol=resolved_symbol,
                start_date=effective_start,
                end_date=effective_end,
            )
        )

    if not plans:
        msg = "No symbols resolved for Breeze historical ingestion"
        raise ConfigError(msg)
    return plans


class BreezeHistoricalIngester(DataIngester):
    """Downloads Breeze daily equity history into canonical Light Parquet files."""

    def __init__(
        self,
        data_dir: Path | str = "data",
        *,
        credentials: dict[str, str] | None = None,
        env_file: Path | str | None = None,
        breeze_client: Any = None,
        client_factory: Callable[[str], Any] | None = None,
        request_sleep_seconds: float = DEFAULT_BREEZE_REQUEST_SLEEP_SECONDS,
        symbol_resolver: Callable[[str, str], str] | None = None,
    ) -> None:
        super().__init__(data_dir)
        if request_sleep_seconds < 0:
            raise ValueError("request_sleep_seconds must be non-negative")
        self._credentials = credentials
        self._env_file = Path(env_file) if env_file is not None else None
        self._client = breeze_client
        self._client_factory = client_factory
        self._symbol_resolver = symbol_resolver or _default_breeze_symbol_resolver
        self.request_sleep_seconds = request_sleep_seconds
        self.raw_breeze_dir = self.raw_dir / "breeze" / "ohlcv" / "equity"
        self.raw_breeze_dir.mkdir(parents=True, exist_ok=True)

    def ingest_symbol_history(
        self,
        symbol: str,
        start: date,
        end: date,
        *,
        chunk_days: int = 365,
        exchange_code: str = "NSE",
        product_type: str = SUPPORTED_BREEZE_PRODUCT_TYPE,
        interval: str = SUPPORTED_BREEZE_INTERVAL,
    ) -> BreezeHistoricalIngestionResult:
        """Download daily equity history for a single symbol."""

        if end < start:
            raise ValueError("end date must be on or after start date")
        if chunk_days <= 0:
            raise ValueError("chunk_days must be positive")
        if interval != SUPPORTED_BREEZE_INTERVAL:
            msg = (
                "Only daily Breeze ingestion is supported today; "
                f"expected {SUPPORTED_BREEZE_INTERVAL!r}, got {interval!r}"
            )
            raise ValueError(msg)
        if exchange_code.upper() not in SUPPORTED_BREEZE_EXCHANGES:
            msg = (
                "Only cash-equity exchanges are supported today; "
                f"expected one of {sorted(SUPPORTED_BREEZE_EXCHANGES)!r}, "
                f"got {exchange_code!r}"
            )
            raise ValueError(msg)
        if product_type.lower() != SUPPORTED_BREEZE_PRODUCT_TYPE:
            msg = (
                "Only Breeze cash-equity history is supported today; "
                f"expected {SUPPORTED_BREEZE_PRODUCT_TYPE!r}, got {product_type!r}"
            )
            raise ValueError(msg)

        client = self._ensure_client()
        records: list[dict[str, Any]] = []
        raw_files: list[Path] = []
        errors: list[str] = []
        current_start = start
        canonical_symbol = symbol.strip().upper()
        request_symbol = self._symbol_resolver(
            canonical_symbol,
            exchange_code.upper(),
        ).strip().upper() or canonical_symbol

        while current_start <= end:
            current_end = min(
                current_start + timedelta(days=chunk_days - 1),
                end,
            )
            request_payload = {
                "interval": interval,
                "from_date": _format_breeze_timestamp(current_start, end_of_day=False),
                "to_date": _format_breeze_timestamp(current_end, end_of_day=True),
                "stock_code": request_symbol,
                "exchange_code": exchange_code.upper(),
                "product_type": product_type.lower(),
            }

            try:
                response = client.get_historical_data_v2(**request_payload)
            except Exception as exc:
                errors.append(
                    f"{current_start.isoformat()}..{current_end.isoformat()}: "
                    f"Request failed: {exc}"
                )
                current_start = current_end + timedelta(days=1)
                continue

            raw_files.append(
                self._write_raw_chunk(
                    symbol=canonical_symbol,
                    start=current_start,
                    end=current_end,
                    request_payload=request_payload,
                    response=response,
                )
            )

            chunk_error = _extract_breeze_error(response)
            if chunk_error is not None:
                errors.append(
                    f"{current_start.isoformat()}..{current_end.isoformat()}: "
                    f"{chunk_error}"
                )
                current_start = current_end + timedelta(days=1)
                continue

            try:
                records.extend(
                    self._normalize_breeze_response(
                        response=response,
                        requested_symbol=canonical_symbol,
                    )
                )
            except DataError as exc:
                errors.append(
                    f"{current_start.isoformat()}..{current_end.isoformat()}: "
                    f"{exc}"
                )

            current_start = current_end + timedelta(days=1)
            if current_start <= end and self.request_sleep_seconds > 0:
                time.sleep(self.request_sleep_seconds)

        if records:
            self._write_records(records)
        else:
            errors.append(
                f"No historical data returned for {canonical_symbol} "
                f"between {start.isoformat()} and {end.isoformat()}"
            )

        return BreezeHistoricalIngestionResult(
            symbol=canonical_symbol,
            start_date=start,
            end_date=end,
            records_ingested=len(records),
            raw_files=tuple(raw_files),
            errors=tuple(errors),
        )

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client

        credentials = self._credentials or load_breeze_credentials(
            env_file=self._env_file
        )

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
        symbol: str,
        start: date,
        end: date,
        request_payload: dict[str, str],
        response: Any,
    ) -> Path:
        symbol_dir = self.raw_breeze_dir / _sanitize_symbol(symbol)
        symbol_dir.mkdir(parents=True, exist_ok=True)
        path = symbol_dir / f"{start.isoformat()}_{end.isoformat()}.json"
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
        requested_symbol: str,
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
                    requested_symbol,
                    type(row).__name__,
                )
                continue
            try:
                records.append(
                    _normalize_breeze_row(
                        row=row,
                        requested_symbol=requested_symbol,
                    )
                )
            except DataError as exc:
                logger.warning(
                    "Skipping Breeze row for %s: %s",
                    requested_symbol,
                    exc,
                )
        return records

    def _write_records(self, records: Sequence[dict[str, Any]]) -> None:
        by_year: dict[int, list[dict[str, Any]]] = {}
        for record in records:
            by_year.setdefault(record["date"].year, []).append(record)
        for year_records in by_year.values():
            self._write_to_parquet(year_records, year_records[0]["date"])


def _parse_env_file(env_file: Path) -> dict[str, str]:
    if not env_file.exists():
        msg = f"Breeze env file not found: {env_file}"
        raise ConfigError(msg)

    parsed: dict[str, str] = {}
    for line_number, raw_line in enumerate(env_file.read_text().splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").strip()
        if "=" not in line:
            msg = f"Invalid entry in {env_file}:{line_number}; expected KEY=value"
            raise ConfigError(msg)
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            msg = f"Invalid empty key in {env_file}:{line_number}"
            raise ConfigError(msg)
        try:
            parsed_value = shlex.split(value, posix=True)
        except ValueError as exc:
            msg = f"Invalid shell-quoted value for {key} in {env_file}:{line_number}"
            raise ConfigError(msg) from exc
        if len(parsed_value) == 1:
            value = parsed_value[0]
        elif len(parsed_value) > 1:
            msg = f"Invalid value for {key} in {env_file}:{line_number}"
            raise ConfigError(msg)
        else:
            value = ""
        parsed[key] = value
    return parsed


def _format_breeze_timestamp(target_date: date, *, end_of_day: bool) -> str:
    if end_of_day:
        return f"{target_date.isoformat()}T23:59:59.000Z"
    return f"{target_date.isoformat()}T00:00:00.000Z"


def _extract_breeze_error(response: Any) -> str | None:
    if not isinstance(response, dict):
        return f"Unexpected Breeze response type: {type(response).__name__}"

    error = response.get("Error")
    if error is not None:
        if isinstance(error, str):
            normalized = error.strip().lower()
            if normalized not in {"", "none", "null"}:
                return error
        elif error:
            return str(error)

    status = response.get("Status")
    if status not in (None, 200, "200") and not response.get("Success"):
        return f"Unexpected Breeze status: {status}"
    return None


def _normalize_breeze_row(
    *,
    row: dict[str, Any],
    requested_symbol: str,
) -> dict[str, Any]:
    timestamp = _require_str(row, "datetime", requested_symbol)
    bar_date = _parse_breeze_date(timestamp)
    canonical_symbol = requested_symbol.upper()
    source_symbol = str(row.get("stock_code", canonical_symbol)).upper()
    close = _coerce_float(
        row.get("close"),
        field_name="close",
        symbol=source_symbol,
        timestamp=timestamp,
    )
    return {
        "symbol": canonical_symbol,
        "date": bar_date,
        "open": _coerce_float(
            row.get("open"),
            field_name="open",
            symbol=source_symbol,
            timestamp=timestamp,
        ),
        "high": _coerce_float(
            row.get("high"),
            field_name="high",
            symbol=source_symbol,
            timestamp=timestamp,
        ),
        "low": _coerce_float(
            row.get("low"),
            field_name="low",
            symbol=source_symbol,
            timestamp=timestamp,
        ),
        "close": close,
        "volume": _coerce_int(
            row.get("volume", 0),
            field_name="volume",
            symbol=source_symbol,
            timestamp=timestamp,
        ),
        "adjusted_close": close,
    }


def _parse_breeze_date(value: str) -> date:
    timestamp = value.strip()
    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d",
    )
    for fmt in formats:
        try:
            return datetime.strptime(timestamp, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).date()
    except ValueError as exc:
        msg = f"Invalid Breeze datetime value: {value!r}"
        raise DataError(msg) from exc


def _require_str(row: dict[str, Any], key: str, symbol: str) -> str:
    value = row.get(key)
    if isinstance(value, str) and value.strip():
        return value
    msg = f"Missing {key!r} for {symbol}"
    raise DataError(msg)


def _coerce_float(
    value: Any,
    *,
    field_name: str,
    symbol: str,
    timestamp: str,
) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        msg = (
            f"Invalid {field_name} value for {symbol} at {timestamp}: {value!r}"
        )
        raise DataError(msg) from exc


def _coerce_int(
    value: Any,
    *,
    field_name: str,
    symbol: str,
    timestamp: str,
) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError) as exc:
        msg = (
            f"Invalid {field_name} value for {symbol} at {timestamp}: {value!r}"
        )
        raise DataError(msg) from exc


def _sanitize_symbol(symbol: str) -> str:
    sanitized = "".join(
        character if character.isalnum() else "_"
        for character in symbol.upper()
    ).strip("_")
    return sanitized or "symbol"
