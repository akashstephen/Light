# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Telegram alerting module."""

from __future__ import annotations

from typing import Any
from urllib.error import URLError

import pytest

from light.alerts.telegram import Alert, AlertDispatcher, TelegramClient
from light.core.types import AlertLevel

# ── Fake HTTP Sender ─────────────────────────────────────────────────────────


class FakeHTTPSender:
    """Captures sent messages instead of calling Telegram API."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.should_fail = False

    def __call__(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.should_fail:
            raise URLError("Connection refused")
        self.sent.append((url, payload))
        return {"ok": True}


@pytest.fixture
def fake_sender() -> FakeHTTPSender:
    return FakeHTTPSender()


@pytest.fixture
def client(fake_sender: FakeHTTPSender) -> TelegramClient:
    return TelegramClient(
        bot_token="TEST_TOKEN",
        chat_id="12345",
        http_sender=fake_sender,
    )


@pytest.fixture
def dispatcher(client: TelegramClient) -> AlertDispatcher:
    return AlertDispatcher(client)


# ── TelegramClient Tests ────────────────────────────────────────────────────


class TestTelegramClient:
    def test_sends_critical_immediately(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        alert = Alert(level=AlertLevel.CRITICAL, category="TEST", message="critical msg")
        result = client.send_alert(alert)

        assert result is True
        assert len(fake_sender.sent) == 1
        assert "critical msg" in fake_sender.sent[0][1]["text"]

    def test_sends_warning_immediately(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        alert = Alert(level=AlertLevel.WARNING, category="TEST", message="warning msg")
        result = client.send_alert(alert)

        assert result is True
        assert len(fake_sender.sent) == 1
        assert "warning msg" in fake_sender.sent[0][1]["text"]

    def test_queues_info_for_batch(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        alert = Alert(level=AlertLevel.INFO, category="TEST", message="info msg")
        result = client.send_alert(alert)

        assert result is True
        assert len(fake_sender.sent) == 0
        assert client.pending_batch_count == 1

    def test_flush_batch_sends_summary(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        client.send_alert(Alert(level=AlertLevel.INFO, category="CAT1", message="msg1"))
        client.send_alert(Alert(level=AlertLevel.INFO, category="CAT2", message="msg2"))

        result = client.flush_batch()

        assert result is True
        assert len(fake_sender.sent) == 1
        text = fake_sender.sent[0][1]["text"]
        assert "Info Summary" in text
        assert "2 alerts" in text
        assert "[CAT1] msg1" in text
        assert "[CAT2] msg2" in text
        assert client.pending_batch_count == 0

    def test_flush_batch_empty_returns_true(self, client: TelegramClient) -> None:
        assert client.flush_batch() is True

    def test_auto_flush_on_interval(self, fake_sender: FakeHTTPSender) -> None:
        client = TelegramClient(
            bot_token="TEST_TOKEN",
            chat_id="12345",
            http_sender=fake_sender,
            batch_interval_sec=0,
        )
        # Force _last_batch_time to be in the past so interval is exceeded
        client._last_batch_time = 0.0

        client.send_alert(Alert(level=AlertLevel.INFO, category="TEST", message="auto"))

        assert len(fake_sender.sent) == 1
        assert "Info Summary" in fake_sender.sent[0][1]["text"]
        assert client.pending_batch_count == 0

    def test_format_includes_emoji_and_level(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        alert = Alert(level=AlertLevel.CRITICAL, category="TEST", message="boom")
        client.send_alert(alert)

        text = fake_sender.sent[0][1]["text"]
        assert "🚨" in text
        assert "CRITICAL" in text

    def test_format_includes_context(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        alert = Alert(
            level=AlertLevel.WARNING,
            category="RISK",
            message="limit hit",
            context={"current": 100, "limit": 50},
        )
        client.send_alert(alert)

        text = fake_sender.sent[0][1]["text"]
        assert "`current`" in text
        assert "100" in text
        assert "`limit`" in text
        assert "50" in text

    def test_returns_false_on_send_failure(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        fake_sender.should_fail = True
        alert = Alert(level=AlertLevel.CRITICAL, category="TEST", message="fail")
        result = client.send_alert(alert)

        assert result is False

    def test_rate_limit_tracks_timestamps(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        for _ in range(5):
            client.send_alert(
                Alert(level=AlertLevel.CRITICAL, category="TEST", message="msg")
            )

        assert len(client._send_timestamps) == 5

    def test_pending_batch_count(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        assert client.pending_batch_count == 0

        client.send_alert(Alert(level=AlertLevel.INFO, category="A", message="1"))
        assert client.pending_batch_count == 1

        client.send_alert(Alert(level=AlertLevel.INFO, category="B", message="2"))
        assert client.pending_batch_count == 2

        client.flush_batch()
        assert client.pending_batch_count == 0

    def test_send_raw_message(
        self, client: TelegramClient, fake_sender: FakeHTTPSender
    ) -> None:
        result = client.send_raw("Hello, world!")

        assert result is True
        assert len(fake_sender.sent) == 1
        assert fake_sender.sent[0][1]["text"] == "Hello, world!"
        assert fake_sender.sent[0][1]["parse_mode"] == "Markdown"


# ── AlertDispatcher Tests ───────────────────────────────────────────────────


class TestAlertDispatcher:
    def test_kill_switch_sends_critical(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_kill_switch("Manual trigger", 5)

        assert result is True
        assert len(fake_sender.sent) == 1
        text = fake_sender.sent[0][1]["text"]
        assert "CRITICAL" in text
        assert "Kill switch activated" in text
        assert "Manual trigger" in text
        assert "5 positions" in text

    def test_broker_outage_sends_critical(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_broker_outage("Timeout")

        assert result is True
        assert len(fake_sender.sent) == 1
        text = fake_sender.sent[0][1]["text"]
        assert "CRITICAL" in text
        assert "Broker connection lost" in text

    def test_order_rejected_sends_warning(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_order_rejected("ORD-001", "Insufficient margin")

        assert result is True
        assert len(fake_sender.sent) == 1
        text = fake_sender.sent[0][1]["text"]
        assert "WARNING" in text
        assert "ORD-001" in text
        assert "Insufficient margin" in text

    def test_daily_pnl_queued_as_info(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_daily_pnl(15000.50, 1.25)

        assert result is True
        assert len(fake_sender.sent) == 0
        assert dispatcher.client.pending_batch_count == 1

    def test_trade_executed_queued_as_info(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_trade_executed("RELIANCE", "BUY", 100, 2500.75)

        assert result is True
        assert len(fake_sender.sent) == 0
        assert dispatcher.client.pending_batch_count == 1

    def test_risk_limit_includes_context(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        result = dispatcher.on_risk_limit_breached("max_position", 150.0, 100.0)

        assert result is True
        text = fake_sender.sent[0][1]["text"]
        assert "Risk limit breached" in text
        assert "150" in text
        assert "100" in text

    def test_reconciliation_includes_details(
        self, dispatcher: AlertDispatcher, fake_sender: FakeHTTPSender
    ) -> None:
        expected = {"RELIANCE": 100}
        actual = {"RELIANCE": 95}
        result = dispatcher.on_reconciliation_mismatch(expected, actual)

        assert result is True
        text = fake_sender.sent[0][1]["text"]
        assert "Position mismatch detected" in text
        assert "RELIANCE" in text
