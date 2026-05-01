<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Kill Switch & Circuit Breakers

| Field | Value |
|-------|-------|
| **ID** | M-12 |
| **Phase** | 2 |
| **Priority** | P2 Parallel (independent) |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 10.10 — Kill Switch; Section 20.9 — Kill Switch Policy |
| **Status** | `[ ]` Not Started |

## Purpose

Emergency mechanism to flatten all positions and halt all trading within 30 seconds. Non-negotiable before any live trading. Must work even when other system components are broken — connects to broker directly, not through the execution engine.

## Scope

### In Scope
- Manual trigger: CLI command (`python -m light.kill`)
- Telegram trigger: `/kill` command
- Programmatic trigger: from circuit breakers
- Sequence: cancel all open orders → close all positions with market orders
- Kill state persisted to disk (survives restart)
- Deactivation requires explicit override code
- Full logging: timestamp, reason, positions closed, errors

### Out of Scope (Deferred)
- Automatic circuit breakers based on PnL (Phase 3, M-16)
- Gradual position reduction (kill switch is all-or-nothing)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | Needs only BrokerInterface protocol from M-09 core | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| Paper Trading Milestone | Must be tested before paper | Hard |
| M-16: Live Trading Ops | Safety prerequisite | Hard |

### Can Build In Parallel With
- Everything

## Key Design Decisions

1. **Independent of main system**: Connects to broker directly. Works even if execution engine is crashed.
2. **Cancel first, then close**: Cancel all open orders before closing positions. Prevents new fills during flatten.
3. **Persisted state**: Kill switch active flag written to disk. System restart doesn't accidentally resume.
4. **Deliberate deactivation**: Requires override code to prevent accidental resume.

## Acceptance Criteria

- [ ] All positions flattened within 30 seconds (tested with paper positions)
- [ ] All open orders cancelled before position close
- [ ] Kill state persisted — restart shows kill switch still active
- [ ] CLI trigger works: `python -m light.kill`
- [ ] Telegram trigger works: `/kill`
- [ ] Deactivation requires override code
- [ ] Full log of actions taken during kill

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Kill switch design | 10.10 | Architecture and policy |
| Kill switch policy artifact | 20.9 | Concrete policy document |
| Crisis runbook | 20.14 | When to activate |
