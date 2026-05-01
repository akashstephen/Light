# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Shadow quote observation tooling for VM readiness and shadow onboarding."""

from __future__ import annotations

import argparse
import json
import time
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from light.core.errors import BrokerConnectionError, BrokerError, ConfigError
from light.costs.engine import CostEngine
from light.data.breeze_historical import (
    load_breeze_credentials,
    resolve_breeze_env_file,
)
from light.execution.breeze_adapter import BreezeAdapter
from light.execution.engine import ExecutionEngine
from light.execution.order_manager import OrderManager
from light.execution.paper_broker import PaperBroker
from light.execution.position_tracker import PositionTracker
from light.execution.risk_gateway import RiskGateway, RiskLimits
from light.execution.shadow_executor import ShadowExecutor
from light.observability.audit import DurableAuditLog

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


_IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)
class ShadowObservationTarget:
    """One broker quote target to observe during a shadow session."""

    symbol: str
    exchange: str


@dataclass(frozen=True, slots=True)
class ShadowObservationSymbolReport:
    """Per-symbol summary for a shadow quote observation run."""

    symbol: str
    exchange: str
    attempted_polls: int
    successful_polls: int
    failed_polls: int
    local_stale_events: int
    exchange_stale_events: int
    average_latency_ms: float
    max_latency_ms: float
    max_exchange_age_seconds: float | None
    last_quote_snapshot: dict[str, Any]
    last_error: str | None


@dataclass(frozen=True, slots=True)
class ShadowObservationReport:
    """Top-level summary of a shadow quote observation session."""

    broker: str
    credential_source: str
    session_credential_kind: str
    quote_mode: str
    started_at: datetime
    ended_at: datetime
    duration_seconds: float
    poll_interval_seconds: float
    max_stale_seconds: float
    total_cycles: int
    total_quotes: int
    failed_quotes: int
    audit_dir: str
    summary_path: str
    symbols: tuple[ShadowObservationSymbolReport, ...]


@dataclass(slots=True)
class _MutableSymbolStats:
    symbol: str
    exchange: str
    attempted_polls: int = 0
    successful_polls: int = 0
    failed_polls: int = 0
    local_stale_events: int = 0
    exchange_stale_events: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    max_exchange_age_seconds: float | None = None
    last_quote_snapshot: dict[str, Any] = field(default_factory=dict)
    last_error: str | None = None


