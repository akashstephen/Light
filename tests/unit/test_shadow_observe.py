# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for shadow quote observation tooling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import light.data.breeze_historical as breeze_historical
from light.core.errors import BrokerError
from light.execution.shadow_observe import run_shadow_quote_observation


class FakeClock:
    """Controllable monotonic + wall clock pair for observation tests."""

    def __init__(self, start: datetime | None = None) -> None:
        self._start = start or datetime(2026, 4, 3, 9, 15, tzinfo=UTC)
        self._elapsed = 0.0

    def monotonic(self) -> float:
        return self._elapsed

    def sleep(self, seconds: float) -> None:
        self._elapsed += seconds

    def now(self) -> datetime:
        return self._start + timedelta(seconds=self._elapsed)


class FakeAdapter:
    """Minimal quote adapter for shadow-observe tests."""

    def __init__(self, quotes: list[dict[str, Any] | Exception]) -> None:
        self._quotes = list(quotes)
        self.connected = False
        self.disconnected = False

    def connect(self, credentials: dict[str, str]) -> bool:
        self.connected = bool(credentials["api_key"] and credentials["api_secret"])
        return self.connected

    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]:
        if not self._quotes:
            return {
                "symbol": symbol,
                "exchange": exchange,
                "last": 2500.0,
                "bid": 2499.0,
                "ask": 2501.0,
                "timestamp": "2026-04-03T09:15:00+00:00",
            }
        item = self._quotes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def disconnect(self) -> None:
        self.disconnected = True


@pytest.fixture(autouse=True)
def isolate_default_breeze_env_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    monkeypatch.setattr(
        breeze_historical,
        "DEFAULT_BREEZE_USER_ENV_FILE",
        tmp_path / "missing-user-breeze.env",
    )
    monkeypatch.setattr(
        breeze_historical,
        "DEFAULT_BREEZE_ENV_FILE",
        tmp_path / "missing-system-breeze.env",
    )


def _environ() -> dict[str, str]:
    return {
        "BREEZE_API_KEY": "key",
        "BREEZE_API_SECRET": "secret",
        "BREEZE_API_SESSION": "api-session",
    }


def test_shadow_quote_observation_records_successful_polls(tmp_path: Any) -> None:
    clock = FakeClock()
    adapter = FakeAdapter(
        [
            {
                "last": 2500.0,
                "bid": 2499.0,
                "ask": 2501.0,
                "timestamp": "2026-04-03T09:15:00+00:00",
            },
            {
                "last": 2501.0,
                "bid": 2500.0,
                "ask": 2502.0,
                "timestamp": "2026-04-03T09:15:10+00:00",
            },
            {
                "last": 2502.0,
                "bid": 2501.0,
                "ask": 2503.0,
                "timestamp": "2026-04-03T09:15:20+00:00",
            },
        ]
    )

    report = run_shadow_quote_observation(
        symbols=["RELIANCE"],
        duration_seconds=21.0,
        poll_interval_seconds=10.0,
        max_stale_seconds=60.0,
        audit_dir=tmp_path / "audit",
        state_dir=tmp_path / "shadow",
        environ=_environ(),
        adapter_factory=lambda: adapter,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        wall_clock=clock.now,
    )

    assert adapter.connected is True
    assert adapter.disconnected is True
    assert report.total_cycles == 3
    assert report.total_quotes == 3
    assert report.failed_quotes == 0
    assert report.session_credential_kind == "api_session"
    assert (tmp_path / "shadow").exists()
    assert (tmp_path / "audit").exists()
    symbol_report = report.symbols[0]
    assert symbol_report.symbol == "RELIANCE"
    assert symbol_report.successful_polls == 3
    assert symbol_report.failed_polls == 0
    assert symbol_report.local_stale_events == 0
    assert symbol_report.exchange_stale_events == 0
    assert symbol_report.last_quote_snapshot["last"] == 2502.0


def test_shadow_quote_observation_flags_local_and_exchange_staleness(tmp_path: Any) -> None:
    clock = FakeClock(start=datetime(2026, 4, 3, 9, 17, tzinfo=UTC))
    adapter = FakeAdapter(
        [
            {
                "last": 2500.0,
                "bid": 2499.0,
                "ask": 2501.0,
                "timestamp": "03-Apr-2026 09:15:00",
            },
            BrokerError("Quote timeout"),
            BrokerError("Quote timeout"),
        ]
    )

    report = run_shadow_quote_observation(
        symbols=["RELIANCE"],
        duration_seconds=41.0,
        poll_interval_seconds=20.0,
        max_stale_seconds=10.0,
        audit_dir=tmp_path / "audit",
        state_dir=tmp_path / "shadow",
        environ=_environ(),
        adapter_factory=lambda: adapter,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        wall_clock=clock.now,
    )

    symbol_report = report.symbols[0]
    assert report.total_cycles == 3
    assert report.total_quotes == 1
    assert report.failed_quotes == 2
    assert symbol_report.successful_polls == 1
    assert symbol_report.failed_polls == 2
    assert symbol_report.local_stale_events >= 1
    assert symbol_report.exchange_stale_events == 1
    assert symbol_report.max_exchange_age_seconds is not None
    assert symbol_report.last_error == "Quote timeout"


def test_shadow_quote_observation_requires_symbols(tmp_path: Any) -> None:
    with pytest.raises(ValueError, match="At least one symbol"):
        run_shadow_quote_observation(
            symbols=[],
            audit_dir=tmp_path / "audit",
            state_dir=tmp_path / "shadow",
            environ=_environ(),
            adapter_factory=lambda: FakeAdapter([]),
        )
