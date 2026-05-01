<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Light Platform — Module Specification Index

## How to Use

- Each module has its own spec file linked below
- **Status**: Update the status column as you progress
- **Dependencies**: Check upstream modules are complete before starting
- Specs link back to `architecture.md` by section number

## Status Legend

| Symbol | Meaning |
|--------|---------|
| `[ ]` | Not Started |
| `[~]` | In Progress |
| `[x]` | Complete |
| `[-]` | Deferred |

---

## Phase 1 — Foundation (Weeks 1-10)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-01 | Data Ingestion Layer | [01-data-ingestion.md](01-data-ingestion.md) | `[x]` | 2-3w | P1 Critical | None |
| M-02 | Symbol Master & Corp Actions | [02-symbol-master.md](02-symbol-master.md) | `[x]` | 1w | P1 Critical | M-01 |
| M-03 | Point-in-Time Universe Manager | [03-universe-manager.md](03-universe-manager.md) | `[x]` | 1w | P1 Critical | M-02 |
| M-04 | Cost Engine | [04-cost-engine.md](04-cost-engine.md) | `[x]` | 0.5w | P2 Parallel | None |
| M-05 | Backtest Engine (Daily) | [05-backtest-engine.md](05-backtest-engine.md) | `[x]` | 2-3w | P1 Critical | M-01, M-02, M-03, M-04 |
| M-06 | Walk-Forward Validation | [06-walk-forward-validation.md](06-walk-forward-validation.md) | `[x]` | 1w | P1 Critical | M-05 |
| M-07 | Hypothesis Registry | [07-hypothesis-registry.md](07-hypothesis-registry.md) | `[x]` | 0.5w | P2 Parallel | None |
| M-08 | Dashboard — Research (Streamlit) | [08-dashboard-research.md](08-dashboard-research.md) | `[x]` | 1d | P2 Parallel | None (mock data OK) |

## Phase 2 — Live-Ready (Weeks 11-22)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-09 | Breeze Adapter & Session Mgr | [09-breeze-adapter.md](09-breeze-adapter.md) | `[x]` | 3-4w | P1 Critical | None |
| M-10 | Order Manager & State Machine | [10-order-manager.md](10-order-manager.md) | `[x]` | 1w | P1 Critical | M-09 |
| M-11 | Position Tracker & Reconciliation | [11-position-tracker.md](11-position-tracker.md) | `[x]` | 1w | P1 Critical | M-10 |
| M-12 | Kill Switch & Circuit Breakers | [12-kill-switch.md](12-kill-switch.md) | `[x]` | 0.5w | P2 Parallel | None (needs broker interface protocol only) |
| M-13 | Risk Gateway & Pre-Trade Checks | [13-risk-gateway.md](13-risk-gateway.md) | `[x]` | 1w | P1 Critical | M-11, M-04 |
| M-14 | Telegram Alerting | [14-telegram-alerting.md](14-telegram-alerting.md) | `[x]` | 0.5w | P2 Parallel | None |
| M-15 | Execution Engine (Paper & Live) | [15-execution-engine.md](15-execution-engine.md) | `[x]` | 0.5w | P1 Critical | M-10, M-11, M-13 |

## Phase 3 — First Live Deployment (Weeks 23-36)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-16 | Live Trading Operations | [16-live-trading-ops.md](16-live-trading-ops.md) | `[x]` | 1-2w | P1 Critical | M-15, M-06 |
| M-17 | Dashboard — Execution & Portfolio | [17-dashboard-execution.md](17-dashboard-execution.md) | `[x]` | 2w | P2 Parallel | M-11 (soft) |
| M-18 | Strategy Registry | [18-strategy-registry.md](18-strategy-registry.md) | `[x]` | 0.5w | P2 Parallel | M-07 |
| M-19 | Postmortem Framework | [19-postmortem-framework.md](19-postmortem-framework.md) | `[x]` | 0.5w | P3 Enhancement | M-18 |

## Phase 4 — Portfolio & Risk Expansion (Weeks 37-48)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-20 | Multi-Strategy Portfolio Accounting | [20-multi-strategy-portfolio.md](20-multi-strategy-portfolio.md) | `[x]` | 2w | P1 Critical | M-05, M-11 |
| M-21 | Exposure Monitor | [21-exposure-monitor.md](21-exposure-monitor.md) | `[x]` | 1w | P1 Critical | M-20 |
| M-22 | Volatility Targeting System | [22-volatility-targeting.md](22-volatility-targeting.md) | `[x]` | 1w | P1 Critical | M-20 |
| M-23 | Feature Store | [23-feature-store.md](23-feature-store.md) | `[x]` | 2w | P2 Parallel | M-01, M-05 |
| M-24 | Strategy Health Scoring | [24-strategy-health-scoring.md](24-strategy-health-scoring.md) | `[x]` | 1w | P2 Parallel | M-16 |
| M-25 | Full Observability (Grafana) | [25-observability-grafana.md](25-observability-grafana.md) | `[x]` | 2w | P3 Enhancement | M-17 |

## Phase 5 — Intraday & Options (Weeks 49-64)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-26 | Intraday Data Pipeline & Engine | [26-intraday-pipeline.md](26-intraday-pipeline.md) | `[x]` | 5-6w | P1 Critical | M-01, M-05 |
| M-27 | Options Pricing & Greeks Engine | [27-options-greeks-engine.md](27-options-greeks-engine.md) | `[x]` | 2w | P2 Parallel | None (math library) |
| M-28 | IV Surface Constructor | [28-iv-surface-constructor.md](28-iv-surface-constructor.md) | `[x]` | 1-2w | P1 Critical | M-27 |
| M-29 | Market Digital Twin (MVP) | [29-market-digital-twin.md](29-market-digital-twin.md) | `[x]` | 2-3w | P2 Parallel | M-26, M-05 |

## Phase 6 — Self-Improving Research (Weeks 65+)

| ID | Module | Spec | Status | Effort | Priority | Upstream Dependencies |
|----|--------|------|--------|--------|----------|----------------------|
| M-30 | Hypothesis Discovery Engine | [30-hypothesis-discovery.md](30-hypothesis-discovery.md) | `[x]` | 4-6w | P1 Critical | M-07, M-23 |
| M-31 | Alpha Genome Search | [31-alpha-genome-search.md](31-alpha-genome-search.md) | `[x]` | 3-4w | P2 Parallel | M-30 |
| M-32 | Strategy Cemetery & Resurrection | [32-strategy-cemetery.md](32-strategy-cemetery.md) | `[x]` | 2w | P2 Parallel | M-18, M-19 |
| M-33 | Online Cost Calibration | [33-online-cost-calibration.md](33-online-cost-calibration.md) | `[x]` | 2w | P2 Parallel | M-04, M-16 |
