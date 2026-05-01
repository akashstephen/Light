<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Execution Engine (Paper & Live)

| Field | Value |
|-------|-------|
| **ID** | M-15 |
| **Phase** | 2 |
| **Priority** | P1 Critical Path |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 10.2, 10.7, 10.11 — Orchestrator, Flow, Lifecycle |
| **Status** | `[~]` Hardened |

## Purpose

Orchestrates the full execution pipeline: receives signals from strategies, routes through risk gateway, submits to broker via order manager, tracks fills, updates positions, triggers alerts. The glue connecting research output to market execution. Paper and live modes use identical code paths — only the broker adapter differs.

## Scope

### In Scope
- Signal → Risk Gateway → Order Manager → Broker → Fill → Position Update → Alert
- Paper trading mode (same code path, different broker adapter or simulated fills)
- Daily startup: authenticate, health check, load state
- Daily shutdown: reconcile, report PnL, persist state, send summary
- Full audit logging of every decision point
- Execution modes: PAPER, LIVE, DRY_RUN

### Out of Scope (Deferred)
- Multi-strategy orchestration (Phase 4, M-20)
- Intraday signal processing
- Algorithmic execution (TWAP, VWAP)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-10: Order Manager | Order submission | Hard |
| M-11: Position Tracker | Position state | Hard |
| M-13: Risk Gateway | Pre-trade checks | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-16: Live Trading Ops | Extends with live-specific logic | Hard |
| Paper Trading Milestone | End-to-end pipeline | Hard |

## Key Design Decisions

1. **Paper-live parity**: Paper mode uses identical code path as live. Only the broker adapter differs. If paper has ANY different code path, fix immediately.
2. **Daily lifecycle**: Startup (auth, health, load state) and shutdown (reconcile, report, persist) are explicit operations, not implicit.
3. **Audit trail**: Every signal received, every risk check result, every order submitted, every fill received, and every reconciliation run should be durably logged.
4. **Dependency injection**: All components (broker, risk gateway, position tracker, alerter) injected. Easy to test, easy to swap.

## Acceptance Criteria

- [ ] End-to-end paper trade: signal → risk check → order → fill → position update → alert
- [ ] Paper and live use identical code path (verified by code review)
- [ ] Daily startup runs all health checks and reports pass/fail
- [ ] Daily shutdown reconciles and sends Telegram summary
- [x] Audit log captures every decision point through the shared durable event stream
- [x] Recovery can rebuild orders, fills, and risk counters from append-only audit state before broker reconciliation
- [ ] DRY_RUN mode logs what would happen without placing orders

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Execution orchestrator | 10.2 | Module responsibilities |
| Order placement flow | 10.7 | End-to-end sequence |
| Daily lifecycle | 10.11 | Startup/shutdown procedures |
