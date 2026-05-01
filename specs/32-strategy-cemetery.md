<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Strategy Cemetery & Resurrection Engine

| Field | Value |
|-------|-------|
| **ID** | M-32 |
| **Phase** | 6 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 13.9 — Strategy Cemetery and Resurrection Engine |
| **Status** | `[ ]` Not Started |

## Purpose

Maintain a structured archive of **failed strategies** with their failure reasons, and periodically re-evaluate whether market conditions have changed enough to make a previously dead strategy viable again. Mine the cemetery for meta-learning patterns: "why do strategies die?" and "what do surviving strategies have in common?"

## Scope

### In Scope
- Cemetery entry schema (strategy metadata + death metadata + resurrection conditions)
- 10 death categories with structured resurrection triggers:
  1. **COST_KILLED** — edge < transaction costs → triggered by cost reduction
  2. **REGIME_DEPENDENT** — only works in specific regime → triggered by regime return
  3. **OVERFITTING** — failed OOS / parameter instability → triggered by simplified variant
  4. **CAPACITY_LIMITED** — edge too small to trade → triggered by larger capital or lower lot size
  5. **CROWDED_OUT** — edge eroded by competition → triggered by competitor exit
  6. **STRUCTURAL_CHANGE** — market structure removed the edge → triggered by analogous structure
  7. **DATA_QUALITY** — edge was a data artifact → triggered by clean data availability
  8. **INSUFFICIENT_LIQUIDITY** — not enough liquidity → triggered by ADV growth
  9. **OPERATIONAL_FAIL** — infra/execution issues → triggered by infrastructure improvement
  10. **PERMANENTLY_DEAD** — failed resurrection 3 times → no trigger, archived only
- Burial: archive strategy with death reason, metrics at death, postmortem, resurrection conditions
- Weekly resurrection scan (automated):
  - Query all BURIED entries (skip PERMANENTLY_DEAD, skip entries with ≥3 attempts)
  - Check resurrection conditions against current market state and cost model
  - Rank candidates by confidence score
  - Recommend action: "RE-BACKTEST with current data and cost model"
- Resurrection retry limit: max 3 attempts per strategy
- Failure pattern mining:
  - Death category distribution
  - Strategy family death rates
  - Holding period vs death correlation
  - Parameter count vs death correlation
  - Cost drag analysis at death
  - Actionable recommendations for hypothesis generation

### Out of Scope (Deferred)
- Automatic resurrection (always requires human review or re-backtest)
- Real-time resurrection triggers (weekly scan sufficient)
- Cross-platform cemetery (only strategies from this system)
- Probabilistic survival analysis (simple confidence scoring initially)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-18: Strategy Registry | Strategy metadata and performance metrics | Hard |
| M-19: Postmortem Framework | Structured failure analysis data | Hard |
| M-16: Live Trading Ops | Notification when live strategies die | Soft |
| M-33: Online Cost Calibration | Current cost model for resurrection condition checks | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-30: Hypothesis Discovery | Postmortem analyzer uses cemetery insights for new hypotheses | Soft |

## Data Structures

### CemeteryEntry (frozen)
```
Fields:
  strategy_id: str
  strategy_name: str
  strategy_family: str
  genome: StrategyGenome | None (if evolved via M-31)
  hypothesis_id: str
  death_date: datetime
  death_reason: DeathReason
  death_category: str (one of 10 categories)
  metrics_at_death: StrategyMetrics
  postmortem: str
  resurrection_conditions: [ResurrectionCondition]
  last_resurrection_check: datetime | None
  resurrection_attempts: int (max 3)
  status: enum (BURIED, RESURRECTED, PERMANENTLY_DEAD)
```

### DeathReason
```
Fields:
  category: str (one of 10 death categories)
  description: str (free-text explanation)
  # Category-specific fields:
  gross_sharpe: float | None (for COST_KILLED)
  net_sharpe: float | None (for COST_KILLED)
  cost_breakeven_reduction_pct: float | None (for COST_KILLED)
  profitable_regime: str | None (for REGIME_DEPENDENT)
  fatal_regime: str | None (for REGIME_DEPENDENT)
  min_adv_required: float | None (for INSUFFICIENT_LIQUIDITY)
  actual_adv: float | None (for INSUFFICIENT_LIQUIDITY)
  data_issue: str | None (for DATA_QUALITY)
```

