<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Light Platform — Modular Roadmap

## How to Use

- Check off modules and sub-tasks as you complete them
- Use the dependency graph to identify what you can build next
- **Independent modules** can be built in any order or in parallel
- **Critical path modules** must be completed sequentially
- Phase exit criteria must ALL pass before moving to the next phase
- Module specs live in [`specs/`](specs/README.md) — each has full detail

---

## Dependency Graph

```mermaid
graph TD
    classDef phase1 fill:#4CAF50,stroke:#333,color:#fff
    classDef phase2 fill:#2196F3,stroke:#333,color:#fff
    classDef phase3 fill:#FF9800,stroke:#333,color:#fff
    classDef phase4 fill:#9C27B0,stroke:#333,color:#fff
    classDef phase5 fill:#F44336,stroke:#333,color:#fff
    classDef phase6 fill:#607D8B,stroke:#333,color:#fff
    classDef independent fill:#FFC107,stroke:#333,color:#000
    classDef milestone fill:#000,stroke:#333,color:#fff

    %% Phase 1 — Research Chain (Critical Path)
    M01[M-01: Data Ingestion]:::phase1 --> M02[M-02: Symbol Master]:::phase1
    M02 --> M03[M-03: Universe Manager]:::phase1
    M03 --> M05[M-05: Backtest Engine]:::phase1
    M04[M-04: Cost Engine]:::independent --> M05
    M05 --> M06[M-06: Walk-Forward]:::phase1

    %% Phase 1 — Independent
    M07[M-07: Hypothesis Registry]:::independent
    M08[M-08: Dashboard Research]:::independent

    %% Phase 2 — Execution Chain
    M09[M-09: Breeze Adapter]:::phase2 --> M10[M-10: Order Manager]:::phase2
    M10 --> M11[M-11: Position Tracker]:::phase2
    M11 --> M13[M-13: Risk Gateway]:::phase2
    M04 --> M13
    M13 --> M15[M-15: Execution Engine]:::phase2
    M10 --> M15
    M11 --> M15

    %% Phase 2 — Independent
    M12[M-12: Kill Switch]:::independent
    M14[M-14: Telegram Alerting]:::independent

    %% Convergence: Paper Trading
    M06 --> PT{Paper Trading<br/>Milestone}:::milestone
    M15 --> PT
    M12 --> PT
    M14 --> PT

    %% Phase 3
    PT --> M16[M-16: Live Trading Ops]:::phase3
    M11 --> M17[M-17: Dashboard Execution]:::phase3
    M07 --> M18[M-18: Strategy Registry]:::phase3
    M18 --> M19[M-19: Postmortem Framework]:::phase3

    %% Phase 4
    M05 --> M20[M-20: Multi-Strategy Portfolio]:::phase4
    M11 --> M20
    M20 --> M21[M-21: Exposure Monitor]:::phase4
    M20 --> M22[M-22: Volatility Targeting]:::phase4
    M01 --> M23[M-23: Feature Store]:::phase4
    M05 --> M23
    M16 --> M24[M-24: Strategy Health Scoring]:::phase4
    M17 --> M25[M-25: Observability Grafana]:::phase4

    %% Phase 5
    M01 --> M26[M-26: Intraday Pipeline]:::phase5
    M05 --> M26
    M27[M-27: Options Greeks]:::phase5
    M27 --> M28[M-28: IV Surface]:::phase5
    M26 --> M29[M-29: Digital Twin]:::phase5
    M05 --> M29

    %% Phase 6
    M07 --> M30[M-30: Hypothesis Discovery]:::phase6
    M23 --> M30
    M30 --> M31[M-31: Alpha Genome Search]:::phase6
    M18 --> M32[M-32: Strategy Cemetery]:::phase6
    M19 --> M32
    M04 --> M33[M-33: Online Cost Calibration]:::phase6
    M16 --> M33
```

---

## Critical Path

The longest sequential chain determining minimum time to first live trade:

```
M-01 Data Ingestion (2-3w)
  → M-02 Symbol Master (1w)
    → M-03 Universe Manager (1w)
      → M-05 Backtest Engine (2-3w)  ← also needs M-04 Cost Engine
        → M-06 Walk-Forward (1w)
          → [Paper Trading Milestone]  ← also needs M-09→M-10→M-11→M-13→M-15
            → M-16 Live Trading Ops (1-2w)
              → [First Live Trade]
```

