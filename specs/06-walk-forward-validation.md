<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Walk-Forward Validation

| Field | Value |
|-------|-------|
| **ID** | M-06 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 11 — Statistical Validation |
| **Status** | `[~]` Hardened |

## Purpose

Walk-forward out-of-sample testing framework. The gate that decides whether a strategy is real or overfit. Without this, every backtest result is in-sample and useless for deployment decisions. OOS metrics are the ONLY metrics that matter for promotion.

## Scope

### In Scope
- Rolling walk-forward analysis with configurable train/test/step windows
- Explicit strategy `fit(...)` phase on train data before OOS evaluation
- OOS/IS split enforcement with configurable embargo
- Per-window BacktestResult collection
- Aggregate OOS metrics
- Dependency-aware confidence intervals on pooled OOS daily returns
- Parameter sensitivity sweep (vary N parameters, check sign stability)
- Cost sensitivity analysis (run at 1x, 1.5x, 2x cost multiplier)
- Minimum acceptance thresholds (configurable, default: aggregate OOS Sharpe > 0.3, CI lower bound > 0, DSR > 0.95)

### Out of Scope (Deferred)
- Purged cross-validation
- Bayesian optimization of parameters
- Monte Carlo path perturbation
- Nested validation
- Regime-segmented validation

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-05: Backtest Engine | Runs individual backtests per window | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| Paper Trading Milestone | Strategy must pass walk-forward before paper | Hard |

## Interface

### Public API

```python
@dataclass(frozen=True)
class WalkForwardConfig:
    min_train_days: int
    test_days: int
    step_days: int
    embargo_days: int
    bootstrap_samples: int
    bootstrap_block_size: int
    min_independent_windows: int
    n_strategies_tested: int
    min_deflated_sharpe: float
    risk_free_rate: float

@dataclass(frozen=True)
class WalkForwardResult:
    windows: tuple[WalkForwardWindow, ...]
    evaluation_window_ids: tuple[int, ...]
    effective_window_count: int
    mean_oos_return: float
    mean_oos_sharpe: float
    aggregate_oos_sharpe: float
    sharpe_ci_lower: float
    sharpe_ci_upper: float
    deflated_sharpe: float
    passes_gate: bool
    gate_reasons: tuple[str, ...]

class WalkForwardAnalyzer:
    def run(self, strategy_factory, config: WalkForwardConfig) -> WalkForwardResult:
        """Run full walk-forward analysis. strategy_factory creates
        a fresh strategy instance per window with explicit fit/evaluate
        separation."""
```

## Key Design Decisions

1. **Explicit train/evaluate contract**: walk-forward validation now requires strategies to implement `fit(data, train_start, train_end)` so train-only fitting is enforceable rather than implied.
2. **Conservative defaults**: default `step_days == test_days`, and `embargo_days` inserts a gap between train and test.
3. **Independent inference set**: gates are computed on a non-overlapping OOS subset, even if a caller requests denser overlapping windows.
4. **Block bootstrap on daily returns**: confidence intervals are derived from pooled OOS daily returns using a block bootstrap, not a naïve iid bootstrap on a handful of window Sharpes.
5. **Multiple-testing control**: promotion now includes deflated Sharpe with explicit `n_strategies_tested`.
6. **Gate is binary**: `passes_gate` is still strict True/False, but it now fails closed on insufficient independent evidence.

## Acceptance Criteria

- [ ] Walk-forward produces per-window OOS results for 10+ year backtest
- [ ] Block-bootstrap CI computed on pooled OOS returns
- [ ] A known-overfit strategy (random signal) is correctly rejected (passes_gate = False)
- [ ] A known-robust strategy (momentum on Nifty) passes gates if edge is real
- [ ] Strategies without `fit(...)` are rejected by walk-forward validation
- [ ] Overlapping windows do not inflate gate evidence because inference uses an independent OOS subset
- [ ] Parameter sweep produces sensitivity heatmap
- [ ] Cost sensitivity shows metrics at 1x, 1.5x, 2x costs
- [ ] No data leakage between train/test windows (explicit fit/evaluate separation)

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Walk-forward windows too short for Indian market regimes | MEDIUM | Use 7yr train minimum. If data < 10yr, use 5yr train / 6mo test. |
| Overfitting the walk-forward parameters themselves | LOW | Use standard academic configurations. Don't optimize window sizes. |
| Bootstrap CI misleading for non-normal returns | MEDIUM | Use block bootstrap, DSR, and fail closed on too few independent windows. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Walk-forward design | 11.4-11.5 | Rolling analysis framework |
| Acceptance standards | 11.10 | Minimum thresholds |
| False discovery control | 11.7 | Multiple hypothesis correction |
| Parameter stability | 11.6 | Sensitivity testing |