def run_shadow_quote_observation(
    *,
    symbols: Sequence[str],
    exchange: str = "NSE",
    duration_seconds: float = 300.0,
    poll_interval_seconds: float = 15.0,
    max_stale_seconds: float = 60.0,
    env_file: Path | str | None = None,
    audit_dir: Path | str = "data/audit",
    state_dir: Path | str = "data/shadow",
    environ: Mapping[str, str] | None = None,
    adapter_factory: Callable[[], Any] | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ShadowObservationReport:
    """Poll live Breeze quotes, seed shadow quotes, and persist an observation summary."""

    if duration_seconds <= 0:
        raise ValueError("duration_seconds must be positive")
    if poll_interval_seconds <= 0:
        raise ValueError("poll_interval_seconds must be positive")
    if max_stale_seconds <= 0:
        raise ValueError("max_stale_seconds must be positive")

    targets = tuple(
        ShadowObservationTarget(symbol=s.strip().upper(), exchange=exchange.strip().upper())
        for s in symbols
        if s.strip()
    )
    if not targets:
        raise ValueError("At least one symbol is required")

    resolved_env_file = resolve_breeze_env_file(env_file=env_file, environ=environ)
    credentials = load_breeze_credentials(env_file=env_file, environ=environ)
    session_credential_kind = (
        "session_token" if credentials.get("session_token", "") else "api_session"
    )
    credential_source = (
        str(resolved_env_file) if resolved_env_file is not None else "environment"
    )

    audit_log = DurableAuditLog(audit_dir)
    adapter = (
        BreezeAdapter(durable_audit_log=audit_log)
        if adapter_factory is None
        else adapter_factory()
    )
    paper_broker = PaperBroker()
    paper_broker.connect({})
    shadow = _build_shadow_executor(audit_log=audit_log, paper_broker=paper_broker)
    last_success_monotonic: dict[str, float] = {}

    stats = {
        _stale_key(target.symbol, target.exchange): _MutableSymbolStats(
            symbol=target.symbol,
            exchange=target.exchange,
        )
        for target in targets
    }

    started_at = _ensure_utc(wall_clock())
    started_monotonic = monotonic()
    total_cycles = 0

    try:
        adapter.connect(credentials)
        while True:
            cycle_started = monotonic()
            if total_cycles > 0 and cycle_started >= started_monotonic + duration_seconds:
                break
            total_cycles += 1

            for target in targets:
                key = _stale_key(target.symbol, target.exchange)
                symbol_stats = stats[key]
                symbol_stats.attempted_polls += 1

                last_success_time = last_success_monotonic.get(key)
                if (
                    last_success_time is not None
                    and cycle_started - last_success_time > max_stale_seconds
                ):
                    symbol_stats.local_stale_events += 1

                request_started = monotonic()
                try:
                    quote = adapter.get_quote(target.symbol, target.exchange)
                except Exception as exc:
                    symbol_stats.failed_polls += 1
                    symbol_stats.last_error = str(exc)
                    continue

                observed_at = _ensure_utc(wall_clock())
                latency_ms = (monotonic() - request_started) * 1000
                symbol_stats.latencies_ms.append(latency_ms)
                symbol_stats.successful_polls += 1
                symbol_stats.last_error = None
                symbol_stats.last_quote_snapshot = _sanitize_quote_snapshot(quote)

                exchange_time = _parse_quote_timestamp(quote.get("timestamp"))
                exchange_age_seconds = _exchange_age_seconds(observed_at, exchange_time)
                if exchange_age_seconds is not None:
                    if (
                        symbol_stats.max_exchange_age_seconds is None
                        or exchange_age_seconds > symbol_stats.max_exchange_age_seconds
                    ):
                        symbol_stats.max_exchange_age_seconds = exchange_age_seconds
                    if exchange_age_seconds > max_stale_seconds:
                        symbol_stats.exchange_stale_events += 1

                last_price = quote.get("last", quote.get("ltp"))
                if last_price is None:
                    symbol_stats.failed_polls += 1
                    symbol_stats.successful_polls -= 1
                    symbol_stats.last_error = "Quote payload missing last/ltp"
                    continue

                shadow.seed_quote(
                    target.symbol,
                    exchange=_coerce_exchange(target.exchange),
                    last=float(last_price),
                    bid=_optional_float(quote.get("bid")),
                    ask=_optional_float(quote.get("ask")),
                    timestamp=observed_at,
                )
                last_success_monotonic[key] = monotonic()

            deadline = started_monotonic + duration_seconds
            if monotonic() >= deadline:
                break
            sleep_for = min(
                cycle_started + poll_interval_seconds - monotonic(),
                deadline - monotonic(),
            )
            if sleep_for > 0:
                sleep(sleep_for)
    finally:
        with suppress(Exception):
            adapter.disconnect()

    ended_at = _ensure_utc(wall_clock())
    symbol_reports = tuple(
        ShadowObservationSymbolReport(
            symbol=symbol_stats.symbol,
            exchange=symbol_stats.exchange,
            attempted_polls=symbol_stats.attempted_polls,
            successful_polls=symbol_stats.successful_polls,
            failed_polls=symbol_stats.failed_polls,
            local_stale_events=symbol_stats.local_stale_events,
            exchange_stale_events=symbol_stats.exchange_stale_events,
            average_latency_ms=_average(symbol_stats.latencies_ms),
            max_latency_ms=max(symbol_stats.latencies_ms, default=0.0),
            max_exchange_age_seconds=symbol_stats.max_exchange_age_seconds,
            last_quote_snapshot=symbol_stats.last_quote_snapshot,
            last_error=symbol_stats.last_error,
        )
        for symbol_stats in stats.values()
    )
    report = ShadowObservationReport(
        broker="breeze",
        credential_source=credential_source,
        session_credential_kind=session_credential_kind,
        quote_mode="polling",
        started_at=started_at,
        ended_at=ended_at,
        duration_seconds=(ended_at - started_at).total_seconds(),
        poll_interval_seconds=poll_interval_seconds,
        max_stale_seconds=max_stale_seconds,
        total_cycles=total_cycles,
        total_quotes=sum(item.successful_polls for item in symbol_reports),
        failed_quotes=sum(item.failed_polls for item in symbol_reports),
        audit_dir=str(Path(audit_dir)),
        summary_path="",
        symbols=symbol_reports,
    )
    summary_path = _write_summary(report=report, state_dir=state_dir)
    return ShadowObservationReport(
        broker=report.broker,
        credential_source=report.credential_source,
        session_credential_kind=report.session_credential_kind,
        quote_mode=report.quote_mode,
        started_at=report.started_at,
        ended_at=report.ended_at,
        duration_seconds=report.duration_seconds,
        poll_interval_seconds=report.poll_interval_seconds,
        max_stale_seconds=report.max_stale_seconds,
        total_cycles=report.total_cycles,
        total_quotes=report.total_quotes,
        failed_quotes=report.failed_quotes,
        audit_dir=report.audit_dir,
        summary_path=str(summary_path),
        symbols=report.symbols,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for shadow quote observation."""

    parser = argparse.ArgumentParser(
        description=(
            "Observe live Breeze quotes in polling mode, seed the paper/shadow path, "
            "and record stale-quote evidence for VM readiness."
        ),
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Optional KEY=value file with Breeze credentials",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        dest="symbols",
        help="Repeatable symbol to observe (default: RELIANCE)",
    )
    parser.add_argument(
        "--exchange",
        default="NSE",
        help="Exchange code for every observed symbol (default: NSE)",
    )
    parser.add_argument(
        "--duration-seconds",
        type=float,
        default=300.0,
        help="Total observation window in seconds (default: 300)",
    )
    parser.add_argument(
        "--poll-interval-seconds",
        type=float,
        default=15.0,
        help="Delay between quote polling cycles (default: 15)",
    )
    parser.add_argument(
        "--max-stale-seconds",
        type=float,
        default=60.0,
        help="Threshold for stale-quote warnings (default: 60)",
    )
    parser.add_argument(
        "--audit-dir",
        type=Path,
        default=Path("data/audit"),
        help="Durable audit directory (default: data/audit)",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path("data/shadow"),
        help="Directory for persisted observation summaries (default: data/shadow)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print the full JSON report",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for shadow quote observation."""

    parser = build_parser()
    args = parser.parse_args(argv)
    symbols = args.symbols or ["RELIANCE"]

    try:
        report = run_shadow_quote_observation(
            env_file=args.env_file,
            symbols=symbols,
            exchange=args.exchange,
            duration_seconds=args.duration_seconds,
            poll_interval_seconds=args.poll_interval_seconds,
            max_stale_seconds=args.max_stale_seconds,
            audit_dir=args.audit_dir,
            state_dir=args.state_dir,
        )
    except (BrokerConnectionError, BrokerError, ConfigError, LookupError, ValueError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Error: {exc}")
        return 1

    payload = {"ok": report.total_quotes > 0, **asdict(report)}
    if args.as_json:
        print(json.dumps(payload, default=_json_default))
    else:
        print("Shadow quote observation completed.")
        print(f"Credential source: {report.credential_source}")
        print(f"Session credential: {report.session_credential_kind}")
        print(f"Quote mode: {report.quote_mode}")
        print(f"Duration: {report.duration_seconds:.1f} seconds")
        print(f"Audit dir: {report.audit_dir}")
        print(f"Summary path: {report.summary_path}")
        for symbol_report in report.symbols:
            print(
                f"{symbol_report.symbol}/{symbol_report.exchange}: "
                f"{symbol_report.successful_polls}/{symbol_report.attempted_polls} quotes ok, "
                f"{symbol_report.failed_polls} failed, "
                f"avg latency {symbol_report.average_latency_ms:.1f} ms, "
                f"local stale {symbol_report.local_stale_events}, "
                f"exchange stale {symbol_report.exchange_stale_events}"
            )
    return 0 if report.total_quotes > 0 else 1


def _build_shadow_executor(
    *,
    audit_log: DurableAuditLog,
    paper_broker: PaperBroker,
) -> ShadowExecutor:
    engine = ExecutionEngine(
        broker=paper_broker,
        risk_gateway=RiskGateway(limits=RiskLimits(max_position_pct=0.50)),
        position_tracker=PositionTracker(),
        order_manager=OrderManager(audit_log=audit_log),
        cost_engine=CostEngine(),
        audit_log=audit_log,
    )
    return ShadowExecutor(engine, paper_broker, audit_log=audit_log)


def _write_summary(*, report: ShadowObservationReport, state_dir: Path | str) -> Path:
    output_dir = Path(state_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"shadow-quote-observe-{report.started_at.strftime('%Y%m%dT%H%M%SZ')}.json"
    path = output_dir / filename
    path.write_text(json.dumps(asdict(report), indent=2, default=_json_default) + "\n")
    return path


def _sanitize_quote_snapshot(quote: dict[str, Any]) -> dict[str, Any]:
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
        key: value
        for key, value in quote.items()
        if key in preferred_keys and value is not None
    }
    if selected:
        return selected
    return {key: value for key, value in list(quote.items())[:5]}


def _parse_quote_timestamp(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _ensure_utc(value)
    if not isinstance(value, str):
        return None

    text = value.strip()
    with suppress(ValueError):
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_IST)
        return parsed.astimezone(UTC)

    for fmt in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        with suppress(ValueError):
            return datetime.strptime(text, fmt).replace(tzinfo=_IST).astimezone(UTC)
    return None


def _exchange_age_seconds(observed_at: datetime, exchange_time: datetime | None) -> float | None:
    if exchange_time is None:
        return None
    delta = observed_at - exchange_time
    return max(delta.total_seconds(), 0.0)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _coerce_exchange(value: str) -> Any:
    from light.core.types import Exchange

    return Exchange(value.upper())


def _stale_key(symbol: str, exchange: str) -> str:
    return f"{symbol.upper()}:{exchange.upper()}"


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


def _average(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    return value
