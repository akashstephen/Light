<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Telegram Alerting

| Field | Value |
|-------|-------|
| **ID** | M-14 |
| **Phase** | 2 |
| **Priority** | P2 Parallel (independent) |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 16.13 — Alerting Architecture |
| **Status** | `[ ]` Not Started |

## Purpose

Telegram bot for critical operational alerts. Your lifeline when not watching the system. Free, instant, works on phone.

## Scope

### In Scope
- Telegram Bot API integration
- Alert levels: CRITICAL (immediate), WARNING (attention needed), INFO (daily summary batch)
- Categories: KILL_SWITCH, BROKER_OUTAGE, ORDER_REJECTION, RECONCILIATION_MISMATCH, SESSION_EXPIRY, DAILY_PNL, DRAWDOWN_BREACH, TRADE_EXECUTED, SYSTEM_ERROR
- Command interface: /status, /positions, /pnl, /kill
- Rate limiting (max 30 msgs/sec per Telegram API)
- All alerts logged locally regardless of delivery status

### Out of Scope (Deferred)
- Email notifications
- Slack integration
- Mobile push notifications beyond Telegram

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | Standalone — just needs a bot token | — |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-12: Kill Switch | Telegram trigger for kill | Soft |
| M-15: Execution Engine | Alert on errors | Soft |
| M-16: Live Trading | Operational alerts | Soft |

## Key Design Decisions

1. **Telegram Bot API** — free, instant, no infrastructure.
2. **Alert levels control urgency** — CRITICAL immediate, INFO batched daily.
3. **Command interface** — /status, /positions, /pnl enable monitoring from phone.
4. **Bot token in env var** — never in code.

## Acceptance Criteria

- [ ] Bot sends messages to configured chat ID
- [ ] CRITICAL alerts send immediately
- [ ] INFO alerts batch into daily summary
- [ ] /status command returns system state
- [ ] /kill command triggers kill switch
- [ ] Messages formatted with Telegram markdown
- [ ] All alerts logged locally (survives Telegram outage)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Alerting architecture | 16.13 | Alert design, categories |
| Phase 2 scope | 17.3.1 | Telegram in build list |
