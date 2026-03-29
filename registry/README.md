# Hypothesis Registry

Pre-registration system for research hypotheses. Every trading idea is recorded
**before** testing to prevent p-hacking and data snooping.

## Directory layout

```
registry/
├── hypotheses/          # Hypothesis JSON files (HYP-NNNNNN.json)
├── experiments/         # Experiment configs linked to hypotheses
├── pre_registrations/   # Locked pre-registration records with content hashes
├── postmortems/         # Failure analysis (manual)
└── strategies/          # Promoted strategy configs
```

## Lifecycle

```
DRAFT → SUBMITTED → PRE_REGISTERED → TESTING → TEST_COMPLETE
        → PROMOTED_TO_PAPER → PROMOTED_TO_LIVE

Any status → CEMETERY (terminal — hypothesis is dead)
```

Transitions are **forward-only**. A hypothesis can be sent to `CEMETERY` from
any state, but can never leave it.

## Usage

```python
from pathlib import Path
from light.research.registry import HypothesisRegistry

registry = HypothesisRegistry(Path("registry"))

# Create a hypothesis
hyp_id = registry.create_hypothesis({
    "hypothesis_statement": "Momentum top-quintile outperforms ...",
    "mechanism": "Behavioral underreaction ...",
    "null_hypothesis": "After costs, effect is zero",
    "signal_definition": {"type": "momentum", "lookback_days": 252},
    "instrument_universe": "nifty200",
    "entry_rule": "Top quintile, equal weight, monthly rebalance",
    "exit_rule": "Exit when out of top quintile",
    "test_plan": "Walk-forward: 7yr train, 1yr test, 6mo step",
    "kill_criteria": "OOS Sharpe < 0.3; max DD > 20%",
    "author": "akash",
    "tags": ["momentum", "equity"],
})

# Submit for review
from light.core.types import HypothesisStatus
registry.transition_status(hyp_id, HypothesisStatus.SUBMITTED)

# Pre-register (locks the hypothesis and records a content hash)
pre_reg_id = registry.pre_register(hyp_id)

# Create an experiment
exp_id = registry.create_experiment(
    hyp_id,
    backtest_config={"start": "2015-01-01", "end": "2024-01-01"},
    walk_forward_config={"train_years": 7, "test_years": 1, "step_months": 6},
)

# After testing, advance through the lifecycle
registry.transition_status(hyp_id, HypothesisStatus.TESTING)
registry.transition_status(hyp_id, HypothesisStatus.TEST_COMPLETE)

# Or send it to the cemetery if it fails
registry.transition_status(hyp_id, HypothesisStatus.CEMETERY)
```

## Required fields

Every hypothesis must include:

| Field                  | Description                                    |
|------------------------|------------------------------------------------|
| `hypothesis_statement` | What you believe will happen                   |
| `mechanism`            | Why you believe it (economic rationale)         |
| `null_hypothesis`      | What would disprove it                         |
| `signal_definition`    | Precise signal/indicator specification         |
| `instrument_universe`  | Which instruments to trade                     |
| `entry_rule`           | When to enter a position                       |
| `exit_rule`            | When to exit a position                        |
| `test_plan`            | How to test (walk-forward spec, min trades)    |
| `kill_criteria`        | When to abandon the hypothesis                |
| `author`               | Who proposed it                                |
| `tags`                 | Categories for filtering                       |