**Critical path total: ~18-24 weeks** (Phase 1 research + Phase 2 execution + paper observation)

---

## Independent Modules (Build Anytime)

These modules have zero hard upstream dependencies. Build them whenever you have a gap in the critical path, or in parallel.

| Module | Phase | Effort | Notes |
|--------|-------|--------|-------|
| M-04: Cost Engine | 1 | 0.5w | Build early — backtest needs it. Can start day 1. |
| M-07: Hypothesis Registry | 1 | 0.5w | JSON schemas in git. Can start day 1. |
| M-08: Dashboard Research | 1 | 1 day | Streamlit. Can use mock data initially. |
| M-09: Breeze Adapter | 2 | 3-4w | Independent of research chain. Can start during Phase 1 data work. |
| M-12: Kill Switch | 2 | 0.5w | Needs only the broker interface protocol (not the implementation). |
| M-14: Telegram Alerting | 2 | 0.5w | Just needs a bot token. Fully standalone. |
| M-27: Options Greeks | 5 | 2w | Pure math library. No system dependencies. |

---

## Parallel Build Tracks

For a solo developer, these tracks can be interleaved during a single phase:

```
PHASE 1 — Two parallel tracks:

Track A (Critical):  M-01 → M-02 → M-03 → M-05 → M-06
Track B (Fill gaps):  M-04, M-07, M-08 (whenever Track A is blocked or you need a break)

PHASE 2 — Two parallel tracks:

Track C (Critical):  M-09 → M-10 → M-11 → M-13 → M-15
Track D (Fill gaps):  M-12, M-14 (whenever Track C is blocked)

CONVERGENCE: Paper trading requires Track A + Track C + Track D complete
```

---

## Phase 1 — Foundation

**Goal:** Run one honest backtest with realistic Indian costs, no survivorship bias, no lookahead.
**Duration:** 8-10 weeks
**Architecture:** Section 17.2

### Module Checklist

- [ ] **M-01: Data Ingestion Layer** — [spec](specs/01-data-ingestion.md)
  - [ ] EOD OHLCV ingestion from 1 source (NSE bhavcopy or vendor)
  - [ ] Data storage in Parquet + DuckDB
  - [ ] Data versioning with hash manifests
  - [ ] Data QC: completeness, outliers, gaps
  - [ ] India VIX daily history
  - [ ] Nifty/BankNifty futures daily chain
  - [ ] Options chain daily close prices

- [ ] **M-02: Symbol Master & Corp Actions** — [spec](specs/02-symbol-master.md)
  - [ ] NSE symbol master with historical name changes
  - [ ] Corporate actions database (splits, bonuses, dividends)
  - [ ] Adjusted price computation

- [ ] **M-03: Universe Manager** — [spec](specs/03-universe-manager.md)
  - [ ] Point-in-time Nifty 50 / 200 / 500 index membership
  - [ ] Survivorship-bias-free universe construction

- [ ] **M-04: Cost Engine** — [spec](specs/04-cost-engine.md) *(independent)*
  - [ ] Full Indian cost stack: STT, brokerage, GST, stamp duty, exchange fees
  - [ ] Configurable per broker (hardcode ICICI first)
  - [ ] Validated against manual calculation for 5 sample trades

- [ ] **M-05: Backtest Engine** — [spec](specs/05-backtest-engine.md)
  - [ ] Event-driven daily bar loop
  - [ ] Portfolio accounting: positions, cash, PnL, exposure
  - [ ] Slippage model: fixed bps (configurable)
  - [ ] Lot size enforcement for F&O
  - [ ] Basic margin tracking
  - [ ] PnL decomposition: gross, net, cost breakdown
  - [ ] Performance metrics: Sharpe, CAGR, max DD, profit factor, win rate

- [ ] **M-06: Walk-Forward Validation** — [spec](specs/06-walk-forward-validation.md)
  - [ ] Automated rolling walk-forward windows
  - [ ] OOS/IS split enforcement
  - [ ] Parameter sensitivity sweep
  - [ ] Bootstrap confidence intervals
  - [ ] Cost sensitivity analysis (1x, 1.5x, 2x)

