<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Strategy Health Scoring

| Field | Value |
|-------|-------|
| **ID** | M-24 |
| **Phase** | 4 |
| **Priority** | P2 Parallel |
| **Effort** | 1 week |
| **Architecture Refs** | Section 14.13 — Drawdown Management, Section 16 — Observability |
| **Status** | `[ ]` Not Started |

## Purpose

Continuous health scoring for each live strategy. Combines multiple signals (Sharpe decay, drawdown depth, live-vs-backtest divergence, fill quality degradation) into a composite health score. Drives automated scaling decisions and flags strategies for review or retirement.

## Scope

### In Scope
- Composite health score (0-100) per strategy, updated daily
- Input signals: rolling Sharpe (30d, 60d), drawdown from peak, live-vs-paper PnL divergence, cost model drift, win rate trend
- Thresholds: healthy (>70), watch (40-70), degrading (<40), dead (<20)
- Health check interval: 60 seconds during market hours (architecture spec)
- Alert on state transitions (healthy→watch, watch→degrading)
- Health history stored for trend analysis

### Out of Scope (Deferred)
- Per-regime health scoring (Phase 6, requires regime detection)
- Automated promotion/demotion based on health score
- ML-based health prediction

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-20: Multi-Strategy Portfolio | Per-strategy performance data | Hard |
| M-11: Position Tracker | Live position and PnL data | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-25: Observability (Grafana) | Health scores for dashboards | Soft |

## Acceptance Criteria

- [ ] Health score computed for each live strategy
- [ ] State transitions (healthy → watch → degrading) trigger alerts
- [ ] Health score history persisted and queryable
- [ ] Degrading strategy flagged for manual review

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Strategy health in monitoring | 16 | Health check intervals and KPIs |
| Drawdown management tiers | 14.13 | L1/L2/L3 response pipeline |
| Strategy lifecycle | 15.6 | Status transitions tied to health |
