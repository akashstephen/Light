# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Telegram alerting — sends trading alerts and accepts commands."""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.request import Request, urlopen

from light.core.types import AlertLevel

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class Alert:
    """A single alert message."""

    level: AlertLevel
    category: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc),  # noqa: UP017
    )


class TelegramClient:
    """Sends messages via Telegram Bot API.

    Rate-limited to 30 messages/second (Telegram API limit).
    INFO alerts are batched; CRITICAL and WARNING are sent immediately.
    """

    BASE_URL = "https://api.telegram.org/bot{token}/{method}"

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        rate_limit_per_sec: int = 30,
        batch_interval_sec: int = 3600,
        http_sender: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.rate_limit_per_sec = rate_limit_per_sec
        self.batch_interval_sec = batch_interval_sec
        self._send_timestamps: deque[float] = deque()
        self._info_queue: list[Alert] = []
        self._last_batch_time = time.monotonic()
        self._http_sender = http_sender or self._default_http_sender
        self.logger = logging.getLogger("light.telegram")

    def send_alert(self, alert: Alert) -> bool:
        """Send an alert. CRITICAL/WARNING go immediately; INFO is batched.

        Returns True if sent (or queued for batch), False on failure.
        """
        if alert.level == AlertLevel.INFO:
            self._info_queue.append(alert)
            self._maybe_flush_batch()
            return True

        text = self._format_alert(alert)
        retries = 3 if alert.level == AlertLevel.CRITICAL else 0
        return self._send_message(text, max_retries=retries)

    def flush_batch(self) -> bool:
        """Force-send all queued INFO alerts as a single summary."""
        if not self._info_queue:
            return True

        lines = [f"📊 *Info Summary* ({len(self._info_queue)} alerts)\n"]
        for alert in self._info_queue:
            lines.append(f"• [{alert.category}] {alert.message}")

        self._info_queue.clear()
        self._last_batch_time = time.monotonic()
        return self._send_message("\n".join(lines))

    def send_raw(self, text: str) -> bool:
        """Send a raw text message (for commands, status responses)."""
        return self._send_message(text)

    @property
    def pending_batch_count(self) -> int:
        """Number of INFO alerts waiting to be batched."""
        return len(self._info_queue)

    def _maybe_flush_batch(self) -> None:
        """Auto-flush if batch interval has elapsed."""
        elapsed = time.monotonic() - self._last_batch_time
        if elapsed >= self.batch_interval_sec:
            self.flush_batch()

    def _format_alert(self, alert: Alert) -> str:
        """Format alert with Telegram markdown."""
        emoji = {
            AlertLevel.CRITICAL: "🚨",
            AlertLevel.WARNING: "⚠️",
            AlertLevel.INFO: "ℹ️",  # noqa: RUF001
        }
        level_emoji = emoji.get(alert.level, "")

        lines = [
            f"{level_emoji} *{alert.level.value}: {alert.category}*",
            f"{alert.message}",
        ]
        if alert.context:
            for k, v in alert.context.items():
                lines.append(f"  `{k}`: {v}")
        lines.append(f"_{alert.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}_")
        return "\n".join(lines)

    def _send_message(self, text: str, *, max_retries: int = 0) -> bool:
        """Send via Telegram Bot API with rate limiting.

        Critical messages should use max_retries > 0.
        """
        self._enforce_rate_limit()

        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "Markdown",
        }

        for attempt in range(max_retries + 1):
            try:
                self._http_sender(
                    self.BASE_URL.format(token=self.bot_token, method="sendMessage"),
                    payload,
                )
                self._send_timestamps.append(time.monotonic())
                return True
            except Exception:
                if attempt < max_retries:
                    backoff = 2 ** attempt
                    self.logger.warning(
                        "Telegram send failed (attempt %d/%d), retrying in %ds",
                        attempt + 1, max_retries + 1, backoff,
                    )
                    time.sleep(backoff)
                else:
                    self.logger.exception(
                        "Failed to send Telegram message after %d attempts",
                        attempt + 1,
                    )
        return False

    def _enforce_rate_limit(self) -> None:
        """Simple sliding-window rate limiter."""
        now = time.monotonic()
        while self._send_timestamps and now - self._send_timestamps[0] > 1.0:
            self._send_timestamps.popleft()

        if len(self._send_timestamps) >= self.rate_limit_per_sec:
            sleep_time = 1.0 - (now - self._send_timestamps[0])
            if sleep_time > 0:
                time.sleep(sleep_time)

    @staticmethod
    def _default_http_sender(url: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Send HTTP POST to Telegram API."""
        data = json.dumps(payload).encode("utf-8")
        req = Request(url, data=data, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]


class AlertDispatcher:
    """Routes system events to Telegram alerts.

    Usage::

        dispatcher = AlertDispatcher(telegram_client)
        dispatcher.on_kill_switch("Manual trigger", 5)
        dispatcher.on_order_rejected("ORD-001", "Insufficient margin")
    """

    def __init__(self, client: TelegramClient) -> None:
        self.client = client

    def on_kill_switch(self, reason: str, positions_closed: int) -> bool:
        """Alert when kill switch is activated."""
        return self.client.send_alert(Alert(
            level=AlertLevel.CRITICAL,
            category="KILL_SWITCH",
            message=f"Kill switch activated: {reason}. Closed {positions_closed} positions.",
        ))

    def on_broker_outage(self, error: str) -> bool:
        """Alert when broker connection is lost."""
        return self.client.send_alert(Alert(
            level=AlertLevel.CRITICAL,
            category="BROKER_OUTAGE",
            message=f"Broker connection lost: {error}",
        ))

    def on_order_rejected(self, order_id: str, reason: str) -> bool:
        """Alert when an order is rejected."""
        return self.client.send_alert(Alert(
            level=AlertLevel.WARNING,
            category="ORDER_REJECTED",
            message=f"Order {order_id} rejected: {reason}",
        ))

    def on_risk_limit_breached(self, rule: str, current: float, limit: float) -> bool:
        """Alert when a risk limit is breached."""
        return self.client.send_alert(Alert(
            level=AlertLevel.WARNING,
            category="RISK_LIMIT",
            message=f"Risk limit breached: {rule}",
            context={"current": current, "limit": limit},
        ))

    def on_reconciliation_mismatch(
        self, expected: dict[str, Any], actual: dict[str, Any]
    ) -> bool:
        """Alert when position reconciliation finds mismatches."""
        return self.client.send_alert(Alert(
            level=AlertLevel.WARNING,
            category="RECONCILIATION",
            message="Position mismatch detected",
            context={"expected": str(expected), "actual": str(actual)},
        ))

    def on_daily_pnl(self, pnl: float, return_pct: float) -> bool:
        """Info alert with daily P&L summary."""
        return self.client.send_alert(Alert(
            level=AlertLevel.INFO,
            category="DAILY_PNL",
            message=f"Daily P&L: ₹{pnl:,.2f} ({return_pct:+.2f}%)",
        ))

    def on_trade_executed(self, symbol: str, side: str, qty: int, price: float) -> bool:
        """Info alert when a trade is executed."""
        return self.client.send_alert(Alert(
            level=AlertLevel.INFO,
            category="TRADE",
            message=f"{side} {qty} {symbol} @ ₹{price:,.2f}",
        ))