- [ ] **M-07: Hypothesis Registry** — [spec](specs/07-hypothesis-registry.md) *(independent)*
  - [ ] Hypothesis manifest JSON template
  - [ ] Pre-registration template
  - [ ] Experiment config template
  - [ ] Git-based versioning

- [ ] **M-08: Dashboard — Research** — [spec](specs/08-dashboard-research.md) *(independent)*
  - [ ] Equity curve chart
  - [ ] Monthly returns heatmap
  - [ ] Drawdown chart
  - [ ] Cost breakdown per trade
  - [ ] Parameter sensitivity visualization

### Phase 1 Exit Criteria

All must pass before starting Phase 2:

- [ ] One strategy backtested on Nifty 50/200 universe
- [ ] Point-in-time universe (no survivorship bias)
- [ ] Prices adjusted for corporate actions
- [ ] ALL cost components included (brokerage, STT, stamp duty, GST, exchange fees)
- [ ] Cost model validated against manual calculation for 5 trades
- [ ] Slippage model present (even if fixed-bps)
- [ ] Lot sizes enforced for F&O
- [ ] No lookahead bias (hand-checked: signal dates vs trade dates)
- [ ] Results include: equity curve, monthly returns, Sharpe, DD, trade list
- [ ] Experiment config versioned in git
- [ ] Pre-registration filed BEFORE backtest
- [ ] Data QC passed with zero critical issues
- [ ] Pipeline reproducible from raw source files

### Explicitly Deferred

- Intraday data, real-time feeds, Breeze integration, paper trading, ML, feature store, multi-strategy portfolio, options greeks

---

## Phase 2 — Live-Ready

**Goal:** Connect to Breeze. Paper trade one strategy. Generate real fill data.
**Duration:** 8-10 weeks build + 4 weeks paper observation
**Architecture:** Section 17.3

### Module Checklist

- [ ] **M-09: Breeze Adapter** — [spec](specs/09-breeze-adapter.md)
  - [ ] Broker abstraction layer (core interfaces)
  - [ ] Breeze implementation: auth, session lifecycle, daily renewal
  - [ ] REST client with retries and rate limiting
  - [ ] WebSocket client for real-time quotes
  - [ ] Order placement (market + limit)
  - [ ] Order status tracking + fill parsing
  - [ ] Position query

- [ ] **M-10: Order Manager** — [spec](specs/10-order-manager.md)
  - [ ] Order state machine (Section 10.5)
  - [ ] Idempotency keys for duplicate prevention
  - [ ] Order lifecycle tracking

- [ ] **M-11: Position Tracker & Reconciliation** — [spec](specs/11-position-tracker.md)
  - [ ] Internal position state management
  - [ ] EOD reconciliation: internal vs broker
  - [ ] Mismatch detection and alerting

- [ ] **M-12: Kill Switch** — [spec](specs/12-kill-switch.md) *(independent)*
  - [ ] Manual trigger → flatten all positions
  - [ ] Tested: all positions flat within 30 seconds
  - [ ] CLI and Telegram trigger options

- [ ] **M-13: Risk Gateway** — [spec](specs/13-risk-gateway.md)
  - [ ] Pre-trade checks: position limits, exposure limits
  - [ ] Order rejection with reason logging
  - [ ] Configurable per-strategy limits

- [ ] **M-14: Telegram Alerting** — [spec](specs/14-telegram-alerting.md) *(independent)*
  - [ ] Bot setup and message sending
  - [ ] Alert types: kill switch, broker outage, order rejection, reconciliation mismatch, session expiry
  - [ ] Daily PnL summary

- [ ] **M-15: Execution Engine** — [spec](specs/15-execution-engine.md)
  - [ ] Orchestrates: Order Manager + Position Tracker + Risk Gateway
  - [ ] Paper trading mode
  - [ ] Full audit logging of all API calls, orders, fills
  - [ ] Daily pre-market startup script
  - [ ] Daily post-market reconciliation script

### Phase 2 Exit Criteria

