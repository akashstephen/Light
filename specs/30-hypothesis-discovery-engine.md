<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Hypothesis Discovery Engine

| Field | Value |
|-------|-------|
| **ID** | M-30 |
| **Phase** | 6 |
| **Priority** | P1 Critical |
| **Effort** | 4-6 weeks |
| **Architecture Refs** | Section 5 — Hypothesis Discovery Engine, Section 6 — Research Harness |
| **Status** | `[~] Hardened` |

## Purpose

Produce candidate hypotheses autonomously — not just test manually supplied ones. Adapts the Karpathy `autoresearch` pattern (cloned in `autoresearch/` and `autoresearch-mlx/`): an autonomous agent that proposes modifications, runs fixed-budget experiments, evaluates against immutable metrics, and keeps or discards results via git. Light adapts this to strategy discovery with 7 hypothesis generators and a structured research queue.

## Scope

### In Scope
- Hypothesis manifest schema (HYP-XXXXXX IDs, versioned, immutable once registered)
- 7 hypothesis generators:
  1. **Human Researcher** — manual intake with schema validation and deduplication
  2. **Factor Library Recombinator** — combinatorial search over atomic factors (max 3 factors, anti-garbage controls)
  3. **Mutation Engine** — parameter perturbation and structural mutations of passing/near-miss strategies
  4. **Anomaly Scanner** — nightly batch scans for statistical anomalies across instruments/timeframes
  5. **Postmortem Analyzer** — cluster failures by regime, identify cost-killed strategies, simplify overfit strategies
  6. **Regime Change Detector** — trigger re-evaluation of archived hypotheses when regime changes
  7. **LLM Hypothesis Agent** — natural language to formal manifest (build last, lowest priority)
- Priority ranking system (exploitation vs exploration balance)
- Deduplication via signal similarity threshold (0.85)
- Anti-garbage controls:
  - Max 500 candidates per generation cycle, top 50 by novelty queued
  - Max 200 hypotheses in queue (staleness expiry at 90 days)
  - Max 8 free parameters per hypothesis
  - Max 5 mutation generations (parent-depth limit)
  - Max 50 new hypotheses per day
  - Max 10 OOS tests per month (research budget)
- Hypothesis lifecycle state machine (registered → queued → running → passed/failed → promoted/archived)
- Hypothesis DAG tracking (parent-child lineage)
- Autonomous research loop (dequeue → backtest → gate evaluation → keep/discard)
- Versioning and reproducibility (ExperimentFingerprint, git tags per hypothesis)
- Durable trial ledger for trial counts, gate reports, and promotion evidence

### Out of Scope (Deferred)
- LLM hypothesis agent (build last — other 6 generators are higher priority)
- Real-time hypothesis generation (batch mode first)
- Multi-objective optimization (single priority score initially)
- Integration with external research databases or academic paper scrapers

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-07: Hypothesis Registry | Hypothesis storage, querying, status updates | Hard |
| M-23: Feature Store | Factor library for recombinator, feature data for signals | Hard |
| M-05: Backtest Engine | Fixed-budget backtesting for each hypothesis | Hard |
| M-04: Cost Engine | Immutable cost model for evaluation (like `prepare.py`) | Soft |
| M-06: Walk-Forward Validation | Walk-forward windows for OOS evaluation | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-31: Alpha Genome Search | Hypothesis registry interface, genome logging | Hard |
| M-32: Strategy Cemetery | Postmortem analyzer feeds cemetery insights back | Soft |

## Data Structures

### Hypothesis Manifest (frozen, immutable after registration)
```
Fields:
  id: str (HYP-XXXXXX pattern)
  version: int (monotonically increasing)
  created_at: datetime
  author: enum (human, recombinator, mutation_engine, anomaly_scanner,
                postmortem_analyzer, regime_detector, llm_agent)
  source: {type, parent_hypothesis_id, mutation_type, description}
  hypothesis_text: str (plain English)
  null_hypothesis: str (default: "This signal has zero predictive power after costs")
  mechanism: enum (risk_premium, behavioral, structural, microstructure,
                   flow, statistical, unknown)
  signal_definition: {formula, features_required, lookback_window, computation_frequency}
  entry_rule: {condition, order_type, timing}
  exit_rule: {condition, stop_loss, profit_target, max_holding_days, trailing_stop}
  instrument_universe: {type, universe, filters}
  holding_period: {expected_days, min_days, max_days}
  expected_edge_bps: float
  estimated_annual_trades: int
  kill_conditions: [{metric, threshold, window, description}]
  acceptance_criteria: {min_sharpe_after_costs: 0.5, max_drawdown: 0.20,
                        min_profit_factor: 1.2, min_worst_regime_sharpe: 0.3,
                        max_param_sensitivity_cv: 0.30, min_trades_for_significance: 100}
  tags: [str]
  git_commit: str
  parent_ids: [str]
  status: enum (registered, queued, running, passed, failed,
                promoted_paper, promoted_live, paused, retired)
```

