<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Light Platform — Implementation Timeline

## Configuration

```
START_DATE: 2026-04-01
DEVELOPER_COUNT: 1 (solo)
HOURS_PER_WEEK: 40
```

> Update `START_DATE` to shift all dates. All weeks below are relative to this date.

---

## Gantt Overview

```mermaid
gantt
    title Light Implementation Roadmap
    dateFormat  YYYY-MM-DD
    axisFormat  %b %Y

    section Phase 1: Foundation
    Data pipeline (M-01, M-02, M-03)      :p1a, 2026-04-01, 5w
    Cost engine (M-04)                      :p1b, 2026-04-01, 0.5w
    Hypothesis registry (M-07)             :p1c, 2026-04-01, 0.5w
    Backtest engine (M-05)                 :p1d, after p1a, 3w
    Walk-forward validation (M-06)         :p1e, after p1d, 1w
    Research dashboard (M-08)              :p1f, after p1d, 1d
    First strategy backtest                :milestone, p1m, after p1e, 0d

    section Phase 2: Live-Ready
    Breeze adapter (M-09)                  :p2a, after p1e, 4w
    Order manager (M-10)                   :p2b, after p2a, 1w
    Position tracker (M-11)                :p2c, after p2b, 1w
    Kill switch (M-12)                     :p2d, after p1e, 0.5w
    Telegram alerting (M-14)               :p2e, after p1e, 0.5w
    Risk gateway (M-13)                    :p2f, after p2c, 1w
    Execution engine (M-15)                :p2g, after p2f, 0.5w
    Paper trading observation              :p2h, after p2g, 4w
    Paper trading milestone                :milestone, p2m, after p2h, 0d

    section Phase 3: First Live
    Live trading ops (M-16)                :p3a, after p2m, 2w
    Dashboard execution (M-17)             :p3b, after p2m, 2w
    Strategy registry (M-18)               :p3c, after p2m, 0.5w
    Postmortem framework (M-19)            :p3d, after p3c, 0.5w
    Live observation + calibration         :p3e, after p3a, 8w
    First live milestone                   :milestone, p3m, after p3e, 0d

    section Phase 4: Portfolio
    Multi-strategy portfolio (M-20)        :p4a, after p3m, 2w
    Exposure monitor (M-21)                :p4b, after p4a, 1w
    Volatility targeting (M-22)            :p4c, after p4a, 1w
    Feature store (M-23)                   :p4d, after p3m, 2w
    Strategy health scoring (M-24)         :p4e, after p3m, 1w
    Observability Grafana (M-25)           :p4f, after p4b, 2w
    Portfolio milestone                    :milestone, p4m, after p4f, 0d

    section Phase 5: Intraday + Options
    Intraday pipeline (M-26)               :p5a, after p4m, 6w
    Options Greeks (M-27)                  :p5b, after p4m, 2w
    IV surface (M-28)                      :p5c, after p5b, 2w
    Digital twin MVP (M-29)                :p5d, after p5a, 3w

    section Phase 6: Self-Improving
    Hypothesis discovery (M-30)            :p6a, after p5d, 6w
    Alpha genome search (M-31)             :p6b, after p6a, 4w
    Strategy cemetery (M-32)               :p6c, after p5d, 2w
    Online cost calibration (M-33)         :p6d, after p5d, 2w
```

---

## Milestones

| # | Milestone | Target Week | Target Date | Status |
|---|-----------|-------------|-------------|--------|
| M1 | First honest backtest complete | Week 10 | 2026-06-10 | `[ ]` |
| M2 | Paper trading live and stable | Week 24 | 2026-09-16 | `[ ]` |
| M3 | First live trade placed | Week 26 | 2026-09-30 | `[ ]` |
| M4 | 30 days live observation complete | Week 36 | 2026-12-09 | `[ ]` |
| M5 | Multi-strategy portfolio live | Week 48 | 2027-03-03 | `[ ]` |
| M6 | Intraday + options capability | Week 64 | 2027-06-23 | `[ ]` |
| M7 | Self-improving research online | Week 80 | 2027-10-15 | `[ ]` |

