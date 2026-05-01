# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Broker connectivity health checks for Breeze-backed deployments."""

from __future__ import annotations

import argparse
import json
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import BrokerConnectionError, BrokerError, ConfigError
from light.data.breeze_historical import (
    load_breeze_credentials,
    resolve_breeze_env_file,
)
from light.execution.breeze_adapter import BreezeAdapter

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class BrokerAuthCheckReport:
    """Summary of a broker connectivity validation run."""

    broker: str
    credential_source: str
    session_credential_kind: str
    symbol: str
    exchange: str
    connect_latency_ms: float
    quote_latency_ms: float
    quote_snapshot: dict[str, Any]


def run_broker_auth_check(
    *,
    env_file: Path | str | None = None,
    symbol: str = "RELIANCE",
    exchange: str = "NSE",
    environ: Mapping[str, str] | None = None,
    adapter_factory: Callable[[], BreezeAdapter] | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> BrokerAuthCheckReport:
    """Load Breeze credentials, connect, and fetch a test quote."""

    resolved_env_file = resolve_breeze_env_file(env_file=env_file, environ=environ)
    credentials = load_breeze_credentials(env_file=env_file, environ=environ)
    adapter = BreezeAdapter() if adapter_factory is None else adapter_factory()

    connect_start = monotonic()
    adapter.connect(credentials)
    connect_latency_ms = (monotonic() - connect_start) * 1000

    try:
        quote_start = monotonic()
        quote = adapter.get_quote(symbol, exchange.upper())
        quote_latency_ms = (monotonic() - quote_start) * 1000
    finally:
        with suppress(Exception):
            adapter.disconnect()

    if not quote:
        msg = "Broker returned an empty quote payload"
        raise BrokerError(msg)

    session_credential_kind = (
        "session_token" if credentials.get("session_token", "") else "api_session"
    )
    credential_source = (
        str(resolved_env_file) if resolved_env_file is not None else "environment"
    )
    quote_snapshot = _sanitize_quote_snapshot(quote)

    return BrokerAuthCheckReport(
        broker="breeze",
        credential_source=credential_source,
        session_credential_kind=session_credential_kind,
        symbol=symbol,
        exchange=exchange.upper(),
        connect_latency_ms=connect_latency_ms,
        quote_latency_ms=quote_latency_ms,
        quote_snapshot=quote_snapshot,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for broker auth checks."""

    parser = argparse.ArgumentParser(
        description="Validate Breeze credentials and fetch a test quote",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Optional KEY=value file with Breeze credentials",
    )
    parser.add_argument(
        "--symbol",
        default="RELIANCE",
        help="Cash-equity symbol to query after successful auth",
    )
    parser.add_argument(
        "--exchange",
        default="NSE",
        help="Exchange code for the test quote (default: NSE)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable text",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for broker auth checks."""

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        report = run_broker_auth_check(
            env_file=args.env_file,
            symbol=args.symbol,
            exchange=args.exchange,
        )
    except (BrokerConnectionError, BrokerError, ConfigError, LookupError, ValueError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Error: {exc}")
        return 1

    payload = {
        "ok": True,
        **asdict(report),
    }
    if args.as_json:
        print(json.dumps(payload))
    else:
        print("Breeze authentication and quote check succeeded.")
        print(f"Credential source: {report.credential_source}")
        print(f"Session credential: {report.session_credential_kind}")
        print(f"Connect latency: {report.connect_latency_ms:.1f} ms")
        print(f"Quote latency: {report.quote_latency_ms:.1f} ms")
        print(f"Quote snapshot: {json.dumps(report.quote_snapshot, sort_keys=True)}")
    return 0


def _sanitize_quote_snapshot(quote: Mapping[str, Any]) -> dict[str, Any]:
    """Convert quote payload values into JSON-safe primitives."""

    preferred_keys = (
        "last",
        "ltp",
        "bid",
        "ask",
        "open",
        "high",
        "low",
        "close",
        "timestamp",
    )
    selected = {
        key: _json_safe_value(value)
        for key, value in quote.items()
        if key in preferred_keys
    }
    if selected:
        return selected
    return {
        key: _json_safe_value(value)
        for key, value in list(quote.items())[:5]
    }


def _json_safe_value(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
