<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Dashboard — Execution & Portfolio (Streamlit)

| Field | Value |
|-------|-------|
| **ID** | M-17 |
| **Phase** | 3 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 16.5-16.6 — Portfolio & Execution Dashboards |
| **Status** | `[ ]` Not Started |

## Purpose

Streamlit dashboards for live execution monitoring. Execution dashboard shows orders, fills, latency, fill quality. Portfolio dashboard shows PnL, exposure, drawdown, position diff, live-vs-paper-vs-backtest overlay. Broker health indicator. Daily automated health report.

## Scope

### In Scope
- Execution dashboard: current orders, recent fills, fill latency histogram, slippage distribution
- Portfolio dashboard: equity curve (live + paper + backtest overlay), positions, drawdown, exposure
- Broker health: connection status, API latency, last heartbeat
- Fill quality tracking: actual slippage vs expected
- Daily health report via Telegram
- Live-vs-paper divergence chart

### Out of Scope (Deferred)
- Grafana migration (Phase 4, M-25)
- Strategy health scoring dashboard (Phase 4, M-24)
- Options Greeks dashboard (Phase 5)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-11: Position Tracker | Position data | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-25: Observability Grafana | Migrates from Streamlit | Soft |

## Acceptance Criteria

- [ ] Execution dashboard shows current orders and recent fills
- [ ] Portfolio dashboard shows equity curve with live + paper + backtest overlay
- [ ] Broker health indicator visible
- [ ] Fill quality metrics (slippage distribution) displayed
- [ ] Daily health report sent via Telegram automatically

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Portfolio dashboard | 16.5 | KPIs and structure |
| Execution dashboard | 16.6 | Order and fill metrics |
| Phase 3 scope | 17.4.1 | Dashboard requirements |