- [ ] Breeze session renews automatically for 10+ consecutive trading days
- [ ] Paper trades placed/filled for 20+ trading days
- [ ] Internal state matches broker at every EOD reconciliation for 10 consecutive days
- [ ] Kill switch tested: all positions flat within 30 seconds
- [ ] Telegram alerts fire for: order rejection, session expiry, reconciliation mismatch
- [ ] Walk-forward analysis completed for 1+ strategy with results documented
- [ ] Paper fill data collected: actual slippage, latency, fill rate
- [ ] Paper vs backtest divergence documented, cost model updated
- [ ] 1+ strategy passes Research → Paper promotion gate

### Explicitly Deferred

- Live trading with real money, multiple live strategies, intraday backtest, full dashboard UI, ML, feature store, hypothesis discovery, strategy registry DB, options greeks

---

## Phase 3 — First Live Deployment

**Goal:** Deploy one strategy with real capital. Generate first live PnL. Calibrate everything.
**Duration:** 6-8 weeks build + 8-12 weeks live observation
**Architecture:** Section 17.4

### Module Checklist

- [ ] **M-16: Live Trading Operations** — [spec](specs/16-live-trading-ops.md)
  - [ ] Live order placement (real money) through Breeze
  - [ ] Paper → Live gate checklist completed
  - [ ] Capital allocation: minimum viable (1 lot or INR 5L)
  - [ ] GTT orders as safety stops
  - [ ] Circuit breaker: auto-pause on 3 consecutive losses
  - [ ] Stale quote detection
  - [ ] Disaster recovery with state recovery
  - [ ] 30-minute reconciliation (not just EOD)
  - [ ] Calibration: live fills vs paper fills vs backtest assumptions

- [ ] **M-17: Dashboard — Execution & Portfolio** — [spec](specs/17-dashboard-execution.md)
  - [ ] Streamlit execution dashboard (orders, fills, latency)
  - [ ] Streamlit portfolio dashboard (PnL, exposure, drawdown)
  - [ ] Broker health monitoring
  - [ ] Fill quality tracking
  - [ ] Daily automated health report

- [ ] **M-18: Strategy Registry** — [spec](specs/18-strategy-registry.md)
  - [ ] JSON files + git based registry
  - [ ] Strategy lifecycle tracking
  - [ ] Experiment review checklist enforced

- [ ] **M-19: Postmortem Framework** — [spec](specs/19-postmortem-framework.md)
  - [ ] Postmortem template
  - [ ] Incident review template
  - [ ] At least 1 postmortem or incident review completed

### Phase 3 Exit Criteria

- [ ] Live strategy running 30+ trading days
- [ ] Zero SEV-1 incidents
- [ ] Reconciliation 100% match all trading days
- [ ] Kill switch dry-run during market hours
- [ ] Paper-to-live degradation factor computed
- [ ] Live Sharpe > 0
- [ ] Cost model recalibrated: actual vs modeled within 30%
- [ ] Slippage model recalibrated: actual vs modeled within 50%
- [ ] Second strategy: 20+ days paper trading
- [ ] 1+ postmortem or incident review completed
- [ ] Operational runbooks tested
- [ ] Survived 1+ high-volatility day (VIX > 20)

---

## Phase 4 — Portfolio & Risk Expansion

**Goal:** 2-4 live strategies with portfolio-level risk management.
**Duration:** 10-12 weeks
**Architecture:** Section 17.5

### Module Checklist

- [ ] **M-20: Multi-Strategy Portfolio Accounting** — [spec](specs/20-multi-strategy-portfolio.md)
  - [ ] Per-strategy capital allocation
  - [ ] Aggregate exposure monitoring
  - [ ] Correlation tracking between strategies
  - [ ] Effective N computation
  - [ ] Portfolio-level drawdown management (L1, L2, kill)

- [ ] **M-21: Exposure Monitor** — [spec](specs/21-exposure-monitor.md)
  - [ ] Gross/net exposure tracking
  - [ ] Sector exposure caps
  - [ ] Margin utilization tracking

- [ ] **M-22: Volatility Targeting** — [spec](specs/22-volatility-targeting.md)
  - [ ] Auto-adjust position sizes to 12% annualized portfolio vol
  - [ ] Intraday PnL circuit breakers

- [ ] **M-23: Feature Store** — [spec](specs/23-feature-store.md)
  - [ ] Derived feature layer with point-in-time enforcement
  - [ ] Feature versioning and lineage tracking

