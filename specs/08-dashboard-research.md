<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Dashboard — Research (Streamlit)

| Field | Value |
|-------|-------|
| **ID** | M-08 |
| **Phase** | 1 |
| **Priority** | P2 Parallel (independent) |
| **Effort** | 1 day |
| **Architecture Refs** | Section 16.2-16.4 — Research/Backtest Dashboards |
| **Status** | `[ ]` Not Started |

## Purpose

Lightweight Streamlit dashboard for visualizing backtest results. Provides visual feedback loop for spotting data errors, cost model bugs, and regime patterns faster than raw numbers. Time-boxed to 1 day of build effort — resist scope creep.

## Scope

### In Scope
- Equity curve chart with optional benchmark overlay
- Monthly returns heatmap
- Drawdown chart
- Cost breakdown per trade (bar chart by component)
- Parameter sensitivity visualization (heatmap)
- Current positions vs target positions table (for paper/live)
- ~200 lines of Python, single Streamlit app

### Out of Scope (Deferred)
- Execution monitoring (Phase 3, M-17)
- Real-time updates during market hours
- Grafana migration (Phase 4, M-25)
- Multi-strategy comparison views

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-05: Backtest Engine | BacktestResult objects to visualize | Soft (can use mock data initially) |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-17: Dashboard Execution | Extends with execution views | Soft |

## Key Design Decisions

1. **Streamlit, not Grafana** — zero ops, Python-native, ~200 lines. Build in 1 day.
2. **Can use mock data initially** — don't block on backtest engine. Create a sample BacktestResult for development.
3. **Evolves into M-17** — this dashboard grows with execution and portfolio views in Phase 3.
4. **Time-box to 1 day** — if it takes longer, stop. Charts need to be informative, not pretty.

## Acceptance Criteria

- [ ] Dashboard renders equity curve with benchmark line
- [ ] Monthly returns heatmap displays correctly
- [ ] Drawdown chart shows underwater periods
- [ ] Cost breakdown chart shows STT, brokerage, GST, stamp duty, exchange fees
- [ ] Loads a sample backtest result file
- [ ] Runs locally with `streamlit run dashboards/portfolio.py`
- [ ] Total code < 300 lines

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Scope creep into fancy UI | HIGH | Time-box to 1 day. Stop if it takes longer. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Research dashboard KPIs | 16.2 | Metrics to show |
| Backtest dashboard | 16.4 | Visualization specs |
| Streamlit decision | 21.1.4 | Technology choice rationale |
