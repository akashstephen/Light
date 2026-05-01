<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Order Manager & State Machine

| Field | Value |
|-------|-------|
| **ID** | M-10 |
| **Phase** | 2 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 10.5-10.7 — Order State Machine, Idempotency, Placement Flow |
| **Status** | `[ ]` Not Started |

## Purpose

Manages the lifecycle of every order from creation to terminal state. Implements the order state machine, ensures idempotency (no duplicate orders on retry), and provides a clean interface between strategy logic and broker execution.

## Scope

### In Scope
- Order state machine: CREATED → SUBMITTED → PLACED → FILLED | CANCELLED | REJECTED | EXPIRED
- Idempotency keys (strategy_id + signal_id + date → unique key)
- Duplicate detection: same idempotency key rejected locally before reaching broker
- State transition logging with timestamps to order ledger
- Active order tracking and querying
- Immutable order snapshots (state changes create new records)

### Out of Scope (Deferred)
- Partial fill handling (treat as full fill in Phase 2; proper handling Phase 3)
- Modify/amend orders (cancel and resubmit instead)
- Multi-leg order management

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-09: Breeze Adapter | Submits orders to broker | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-11: Position Tracker | Fill events update positions | Hard |
| M-15: Execution Engine | Orchestrates order flow | Hard |

## Key Design Decisions

1. **Idempotency keys**: Every order gets a unique key from `f"{strategy_id}:{signal_id}:{date}"`. Duplicate key → reject locally, never reaches broker.
2. **Strict state machine**: Invalid transitions raise errors, not silently ignored. All transitions logged.
3. **Orders are immutable**: State changes create new snapshots. History preserved.
4. **Order ledger**: Every state change persisted to `logs/orders/` as JSON lines.

## Acceptance Criteria

- [ ] State machine handles all valid transitions correctly
- [ ] Invalid transition raises error (e.g., FILLED → CANCELLED)
- [ ] Duplicate order with same idempotency key rejected locally
- [ ] All state transitions logged with timestamps
- [ ] Active orders queryable by strategy ID
- [ ] Order ledger persists to disk

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Broker returns unexpected status values | MEDIUM | Map all Breeze statuses to internal enum. Log unknown statuses as errors. |
| Partial fill handling complexity | MEDIUM | Phase 2: treat partial fills as full. Proper handling in Phase 3. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Order state machine | 10.5 | State diagram, transitions |
| Idempotency | 10.6 | Duplicate prevention design |
| Order placement flow | 10.7 | End-to-end flow |
