<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Alpha Genome Search

| Field | Value |
|-------|-------|
| **ID** | M-31 |
| **Phase** | 6 |
| **Priority** | P2 Parallel |
| **Effort** | 3-4 weeks |
| **Architecture Refs** | Section 13.8 — Alpha Genome Search |
| **Status** | `[~] Experimental / Quarantined` |

## Purpose

Represent trading strategies as **genomes** — structured, composable representations with 6 genes — and use evolutionary algorithms to search for novel strategies by mutating and recombining successful genomes. The key insight is not that evolution finds "optimal" strategies, but that it explores surprising corners of the strategy space that would otherwise be missed by hand-design.

## Scope

### In Scope
- 6-gene genome schema:
  1. **Universe Gene** — what instruments to trade (8 alleles)
  2. **Signal Gene** — expression tree of operators (max depth 5, 30+ operators)
  3. **Entry Gene** — direction, threshold, confirmation, timing
  4. **Exit Gene** — holding period, stop-loss, take-profit, trailing stop, signal reversal
  5. **Sizing Gene** — fixed fraction, vol target, Kelly, equal weight
  6. **Filter Gene** — trend, volatility, liquidity, calendar regime filters
- Evolutionary algorithm:
  - Population size: 50-100 genome instances
  - Tournament selection (k=5)
  - Gene-level crossover (each gene independently inherits from parent A or B)
  - Component mutation (modify one random gene)
  - Elitism: top 10% survive unmutated
  - Default rates: crossover 0.70, mutation 0.15
- OOS-only fitness evaluation (strict — uses Research Harness Section 6)
- Convergence detection (mean fitness plateau or diversity < threshold)
- Diversity tracking (pairwise Hamming distance on encoded genomes)
- Mutation history tracking per genome
- Optional durable trial-ledger logging for evaluated genomes
- Seeding options: random, known-good strategies, or hybrid (50/50, recommended)

### Out of Scope (Deferred)
- Multi-objective evolutionary optimization (single fitness: OOS Sharpe)
- Co-evolution of complementary strategy pairs
- Intraday-frequency genome search (daily-frequency only initially, due to compute cost)
- Automatic deployment of evolved genomes (blocked until they re-enter the governed discovery/promotion path)
- Neural architecture search for signal genes

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-30: Hypothesis Discovery | Hypothesis registry interface for genome logging | Hard |
| M-05: Backtest Engine | OOS fitness evaluation (full backtest per genome) | Hard |
| M-23: Feature Store | Factor data for signal gene evaluation | Hard |
| M-33: Online Cost Calibration | Calibrated cost model for realistic fitness eval | Soft |
| M-06: Walk-Forward Validation | Walk-forward windows for OOS evaluation | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-32: Strategy Cemetery | Archive failed genomes, track genome field in cemetery entries | Soft |
| M-18: Strategy Registry | Register successful genomes as strategy candidates | Soft |

## Data Structures

### Strategy Genome
```
Fields:
  id: str (auto-generated UUID)
  genome_version: str ("1.0")
  genes: {
    universe_gene: allele from [nifty_only, banknifty_only, nifty_and_banknifty,
                                top_20_fno, top_50_fno, nifty50_equity,
                                sector_etfs, liquid_stock_futures]
    signal_gene: ExpressionTree (operators, max_depth=5)
    entry_gene: {direction, signal_threshold, confirmation_required, entry_timing}
    exit_gene: {max_holding_days, stop_loss_atr_mult, take_profit_atr_mult,
                trailing_stop, signal_reversal_exit, time_decay_exit}
    sizing_gene: {method, vol_target_pct, max_position_pct}
    filter_gene: {trend_filter, vol_filter, liquidity_filter, calendar_filter}
  }
  parent_ids: [str]
  mutation_history: [str]
  generation: int
  fitness: float (OOS Sharpe)
```

### Signal Gene Operators (30+)
```
Time-series: returns(period), sma(period), ema(period), std(period),
             zscore(period), rsi(period), atr(period), volume_ratio(period),
             max_rolling(period), min_rolling(period)
Cross-sectional: rank_cross_sectional()
Derivatives: iv_percentile(period), skew_25d(), pcr_change(period)
Flow: fii_flow_zscore(period), breadth_ratio(period)
Arithmetic: add, subtract, multiply, divide, abs, sign
Logical: greater_than, less_than, and, or, not
Temporal: lag(periods), diff(periods)
```