---

## 90-Day Checkpoints (Go / No-Go)

### Checkpoint 1 — Day 90 (Week 13, ~2026-07-01)

**Question:** Is there one strategy paper trading?

- [ ] **YES** → Continue to Phase 2 completion
- [ ] **NO, infrastructure problem** → Fixable. Identify bottleneck, resolve, continue.
- [ ] **NO, no edge found** → Test infrastructure first: does a known anomaly (momentum on Nifty 50) show up in your data? If not, data or cost model is wrong.

### Checkpoint 2 — Day 180 (Week 26, ~2026-09-30)

**Question:** Is there one strategy live with real capital?

- [ ] **YES** → Continue. Focus on calibration and second strategy.
- [ ] **NO, operational barriers** → Fixable. Simplify: use single market order per month. Reduce to minimum.
- [ ] **NO, no strategy survives costs** → Is capital too small? Try futures (different cost structure). Try paid data vendor.

### Checkpoint 3 — Day 360 (Week 52, ~2027-03-25)

**Question:** Is there positive PnL after all costs?

- [ ] **YES** → Scale capital. Add strategies. Build Phase 4.
- [ ] **NO, strategy selection issue** → Try more families (trend following, VRP). Diversify research.
- [ ] **NO, cost structure issue** → Indian equity delivery may be too expensive at this capital level. Pivot to futures/options where cost structure differs.
- [ ] **NO, fundamental issue** → Valid conclusion. Infrastructure is transferable. Reassess market/approach.

---

## Weekly Breakdown

### Phase 1 Detail

| Week | Focus | Modules | Key Deliverable | Risk |
|------|-------|---------|-----------------|------|
| 1 | Data sourcing | M-01 | Raw OHLCV for Nifty 200 downloaded | Data source may be fragmented |
| 2 | Data cleaning | M-01, M-02 | Adjusted prices computed, corp actions applied | Corp actions incomplete |
| 3 | Data validation | M-01, M-02, M-03 | QC passed, point-in-time universe built | Survivorship bias in universe |
| 3 | Cost engine | M-04 | Cost model validated against 5 manual trades | Cost rates may have changed |
| 4 | Backtest core | M-05 | Event loop, portfolio accounting working | Scope creep risk |
| 5 | Backtest complete | M-05 | First strategy (momentum) running end-to-end | Off-by-one errors in signals |
| 6 | Validation | M-06 | Walk-forward framework producing OOS results | Parameter sensitivity reveals fragility |
| 7 | Research process | M-07 | Hypothesis + pre-registration templates in git | Over-engineering templates |
| 8 | Dashboard | M-08 | Streamlit showing equity curve, DD, returns | Scope creep into fancy UI |
| 9-10 | Integration | All P1 | First complete backtest passes exit criteria | Debug time underestimated |

### Phase 2 Detail

| Week | Focus | Modules | Key Deliverable | Risk |
|------|-------|---------|-----------------|------|
| 11-12 | Breeze auth | M-09 | Session lifecycle working, daily renewal tested | API documentation gaps |
| 13 | Breeze orders | M-09 | Order placement + fill parsing working | Rate limits unclear |
| 14 | Breeze quotes | M-09 | WebSocket quote feed stable | WS disconnections |
| 14 | Kill switch | M-12 | Manual kill tested (flatten in <30s) | Breeze cancel latency |
| 14 | Telegram | M-14 | Bot sending alerts for test events | Telegram API rate limits |
| 15 | Order manager | M-10 | State machine tracking order lifecycle | Edge cases in partial fills |
| 16 | Position tracker | M-11 | Internal state + EOD reconciliation | Reconciliation format parsing |
| 17 | Risk gateway | M-13 | Pre-trade checks blocking test orders | Limit calibration |
| 18 | Execution engine | M-15 | Paper trade pipeline end-to-end | Integration bugs |
| 19-22 | Paper observation | — | 20+ days of paper fills collected | Paper fills unrealistic |

