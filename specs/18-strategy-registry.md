<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Strategy Registry

| Field | Value |
|-------|-------|
| **ID** | M-18 |
| **Phase** | 3 |
| **Priority** | P2 Parallel |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 15.6 — Model/Strategy Registry |
| **Status** | `[ ]` Not Started |

## Purpose

Registry tracking strategy lifecycle from research through deployment to retirement. JSON files in git for Phase 3; upgrades to SQLite in Phase 4. Links each strategy to its hypothesis, experiment, deployment config, and performance data.

## Scope

### In Scope
- Strategy entry: ID, hypothesis_id, status, capital allocation, deployment date, config
- Lifecycle: research → paper → live → scaling → degrading → retired
- JSON files in `registry/strategies/` versioned in git
- Links to hypothesis and experiment IDs
- Query by status

### Out of Scope (Deferred)
- SQLite backend (Phase 4)
- Automated promotion/demotion
- Performance metric aggregation

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-07: Hypothesis Registry | Promoted hypotheses | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-19: Postmortem Framework | Strategy context | Soft |
| M-32: Strategy Cemetery | Retired strategies | Hard |

## Acceptance Criteria

- [ ] Strategy registry entry created for first live strategy
- [ ] Lifecycle transitions tracked correctly
- [ ] Links to hypothesis ID and experiment ID work
- [ ] Queryable by status (paper, live, retired)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Strategy registry design | 15.6 | Registry structure |
| Promotion criteria | 15.7-15.8 | Research → Paper → Live gates |
