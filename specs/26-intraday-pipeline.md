<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Intraday Data Pipeline

| Field | Value |
|-------|-------|
| **ID** | M-26 |
| **Phase** | 5 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 7 — Data Architecture, Section 9 — Backtest Engine |
| **Status** | `[ ]` Not Started |

## Purpose

Ingest, store, and serve intraday bar data (1-min, 5-min) for higher-frequency strategies (intraday mean-reversion, expiry-day structural trades). Extends the daily data pipeline to sub-daily resolution while maintaining the same immutable storage and point-in-time access patterns.

## Scope

### In Scope
- 1-minute and 5-minute bar ingestion via Breeze WebSocket and historical API
- Parquet storage with date + symbol partitioning
- Backfill historical intraday data (minimum 2 years for Nifty 50)
- Integration with backtest engine for intraday event-driven simulation
- Data quality checks: gap detection, volume anomalies, session boundaries

### Out of Scope (Deferred)
- Tick-level data (L2 order book)
- Real-time streaming feature computation
- Sub-second latency requirements

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-01: Data Ingestion | Daily pipeline patterns and infrastructure | Hard |
| M-09: Breeze Adapter | WebSocket data feed for live intraday | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-28: IV Surface Constructor | Intraday options chain snapshots | Hard |
| M-29: Market Digital Twin | Intraday replay data | Hard |

## Acceptance Criteria

- [ ] 1-min and 5-min bars ingested for Nifty 50 universe
- [ ] Historical backfill covers minimum 2 years
- [ ] Backtest engine supports intraday bar frequency
- [ ] Data quality checks flag gaps and anomalies

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Data architecture | 7 | Storage design, partitioning |
| Intraday strategy families | 4.3-4.4 | What requires intraday data |
| Backtest performance | 9.11 | Handling larger data volumes |