- [ ] **M-24: Strategy Health Scoring** — [spec](specs/24-strategy-health-scoring.md)
  - [ ] Per-strategy health scores
  - [ ] Automated degradation detection

- [ ] **M-25: Full Observability (Grafana)** — [spec](specs/25-observability-grafana.md)
  - [ ] Grafana migration from Streamlit
  - [ ] TimescaleDB for metrics
  - [ ] Strategy health, cost drift, divergence dashboards

### Phase 4 Exit Criteria

- [ ] 2-4 strategies live simultaneously
- [ ] Portfolio Sharpe > 0.5 (rolling 90-day, net costs)
- [ ] Max drawdown < 15%
- [ ] Pairwise correlations all < 0.5
- [ ] Capital deployed: 30-50% of total
- [ ] Risk gateway blocked 1+ order
- [ ] Portfolio DD management tested (L1 trigger)
- [ ] 8+ consecutive weekly reviews conducted
- [ ] 1+ strategy retired with postmortem
- [ ] Cost model accuracy within 20%

---

## Phase 5 — Intraday & Options

**Goal:** Add intraday and options strategy capability.
**Duration:** 12-16 weeks
**Architecture:** Section 17.6

### Module Checklist

- [ ] **M-26: Intraday Pipeline & Engine** — [spec](specs/26-intraday-pipeline.md)
  - [ ] 1-min OHLCV data pipeline
  - [ ] Intraday backtest engine
  - [ ] Intraday cost/slippage models
  - [ ] Session awareness and forced square-off

- [ ] **M-27: Options Pricing & Greeks** — [spec](specs/27-options-greeks-engine.md)
  - [ ] Black-Scholes + pluggable models
  - [ ] Greeks: delta, gamma, theta, vega
  - [ ] Options backtest: expiry, exercise, assignment

- [ ] **M-28: IV Surface Constructor** — [spec](specs/28-iv-surface-constructor.md)
  - [ ] IV surface from daily options chain
  - [ ] Term structure visualization

- [ ] **M-29: Market Digital Twin (MVP)** — [spec](specs/29-market-digital-twin.md)
  - [ ] Historical replay for intraday bars
  - [ ] Fill model, spread model, latency simulation
  - [ ] Expiry-day behavior modeling

### Phase 5 Exit Criteria

- [ ] Intraday backtest consistent with daily engine (when aggregated)
- [ ] 1+ intraday strategy paper trading 20+ days
- [ ] 1+ options strategy paper trading 30+ days (4 expiry cycles)
- [ ] Options Greeks tracked real-time (< 5 min lag)
- [ ] IV surface constructed and visualized daily
- [ ] Digital twin calibrated: simulated fills within 2x of actual
- [ ] No system outage for 20 consecutive trading days

---

## Phase 6 — Self-Improving Research

**Goal:** Meta-level systems that make the platform smarter autonomously.
**Duration:** 16+ weeks (ongoing)
**Architecture:** Section 17.7

### Module Checklist

- [ ] **M-30: Hypothesis Discovery Engine** — [spec](specs/30-hypothesis-discovery.md)
  - [ ] Factor library
  - [ ] Feature synthesis
  - [ ] Anomaly scanner
  - [ ] Research queue prioritization

- [ ] **M-31: Alpha Genome Search** — [spec](specs/31-alpha-genome-search.md)
  - [ ] Strategy genome representation
  - [ ] Mutation/selection loops
  - [ ] Novelty ranking

- [ ] **M-32: Strategy Cemetery & Resurrection** — [spec](specs/32-strategy-cemetery.md)
  - [ ] Cemetery database
  - [ ] Resurrection scoring by regime

- [ ] **M-33: Online Cost Calibration** — [spec](specs/33-online-cost-calibration.md)
  - [ ] Continuous slippage model update from live fills
  - [ ] Cost drift alerting

### Phase 6 Milestones

6-month:
- [ ] Discovery engine generated 20+ hypotheses without manual input
- [ ] 1+ auto-generated hypothesis promoted to paper
- [ ] Portfolio Sharpe > 0.8 with 4-8 live strategies

12-month:
- [ ] 4+ hypotheses tested per month
- [ ] 1+ strategy resurrected from cemetery
- [ ] Platform discovered 1+ edge autonomously
