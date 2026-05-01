<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Risk Gateway & Pre-Trade Checks

| Field | Value |
|-------|-------|
| **ID** | M-13 |
| **Phase** | 2 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 10.2 — Risk Gateway; Section 14.4 — Hard Limits |
| **Status** | `[ ]` Not Started |

## Purpose

Pre-trade risk checks that gate every order before it reaches the broker. Prevents position concentration, exposure breaches, and runaway strategies. If the gateway rejects, the order never leaves the system.

## Scope

### In Scope
- Pre-trade checks: position limits, exposure limits, order size limits
- Configurable limits per strategy and at portfolio level via TOML
- Reject with reason (which rule violated, current value vs limit)
- Logging of all rejections with full context
- Default limits: max position 20%, max gross exposure 200%, max net long 100%, max daily turnover 100%

### Out of Scope (Deferred)
- Sector exposure caps (Phase 4, M-21)
- Margin utilization checks (Phase 4)
- Factor exposure limits (Phase 4+)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-11: Position Tracker | Current exposure for checks | Hard |
| M-04: Cost Engine | Pre-trade cost estimation | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-15: Execution Engine | Orders pass through gateway | Hard |

## Key Design Decisions

1. **Every order passes through** — no bypass path.
2. **Reject with reason** — log which rule violated with current_value and limit_value.
3. **Stateless** — reads current state from PositionTracker. No internal state.
4. **Conservative defaults** — start tight, loosen based on evidence.

## Acceptance Criteria

- [ ] Order exceeding position limit rejected with correct reason
- [ ] Order within all limits approved
- [ ] Multiple limit types checked simultaneously
- [ ] Rejection logged with full context
- [ ] Config changes don't require code changes (TOML)
- [ ] Track rejection rate (if > 20%, limits may be miscalibrated)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Risk gateway design | 10.2 | Pre-trade check architecture |
| Hard limits table | 14.4 | Specific limit values |
