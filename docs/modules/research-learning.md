<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Research & Learning Modules

Modules M-30 through M-33 form the autonomous research layer: hypothesis discovery, alpha genome search, strategy cemetery, and online cost calibration. These modules enable systematic, governed strategy generation with durable promotion evidence.

---

## Table of Contents

- [Hypothesis Discovery Engine (`light.research.discovery`)](#hypothesis-discovery-engine)
- [Alpha Genome Search (`light.research.genome_search`)](#alpha-genome-search)
- [Strategy Cemetery (`light.research.cemetery`)](#strategy-cemetery)
- [Online Cost Calibration (`light.costs.calibrator`)](#online-cost-calibration)

---

## Hypothesis Discovery Engine

**Module:** `light.research.discovery`
**Spec:** [M-30 — Hypothesis Discovery Engine](../specs/30-hypothesis-discovery-engine.md)

Generates trading hypotheses from combinatorial signal primitives. Uses durable trial ledgers and explicit promotion gates to prevent multiple-testing overfitting. Every candidate must accumulate out-of-sample evidence before promotion.

### Key Capabilities

| Feature | Description |
|---------|-------------|
| Signal generators | Combinatorial primitives (momentum, mean-reversion, volatility breakout) |
| Priority ranking | DSR-aware scoring (Deflated Sharpe Ratio) |
| Durable trial ledger | Immutable audit of every trial, gate result, and promotion decision |
| Immutable gates | Explicit fit/evaluate contracts with embargoed windows |

### Usage

```python
from light.research.discovery import DiscoveryEngine

engine = DiscoveryEngine(
    data_store=data_store,
    feature_store=feature_store,
    trial_ledger=trial_ledger,
)

candidates = engine.discover(
    universe="nifty200",
    lookback_days=252,
    max_candidates=100,
)

for candidate in candidates:
    print(candidate.hypothesis_id, candidate.dsr_score)
```

---

## Alpha Genome Search

**Module:** `light.research.genome_search`
**Spec:** [M-31 — Alpha Genome Search](../specs/31-alpha-genome-search.md)

Evolutionary search over strategy genomes (parameter trees). Supports crossover, mutation, quarantine-aware trial logging, and resurrection scans from the cemetery.

### Genome Structure

A genome encodes:
- Signal composition (which primitives, how combined)
- Hyperparameters (lookbacks, thresholds, position sizing)
- Risk parameters (max drawdown, vol target, stop rules)

### Key Capabilities

- **Crossover** — Combines successful parent genomes
- **Mutation** — Perturbs parameters within bounded neighborhoods
- **Quarantine** — New genomes must pass a minimum trial count before promotion
- **Resurrection** — Periodically scans cemetery for potentially viable strategies

### Usage

```python
from light.research.genome_search import GenomeSearch

search = GenomeSearch(
    population_size=50,
    mutation_rate=0.15,
    crossover_rate=0.7,
)

next_generation = search.evolve(
    current_population=population,
    fitness_fn=lambda g: g.sharpe_out_of_sample,
)
```

---

## Strategy Cemetery

**Module:** `light.research.cemetery`
**Spec:** [M-32 — Strategy Cemetery](../specs/32-strategy-cemetery.md)

Durable graveyard for failed strategies. Preserves failure mode analysis, performance snapshots, and resurrection metadata. Prevents re-discovering known-bad strategies.

### Key Capabilities

| Feature | Description |
|---------|-------------|
| Burial | Records strategy genome, failure reason, and final metrics |
| Failure mining | Extracts common failure patterns across cemetery population |
| Resurrection scan | Periodic re-evaluation with new data or relaxed gates |
| Deduplication | Jaccard similarity prevents near-duplicate re-burial |

### Usage

```python
from light.research.cemetery import Cemetery

cemetery = Cemetery(path="registry/cemetery")
cemetery.bury(
    strategy_id="STRAT-00042",
    reason="insufficient_out_of_sample_sharpe",
    final_metrics=metrics,
)

# Check if a new candidate is too similar to a buried strategy
if cemetery.is_similar(candidate_genome, threshold=0.85):
    print("Candidate resembles failed strategy; skip")
```

---

## Online Cost Calibration

**Module:** `light.costs.calibrator`
**Spec:** [M-33 — Online Cost Calibration](../specs/33-online-cost-calibration.md)

Live cost model calibration using EWMA models, IST time buckets, and robust outlier rejection. Compares predicted costs against actual fills to detect broker or market regime changes.

### Key Capabilities

- **EWMA models** — Exponentially weighted moving average per instrument and time bucket
- **IST bucketing** — Pre-open, opening hour, mid-day, closing hour
- **Outlier rejection** — Median-absolute-deviation guard before updating EWMA
- **Decay scheduling** — Older observations weighted less as market regimes shift

### Usage

```python
from light.costs.calibrator import CostCalibrator

calibrator = CostCalibrator(
    half_life_days=30,
    outlier_z_threshold=3.0,
)

# After each live fill
prediction = cost_engine.predict_costs(order)
actual = fill.actual_costs
calibrator.observe(
    instrument="RELIANCE",
    time_bucket="mid_day",
    predicted=prediction.total,
    actual=actual.total,
)

# Updated cost model
updated_rates = calibrator.current_rates("RELIANCE")
```

---

## Cross-Module Data Flow

```mermaid
flowchart LR
    Discovery["DiscoveryEngine"] --> Trial["TrialLedger"]
    Trial --> Gate{"Promotion Gate"}
    Gate -->|pass| Genome["GenomeSearch"]
    Gate -->|fail| Cemetery["Cemetery"]
    Genome --> Trial
    Cemetery -->|resurrection| Discovery
    LiveFills["Live Fills"] --> Calibrator["CostCalibrator"]
    Calibrator --> CostEngine["CostEngine"]
```

---

## Test Coverage

| Test File | Tests | Key Validations |
|-----------|:-----:|-----------------|
| `test_discovery.py` | 46 | Hypothesis generators, DSR scoring, durable ledger, immutable gates |
| `test_genome_search.py` | 46 | Genome schema, evolution, crossover, mutation, quarantine |
| `test_cemetery.py` | 22 | Burial, resurrection, failure mining, deduplication |
| `test_cost_calibrator.py` | 24 | EWMA, IST buckets, outlier rejection, decay |
