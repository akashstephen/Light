<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Multi-Strategy Portfolio Accounting

| Field | Value |
|-------|-------|
| **ID** | M-20 |
| **Phase** | 4 |
| **Priority** | P1 Critical Path |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 14 — Portfolio Construction |
| **Status** | `[ ]` Not Started |

## Purpose

Manage multiple simultaneous live strategies as a coherent portfolio. Per-strategy capital allocation, aggregate exposure monitoring, correlation tracking, effective N computation, portfolio-level drawdown management with tiered response (L1 reduce, L2 cut, L3 kill).

## Scope

### In Scope
- Per-strategy capital allocation (equal weight initially)
- Aggregate exposure: gross, net, sector, instrument
- Pairwise correlation tracking (rolling 60-day)
- Effective N computation (diversification metric)
- Portfolio drawdown levels: L1 at -10% (reduce to 50%), L2 at -15% (reduce to 25%), L3 at -25% (kill switch)
- Capital scaling rules
- Max 40% to any single strategy

### Out of Scope (Deferred)
- Risk-parity allocation (Phase 6 — need 6+ months of data first)
- Sharpe-weighted allocation
- Regime-conditioned allocation

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-05: Backtest Engine | Portfolio-level simulation | Hard |
| M-11: Position Tracker | Aggregate position data | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-21: Exposure Monitor | Portfolio state | Hard |
| M-22: Volatility Targeting | Portfolio state for sizing | Hard |

## Acceptance Criteria

- [ ] 2-4 strategies tracked simultaneously
- [ ] Aggregate exposure computed correctly (gross, net, sector)
- [ ] Pairwise correlation matrix updated daily
- [ ] Effective N computed and reported
- [ ] Portfolio drawdown L1 trigger tested
- [ ] Capital allocation enforced per strategy (max 40%)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Portfolio philosophy | 14.1 | Design principles |
| Capital allocation | 14.5 | Allocation methods |
| Drawdown management | 14.13 | Tiered response pipeline |
| Phase 4 scope | 17.5 | Full build list |