### Phase 3 Detail

| Week | Focus | Modules | Key Deliverable | Risk |
|------|-------|---------|-----------------|------|
| 23-24 | Live toggle | M-16 | Live trading enabled with min capital | Psychological pressure |
| 23-24 | Dashboards | M-17 | Execution + portfolio Streamlit dashboards | Scope creep |
| 25 | Registry | M-18, M-19 | Strategy registry + postmortem template | Over-engineering |
| 26-36 | Live observation | — | 30+ days live data, calibration complete | Market drawdown |

### Phase 4 Detail

| Week | Focus | Modules | Key Deliverable | Risk |
|------|-------|---------|-----------------|------|
| 37-38 | Portfolio | M-20 | Multi-strategy accounting working | Complexity spike |
| 39 | Risk | M-21, M-22 | Exposure caps + vol targeting active | Over-constraining |
| 40-41 | Features | M-23 | Feature store with point-in-time enforcement | Data leakage |
| 42 | Health | M-24 | Strategy health scores computed | Metric selection |
| 43-44 | Grafana | M-25 | Grafana dashboards replacing Streamlit | Ops overhead |
| 45-48 | Strategies | — | 2-3 new strategies through paper → live | Edge decay |

### Phase 5-6 Detail

| Week | Focus | Key Deliverable |
|------|-------|-----------------|
| 49-54 | Intraday | M-26: 1-min data pipeline + intraday backtest |
| 49-50 | Options math | M-27: Greeks computation library |
| 51-52 | IV surface | M-28: Surface construction + visualization |
| 55-57 | Digital twin | M-29: MVP replay engine + fill sim |
| 58-64 | Strategy dev | First intraday + options strategies in paper |
| 65-70 | Discovery | M-30: Hypothesis discovery engine |
| 71-74 | Genome | M-31: Alpha genome search |
| 65-66 | Cemetery | M-32: Strategy cemetery + resurrection |
| 65-66 | Cost cal | M-33: Online cost calibration |

---

## Risk-Adjusted Timeline

| Phase | Optimistic | Expected | Pessimistic | Key Risk Factor |
|-------|-----------|----------|-------------|-----------------|
| Phase 1 | 6 weeks | 10 weeks | 14 weeks | Data cleaning takes 2x estimate |
| Phase 2 | 8 weeks | 14 weeks | 20 weeks | Breeze API has undocumented quirks |
| Phase 3 | 4 weeks | 14 weeks | 24 weeks | Live observation is calendar time |
| Phase 4 | 8 weeks | 12 weeks | 16 weeks | Multi-strategy complexity |
| Phase 5 | 10 weeks | 14 weeks | 20 weeks | Options pricing accuracy |
| Phase 6 | 12 weeks | 20 weeks | Ongoing | Discovery quality vs garbage |

**First live trade:**
- Optimistic: Week 18 (~4.5 months)
- Expected: Week 26 (~6.5 months)
- Pessimistic: Week 40 (~10 months)

---

## Decision Points

| Week | Decision | Options |
|------|----------|---------|
| 3 | Data source quality | Continue free sources / Buy paid vendor (INR 5-15K/mo) |
| 10 | First strategy result | Passes stat gate → Phase 2 / Fails → debug infra first |
| 14 | Breeze stability | Stable → continue / Unstable → evaluate Kite Connect, Dhan |
| 22 | Paper divergence | < 20% → prepare live / > 20% → fix simulator and cost model |
| 36 | Live PnL | Positive → scale / Negative → investigate edge vs cost |
| 48 | Portfolio Sharpe | > 0.5 → expand / < 0.5 → consolidate strategies |
