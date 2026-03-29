# Module: Walk-Forward Validation

| Field | Value |
|-------|-------|
| **ID** | M-06 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 11 — Statistical Validation |
| **Status** | `[ ]` Not Started |

## Purpose

Walk-forward out-of-sample testing framework. The gate that decides whether a strategy is real or overfit. Without this, every backtest result is in-sample and useless for deployment decisions. OOS metrics are the ONLY metrics that matter for promotion.

## Scope

### In Scope
- Rolling walk-forward analysis with configurable train/test/step windows
- OOS/IS split enforcement
- Per-window BacktestResult collection
- Aggregate OOS metrics
- Bootstrap confidence intervals (10,000 resamples on monthly returns)
- Parameter sensitivity sweep (vary N parameters, check sign stability)
- Cost sensitivity analysis (run at 1x, 1.5x, 2x cost multiplier)
- Minimum acceptance thresholds (configurable, default: OOS Sharpe 95% CI lower bound > 0.3)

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
    train_window_years: int    # e.g., 7
    test_window_years: int     # e.g., 1
    step_months: int           # e.g., 6
    min_trades_per_window: int # e.g., 20
    bootstrap_samples: int     # e.g., 10000
    cost_multipliers: tuple[float, ...] # e.g., (1.0, 1.5, 2.0)
    param_variations: dict     # param_name → list of values to sweep

@dataclass(frozen=True)
class WalkForwardResult:
    per_window_results: list[BacktestResult]
    oos_aggregate_metrics: dict       # Sharpe, CAGR, max_dd from OOS only
    bootstrap_ci: dict                # {"sharpe_95_lower": X, "sharpe_95_upper": Y}
    param_sensitivity: pd.DataFrame   # param_value × metric grid
    cost_sensitivity: dict            # cost_multiplier → metrics
    passes_gate: bool                 # True if meets minimum acceptance

class WalkForwardAnalyzer:
    def run(self, strategy_factory, config: WalkForwardConfig) -> WalkForwardResult:
        """Run full walk-forward analysis. strategy_factory creates
        a fresh strategy instance per window (no state leakage)."""
```

## Key Design Decisions

1. **Rolling walk-forward**: Slide train/test windows forward. Default: 7yr train, 1yr test, 6mo step. This produces ~6-8 OOS windows over 10 years of data.
2. **Fresh strategy per window**: `strategy_factory` creates a new instance per window. No state leakage between windows.
3. **Bootstrap CI on monthly returns**: Resample monthly OOS returns 10,000 times. Compute 95% CI on Sharpe. If lower bound < 0.3, reject.
4. **Parameter sensitivity**: Vary lookback, threshold, rebalance freq within reasonable ranges. If sign of Sharpe changes, strategy is fragile → reject.
5. **Cost sensitivity**: If strategy is unprofitable at 1.5x costs, it's too fragile for live deployment.
6. **Gate is binary**: passes_gate is True/False. No "maybe." Either the evidence supports deployment or it doesn't.

## Acceptance Criteria

- [ ] Walk-forward produces per-window OOS results for 10+ year backtest
- [ ] Bootstrap CI computed (verified against manual calculation or statsmodels)
- [ ] A known-overfit strategy (random signal) is correctly rejected (passes_gate = False)
- [ ] A known-robust strategy (momentum on Nifty) passes gates if edge is real
- [ ] Parameter sweep produces sensitivity heatmap
- [ ] Cost sensitivity shows metrics at 1x, 1.5x, 2x costs
- [ ] No data leakage between train/test windows (fresh strategy per window)

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Walk-forward windows too short for Indian market regimes | MEDIUM | Use 7yr train minimum. If data < 10yr, use 5yr train / 6mo test. |
| Overfitting the walk-forward parameters themselves | LOW | Use standard academic configurations. Don't optimize window sizes. |
| Bootstrap CI misleading for non-normal returns | MEDIUM | Supplement with parametric tests if returns are highly skewed. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Walk-forward design | 11.4-11.5 | Rolling analysis framework |
| Acceptance standards | 11.10 | Minimum thresholds |
| False discovery control | 11.7 | Multiple hypothesis correction |
| Parameter stability | 11.6 | Sensitivity testing |