### ExperimentFingerprint (frozen)
```
Fields:
  hypothesis_id, hypothesis_version, git_commit,
  data_version, cost_model_version, validation_config_version,
  gate_thresholds_version, random_seed
```

### Factor Library (initial set)
```
Price-based: return_Nd, sma_ratio, volatility_Nd, rsi_Nd, atr_Nd
Volume-based: volume_ratio_Nd, obv_slope_Nd
Cross-sectional: rank_return_Nd, rank_volatility_Nd, sector_relative_return_Nd
Derivatives: basis_annualized, india_vix, put_call_ratio, fii_net_position
Breadth: pct_above_sma_Nd, advance_decline_ratio, new_highs_lows
Parameter grid: N in [5, 10, 20, 50, 100, 200]
```

### Mutation Operations
```
Parameter: lookback_window (±20%), entry_threshold (±15%), stop_loss (±25%),
           profit_target (±20%), holding_period (±30%)
Structural: add/remove regime filter (VIX, trend, breadth)
Entry/Exit: change order type, shift timing ±30min, add trailing stop
Universe: narrow/expand, add sector/liquidity filter
Signal: change window, invert, add second signal
```

## Algorithms

### Priority Ranking
```
score = exploitation_bonus (30 if mutation of winner, 20 if near-miss)
      + novelty * 15
      + mechanism_bonus (10 for risk_premium/structural/behavioral, 0 for unknown)
      + source_weight (human=25, postmortem=20, mutation=15, regime=15,
                       anomaly=10, llm=8, recombinator=5)
      + simplicity_bonus (max(0, 10 - n_params))
      + cost_feasibility (+5 if feasible, -20 if not)
      - freshness_penalty (age_days * 0.5)
```

### Gate Evaluation (immutable, like `prepare.py`)
```
sharpe_gate:     result.sharpe_after_costs >= 0.5
drawdown_gate:   result.max_drawdown <= 0.20
profit_gate:     result.profit_factor >= 1.2
regime_gate:     result.worst_regime_sharpe >= 0.3
stability_gate:  result.param_sensitivity_cv <= 0.30
significance_gate: result.n_trades >= 100 and result.deflated_sharpe >= 0.95
walk_forward_gate: result.passes_walk_forward and result.effective_oos_windows >= 3
```

### Autonomous Research Loop
```
1. Dequeue highest-priority hypothesis
2. Run fixed-window backtest (max 300s compute budget)
3. Evaluate against immutable gates, including walk-forward evidence and DSR
4. If all gates pass: mark passed, generate 3 mutation children, enqueue
5. If any gate fails: mark failed, run postmortem extractor, archive
6. Persist trial counts, gate report, and ExperimentFingerprint for reproducibility
7. Require durable promotion evidence before moving to paper/live
```

## Acceptance Criteria

- [ ] Hypothesis manifest schema validated against JSON schema
- [ ] All 6 non-LLM generators produce valid hypothesis manifests
- [ ] Factor recombinator generates ≤500 candidates per cycle with anti-garbage controls
- [ ] Mutation engine creates valid children from passing/near-miss hypotheses
- [ ] Priority ranker correctly orders exploitation vs exploration
- [ ] Deduplication rejects signals with >0.85 similarity
- [ ] Autonomous research loop: dequeue → backtest → gate → keep/discard works end-to-end
- [x] Trial counts and gate reports are durably persisted for discovery candidates
- [x] Promotion to paper/live requires durable evidence linked to a passing trial
- [ ] Hypothesis DAG tracks parent-child lineage correctly
- [ ] Lifecycle state machine enforces valid transitions only
- [ ] 20+ auto-generated hypotheses in first run (6-month milestone)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Hypothesis Discovery Engine | 5 | Full engine design, 7 generators, hypothesis schema |
| Research Harness | 6 | Gate pipeline, stage transitions |
| Priority Ranking | 5.6 | Scoring formula for hypothesis queue |
| Garbage Controls | 5.7 | Anti-explosion controls table |
| Hypothesis DAG | 5.8 | Lineage tracking via parent_ids |
| Lifecycle State Machine | 5.9 | State diagram for hypothesis status |
| Versioning | 5.10 | ExperimentFingerprint, git tagging |
| Immutable Evaluation Config | 5.5.1 | Cost model, validation windows, gate thresholds |