### Parameter Ranges
```
Entry:
  signal_threshold: float [-3.0, 3.0]
  direction: [long_only, short_only, long_short]
  confirmation: [none, volume, breadth, vix_filter]
  timing: [signal_bar_close, next_bar_open, vwap_next_bar]

Exit:
  max_holding_days: int [1, 60]
  stop_loss_atr_mult: float [0.5, 5.0]
  take_profit_atr_mult: float [1.0, 10.0]
  trailing_stop: bool
  signal_reversal_exit: bool

Sizing:
  method: [fixed_fraction, vol_target, kelly_fraction, equal_weight]
  vol_target_pct: float [5.0, 30.0]
  max_position_pct: float [5.0, 50.0]
```

### GenerationStats
```
Fields:
  generation: int
  best_fitness: float
  mean_fitness: float
  median_fitness: float
  diversity: float (mean pairwise Hamming distance)
  n_passing: int (genomes with fitness > 0.5)
```

### GenomeSearchConfig
```
Fields:
  population_size: int (default 50)
  mutation_rate: float (default 0.15)
  crossover_rate: float (default 0.70)
  elitism_fraction: float (default 0.10)
  max_generations: int (default 50, hard cap)
  tournament_size: int (default 5)
  min_oos_trades: int (default 30)
  max_generations_per_day: int (default 5)
```

## Algorithms

### Evolutionary Loop
```
1. Initialize population (hybrid: 50% seeded from known strategies, 50% random)
2. For each generation (max 50):
   a. Evaluate fitness for all genomes:
      - Run full backtest through Research Harness
      - Fitness = OOS Sharpe (0.0 if < 30 trades)
      - Log every genome to hypothesis registry
   b. Record GenerationStats (best, mean, median, diversity, n_passing)
   c. Check convergence (plateau in mean fitness OR diversity < 0.2)
   d. Elitism: top 10% survive to next generation unmutated
   e. Fill remaining slots:
      - Tournament select 2 parents (k=5)
      - With prob 0.70: gene-level crossover (each gene from A or B independently)
      - With prob 0.15: mutate one random gene component
   f. Replace population
3. Return: top 10 genomes, generation history, total evaluations, diversity trajectory
```

### Gene-Level Crossover
```
For each of 6 genes independently:
  With prob 0.5: inherit from parent A
  Else: inherit from parent B
Child records parent_ids = [A.id, B.id]
```

### Component Mutation
```
1. Select random gene from {universe, signal, entry, exit, sizing, filter}
2. Replace that gene with a new random value from its allele/parameter space
3. Append mutation type to mutation_history
```

### Diversity Measurement
```
1. Encode each genome as a fixed-length binary/categorical vector
2. Compute pairwise Hamming distance for all genome pairs
3. Return mean distance
4. Alert if diversity < 0.2 (population has converged too aggressively)
```

### Convergence Detection
```
Converged if any:
- Mean fitness has not improved by >0.01 for 5 consecutive generations
- Population diversity < 0.2
- Max generations (50) reached
```

## Safeguards (Critical)

1. Fitness computed on **OUT-OF-SAMPLE data only** — never in-sample
2. Each genome tested through full Research Harness (cost modeling + statistical validation)
3. Genomes with < 30 OOS trades → fitness = 0
4. Maximum 50 generations (hard cap, prevents OOS overfitting)
5. Maximum 5 generations per day (compute budget)
6. When a trial ledger is configured, evaluated genomes are durably logged with
   quarantine metadata
7. Returned top genomes are explicitly marked `promotion_state="quarantined"`
8. Search is HYPOTHESIS GENERATION, not deployment

## Acceptance Criteria

- [ ] Genome schema represents all 6 genes with correct alleles/ranges
- [ ] Expression tree signal gene respects max depth 5
- [ ] Tournament selection correctly selects from k=5 candidates
- [ ] Gene-level crossover produces valid children from any 2 parents
- [ ] Component mutation modifies exactly one gene and tracks history
- [ ] Elitism preserves top 10% across generations
- [ ] Fitness = 0 for genomes with < 30 OOS trades
- [ ] Diversity metric computed correctly via pairwise Hamming
- [ ] Convergence detection halts search when appropriate
- [x] When configured with a trial ledger, evaluated genomes are durably logged
- [x] Exported top genomes are explicitly quarantined from production promotion
- [ ] Control test: 100 evolved genomes produce 2x+ pass rate vs 100 random genomes

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Alpha Genome Search | 13.8 | Full genome schema, evolutionary algorithm, safeguards |
| Research Harness | 6 | Gate pipeline used for fitness evaluation |
| Hypothesis Discovery | 5 | Registry interface for genome logging |
| Statistical Validation | 11 | Required validation for any "fit" genome |