### ResurrectionCondition
```
Fields:
  type: str (COST_REDUCTION, REGIME_RETURN, LIQUIDITY_IMPROVEMENT,
             DATA_FIX, SIMPLIFICATION, INFRA_FIX)
  description: str
  check_function: str (evaluable condition expression)
  trigger_data: [str] (what data sources to monitor)
```

### ResurrectionCandidate
```
Fields:
  entry: CemeteryEntry
  conditions_met: [ResurrectionCondition]
  confidence: float (0.0-1.0)
  recommended_action: str
```

### StrategyMetrics (at time of death)
```
Fields:
  gross_sharpe: float
  net_sharpe: float
  max_drawdown: float
  profit_factor: float
  avg_holding_period: float (days)
  annual_turnover: float
  n_parameters: int
  n_trades: int
```

### FailurePatternReport
```
Fields:
  sufficient_data: bool (requires ≥10 entries)
  total_buried: int
  death_category_distribution: dict[str, int]
  family_death_rates: dict[str, int]
  avg_cost_drag_at_death: float
  most_common_death: str
  holding_period_vs_death: AnalysisResult
  parameter_count_vs_death: AnalysisResult
  recommendations: [str]
```

## Algorithms

### Burial Process
```
1. Receive strategy + death reason + metrics + postmortem
2. Categorize death reason into one of 10 categories
3. Compute resurrection conditions based on category:
   - COST_KILLED: compute cost reduction % needed to break even
   - REGIME_DEPENDENT: record profitable/fatal regimes, trigger on regime return
   - INSUFFICIENT_LIQUIDITY: record ADV threshold, trigger on ADV growth
   - DATA_QUALITY: trigger on data quality score > 0.95
   - OVERFITTING: trigger on simplified variant passing validation
4. Create CemeteryEntry with status = BURIED
5. Store in cemetery database
```

### Weekly Resurrection Scan
```
1. Load all entries with status = BURIED
2. Skip entries with resurrection_attempts >= 3
3. For each entry:
   a. Check each resurrection condition against current market state
   b. If any condition met:
      - Compute confidence score (how far conditions drifted from death thresholds)
      - Create ResurrectionCandidate
4. Sort candidates by confidence (descending)
5. Update last_resurrection_check timestamp
6. Return top candidates with recommended action
```

### Resurrection Attempt
```
1. Increment resurrection_attempts
2. Re-run strategy through Research Harness with current data + cost model
3. If passes all gates: status = RESURRECTED, re-register in strategy registry
4. If fails again:
   - If attempts >= 3: status = PERMANENTLY_DEAD
   - Else: status remains BURIED, update postmortem
```

### Failure Pattern Mining
```
Requires ≥10 cemetery entries.
1. Build DataFrame of all entries (family, death_category, holding_period,
   n_parameters, gross_sharpe, net_sharpe, turnover, cost_drag)
2. Compute:
   - Death category distribution (e.g., 60% COST_KILLED)
   - Strategy family death rates (e.g., mean-reversion: 80% dead)
   - Correlation: short holding period → higher death rate?
   - Correlation: more parameters → higher death rate?
   - Average cost drag at death
3. Generate recommendations:
   - "80% of dead strategies are short-term mean-reversion → stop generating or fix cost model"
   - "Cost drag averages 2.5x expected → cost assumptions too optimistic"
   - "Strategies with >6 parameters die 3x more often → enforce simplicity"
```

## Acceptance Criteria

- [ ] Cemetery accepts strategy burial with structured death reason and metadata
- [ ] All 10 death categories correctly assigned with category-specific fields
- [ ] Resurrection conditions computed correctly for each death category
- [ ] Weekly scan identifies candidates whose conditions are now met
- [ ] Confidence scoring ranks candidates meaningfully
- [ ] Retry limit enforced: max 3 resurrection attempts, then PERMANENTLY_DEAD
- [ ] Failure pattern mining produces FailurePatternReport when ≥10 entries
- [ ] Pattern mining generates actionable recommendations
- [ ] 1+ strategy resurrected from cemetery and running in new regime (12-month milestone)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Strategy Cemetery | 13.9 | Full cemetery architecture, death categories, resurrection logic |
| Death Categories Table | 13.9 | 10 categories with causes and triggers |
| Postmortem Framework | 15 | Structured postmortem feeding cemetery |
| Governance | 15 | Strategy lifecycle and retirement triggers |
| Postmortem Template | 20.11 | Resurrection conditions field in postmortem |
