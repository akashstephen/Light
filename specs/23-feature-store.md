<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Feature Store

| Field | Value |
|-------|-------|
| **ID** | M-23 |
| **Phase** | 4 |
| **Priority** | P2 Parallel |
| **Effort** | 1.5 weeks |
| **Architecture Refs** | Section 7 — Data Architecture |
| **Status** | `[~]` In Progress |

## Purpose

Centralized store for pre-computed features (momentum scores, volatility estimates, options greeks, regime indicators). Compute once, re-use across experiments and live strategies. Prevents redundant computation and ensures feature consistency between backtest and live.

## Scope

### In Scope
- Feature computation pipeline (batch, daily after market close)
- Parquet-based storage with date partitioning
- Feature versioning (code hash + data hash → feature version)
- Cache invalidation on upstream data changes
- Core features: momentum (1m, 3m, 6m, 12m), volatility (Yang-Zhang 20d), sector relative strength
- Feature catalog (registry of available features with metadata)
- Point-in-time-safe feature APIs with explicit right-edge boundaries

### Out of Scope (Deferred)
- Real-time / streaming feature computation (Phase 5, requires intraday pipeline)
- ML-derived features (Phase 6)
- Feature importance tracking and auto-pruning

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-01: Data Ingestion | Clean daily bar data | Hard |
| M-02: Symbol Master | Adjusted prices, symbol mapping | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-30: Hypothesis Discovery | Feature library for signal generation | Soft |
| M-31: Alpha Genome Search | Feature primitives for genome construction | Soft |

## Acceptance Criteria

- [ ] Features computed daily after data ingestion completes
- [ ] Feature versioning tracks code + data lineage
- [ ] Backtest and live strategies read same feature store
- [ ] Core momentum and volatility features available
- [ ] Feature catalog queryable (list features, schemas, freshness)
- [x] Feature computation requires explicit `as_of` or validated `window_end`

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Data architecture & feature store | 7 | Storage and caching design |
| Feature caching in backtest | 9.11 | Performance optimization |
| Reproducibility requirements | 15.4 | Feature store snapshot in experiment manifests |
