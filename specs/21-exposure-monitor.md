<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Exposure Monitor

| Field | Value |
|-------|-------|
| **ID** | M-21 |
| **Phase** | 4 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 14.4 — Hard Limits |
| **Status** | `[ ]` Not Started |

## Purpose

Real-time monitoring of portfolio exposure across all dimensions: gross, net, sector, instrument, margin. Enforces hard limits and triggers alerts at warning thresholds.

## Scope

### In Scope
- Hard limits: max gross 200%, max net long 100%, max net short 50%, max sector 30%
- Alert at 80% of limit, block at 100%
- Margin utilization tracking
- Sector classification mapping

### Out of Scope (Deferred)
- Factor exposure monitoring
- Dynamic limit adjustment

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-20: Multi-Strategy Portfolio | Portfolio state | Hard |

## Acceptance Criteria

- [ ] Exposure computed correctly across gross, net, sector dimensions
- [ ] Alert fires at 80% of limit threshold
- [ ] Order blocked at 100% of limit
- [ ] Margin utilization tracked

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Hard exposure limits | 14.4 | Specific values and rationale |
