<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Observability — Grafana Stack

| Field | Value |
|-------|-------|
| **ID** | M-25 |
| **Phase** | 4 |
| **Priority** | P2 Parallel |
| **Effort** | 1.5 weeks |
| **Architecture Refs** | Section 16 — Observability & Dashboards |
| **Status** | `[ ]` Not Started |

## Purpose

Full observability stack replacing the Phase 1 Streamlit dashboard. Grafana + TimescaleDB/InfluxDB for persistent metrics, auto-refreshing dashboards, and alerting. Provides real-time visibility into strategy performance, execution quality, broker health, and system operations during market hours.

## Scope

### In Scope
- Grafana deployment (local Docker)
- TimescaleDB or InfluxDB for metrics storage
- Dashboards: strategy PnL, execution quality (slippage, fill rates), broker health (latency, errors), portfolio exposure, system health
- Grafana alerting → Telegram integration
- Structured logs → Loki (Grafana stack)
- Auto-refresh during market hours (no manual browser refresh)

### Out of Scope (Deferred)
- Custom React dashboards (Phase 5-6)
- OpenTelemetry tracing for order lifecycle (Phase 5-6)
- PagerDuty/OpsGenie integration (only if team grows)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-08: Dashboard (Research) | Streamlit baseline to replace/augment | Soft |
| M-17: Dashboard (Execution) | Execution metrics definitions | Soft |
| M-24: Strategy Health Scoring | Health scores to display | Soft |

## Acceptance Criteria

- [ ] Grafana running in Docker with persistent storage
- [ ] Strategy PnL dashboard with auto-refresh
- [ ] Execution quality dashboard (slippage, fill rate, latency)
- [ ] Alerting pipeline: Grafana → Telegram on threshold breach
- [ ] Structured logs queryable via Loki

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Observability purpose and design | 16.1 | Three audiences, evolution path |
| Technology evolution | 16.2 | MVP → Intermediate → Advanced stack |
| Dashboard KPIs | 16 | Specific metrics and thresholds |
