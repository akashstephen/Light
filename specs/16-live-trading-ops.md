<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Live Trading Operations

| Field | Value |
|-------|-------|
| **ID** | M-16 |
| **Phase** | 3 |
| **Priority** | P1 Critical Path |
| **Effort** | 1-2 weeks |
| **Architecture Refs** | Section 10.11-10.12, 17.4 — Daily Lifecycle, Disaster Recovery, Phase 3 |
| **Status** | `[~]` In Progress |

## Purpose

Extends paper trading to live trading with real capital. Adds GTT safety stops, circuit breakers, stale quote detection, disaster recovery, 30-minute reconciliation, and live fill calibration against paper/backtest expectations.

## Scope

### In Scope
- Live order placement through Breeze (real money)
- Shadow execution capture against live-seeded quotes before any live-capital rollout
- Paper → Live gate checklist completion
- Minimum capital allocation (1 lot or INR 5L)
- GTT orders as broker-side safety stops
- Circuit breaker: auto-pause on 3 consecutive losses
- Stale quote detection (halt if last quote > 60s old)
- Disaster recovery with state recovery from disk plus durable audit replay
- 30-minute reconciliation frequency
- Calibration: compare live fills vs paper vs backtest assumptions
- Broker request/response truth mirrored into the durable audit spine
- Paper-to-live degradation factor computation

### Out of Scope (Deferred)
- Multiple live strategies simultaneously (Phase 4)
- Capital scaling beyond minimum (Phase 4)
- Intraday strategies (Phase 5)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-15: Execution Engine | Paper trading pipeline | Hard |
| M-06: Walk-Forward | Strategy must pass validation | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-24: Strategy Health Scoring | Live performance data | Hard |
| M-33: Online Cost Calibration | Live fill data | Hard |

## Acceptance Criteria

- [ ] Live orders placed through Breeze (real money)
- [ ] 30+ trading days with zero SEV-1 incidents
- [ ] Reconciliation 100% match all trading days
- [ ] Kill switch dry-run during market hours
- [ ] Live Sharpe > 0 (positive after costs)
- [ ] Cost model recalibrated: actual vs modeled within 30%
- [ ] Slippage model recalibrated: actual vs modeled within 50%
- [ ] Survived 1+ high-volatility day (VIX > 20)
- [x] Shadow execution can capture predicted fills and later compare broker outcomes in the durable audit stream
- [x] Protective orders persist broker-native IDs/status and reconcile known state after recovery
- [x] Reconciliation mismatch auto-pauses the live session by default
- [x] Fill calibration drift can pause the session and emit durable calibration evidence
- [x] Broker API request/response events can be mirrored into the durable audit spine
- [x] Restart recovery replays durable audit state and fails closed to `PAUSED` / `KILLED` on mismatch

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Daily lifecycle | 10.11 | Startup/shutdown operations |
| Disaster recovery | 10.12 | State recovery procedures |
| Phase 3 scope | 17.4 | Full build list and exit criteria |
| Crisis runbook | 20.14 | Emergency procedures |
