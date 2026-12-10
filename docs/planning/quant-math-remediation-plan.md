<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Quant Math Remediation Plan (2026-12-10)

This plan fixes the issues in the [Known Issues](../known-issues.md) register
(KI-001 to KI-023), filed on GitHub as issues #1 to #23. Progress is tracked in
[issue #24](https://github.com/akashstephen/Light/issues/24). The plan gives the
order of work for tonight's session, a design spec for each change (C1–C10), the
reference values to pin in tests, and the exact tests each change breaks.

The test fallout was measured, not guessed. Each fix was prototyped on a
scratch copy of the repo and the full suite was run against it (baseline:
1,156 passed, 1 warning).

---

## Summary

The audit found four things that make Light's evidence untrustworthy:

1. **The promotion gate's deflated Sharpe ratio is unit-inconsistent**
   ([KI-001](../known-issues.md#ki-001)). It passes 44.5% of zero-edge
   strategies at N = 1, and it rejects real edges on long track records.
2. **Options risk is measured on premium** ([KI-002](../known-issues.md#ki-002)).
   A grouped short strangle worth 144× equity in notional passes every gateway
   check.
3. **Two latent traps:** the replay simulator fills on the bar the strategy is
   looking at ([KI-003](../known-issues.md#ki-003)), and the discovery
   drawdown gate passes negative drawdowns
   ([KI-004](../known-issues.md#ki-004)).
4. **Backtests ignore calibrated costs,** and slippage on cheap options rounds
   to zero ([KI-005](../known-issues.md#ki-005)).

**Tonight's target:**

- **Must land:** Batches 0–2. They cover the kernel, the DSR fix, the replay
  fix, the drawdown guard, and the quick cost and numerics fixes.
- **Stretch:** Batches 3–4. They consolidate the metrics and sign the slippage.
- **Start:** Batch 5, option exposure in the gateway.

---

## Ground rules

- **Tests first.** Add the reference-value test, watch it fail on the old code,
  then change the code.
- **Never move a reference value to match the code.** If they disagree, the code
  is wrong until a paper or an independent implementation says otherwise.
- **Write units into the name or the docstring.** Say per-period or annualized;
  fraction, percent, or bps; drawdown as a positive fraction; kurtosis as
  non-excess (normal = 3).
- **One formula, one home.** New math goes in `light.quant`; callers import it.
  Don't re-derive a formula inline ([KI-020](../known-issues.md#ki-020)).
- **Keep the existing rules.** Use fakes, not mocks (ADR-0005). No look-ahead
  (ADR-0004). Put cross-module dataclasses in `core/types.py` and protocols in
  `core/protocols.py`.
- **Every batch ends green:**

  ```bash
  uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest -q
  ```

- **Every batch closes its issues.** Put `Fixes #N` in the commit or pull
  request for each issue it resolves, and name the test that now guards it. Use
  `Refs #N` for partial work, and tick the item in the
  [tracking issue](https://github.com/akashstephen/Light/issues/24). Issue
  numbers match the IDs: KI-001 is #1, KI-023 is #23.

---

## Decisions to confirm before starting

Each decision has a recommendation. If nobody objects, take it and move on.

| # | Decision | Recommendation | Why |
|---|---|---|---|
| D1 | Floor the cross-trial Sharpe dispersion at the null value 1/√(T−1)? | **Yes** | Never makes the gate easier than "all trials are noise". Highly correlated trials still get the conservative value. |
| D2 | Count trials across all ledger sources (discovery plus genome search)? | **Yes for now.** Report counts per source; add effective-N clustering later. | Conservative and matches today's behaviour. Genome trials are near-duplicates, which clustering will fix properly. |
| D3 | Re-run past gate decisions under the corrected DSR? | **Yes, as a report only.** List the trials whose outcome flips; people decide what to do. | Evidence recorded under the old formula is suspect in both directions. |
| D4 | Replay fill timing | **Next-bar open.** Market orders fill at the open ± half the spread. A limit that gaps through fills at the open. | Matches `BacktestConfig.fill_model = "next_bar_open"`. |
| D5 | Drawdown sign | **Keep the engine's negative `BacktestMetrics.max_drawdown` tonight and fence the boundary.** Flip it in one later PR. | A flip touches `test_backtest_engine.py:1021`, `test_first_backtest.py:428`, walk-forward `max_oos_drawdown`, and dashboards. A boundary guard removes the trap at no cost. |
| D6 | Option-risk defaults (C4) | `max_stress_loss_pct = 0.10`, `max_short_option_notional_multiple = 5.0`, `max_net_delta_notional_pct = 1.0` | Starting points only; trading owner to sign off. The strangle from KI-002 fails all three. |
| D7 | Port formulas or depend on `qtmath`? | **Port** the handful we need into `light.quant`, cite the papers, and pin the values. | No new runtime dependency and Apache-2.0 headers stay uniform. If code is copied verbatim, add MIT attribution to `NOTICE` (see C10). |

---

## Tonight's batches

Size: **S** is under 1 hour, **M** is 1–3 hours, **L** is over 3 hours.

| Batch | Scope | Fixes | Size | Tonight |
|---|---|---|---|---|
| 0 | `light.quant` scaffolding and reference tests | KI-020, KI-021 (start) | S | Must |
| 1 | C1: deflated Sharpe, PSR, MinTRL; wire into walk-forward and discovery | KI-001 | M | Must |
| 2 | C2 replay next-bar fills; C3 drawdown guard; KI-017; KI-005 tick rounding | KI-003, KI-004, KI-017, KI-005 (part) | S | Must |
| 3 | C3 metric consolidation and labels | KI-006, KI-015, KI-020 | M | Stretch |
| 4 | C5 signed slippage, arrival price, shadow mid, implementation shortfall | KI-007, KI-016 | M | Stretch |
| 5 | C4 option exposure in the risk gateway | KI-002, KI-011 (part) | L | Start |
| Later | C5 remainder, C6, C7, C8, C9, C10 remainder | KI-005, KI-008 to KI-014, KI-018, KI-019, KI-021 to KI-023 | — | No |

### Batch 0 — Kernel scaffolding (S)

- [ ] Add `TRADING_DAYS_PER_YEAR: Final = 252` to `src/light/core/constants.py`.
- [ ] Create `src/light/quant/` with `__init__.py`, `units.py`,
      `significance.py`, and `performance.py`. Use the signatures in
      [C1](#c1) and [C3](#c3). Give each module the SPDX header and a module
      docstring that states its units.
- [ ] Create `tests/unit/test_quant_significance.py` and
      `tests/unit/test_quant_performance.py` with reference values R1–R9 and
      R16 ([Reference values](#reference-values)). Write them before the
      functions.
- **Done when** `mypy src/` is clean, the new tests pass, and nothing outside
  `light.quant` has changed.

### Batch 1 — Deflated Sharpe (C1, M)

- [ ] Kernel functions in `light.quant.significance` ([C1](#c1)).
- [ ] Turn `light.backtest.walk_forward.deflated_sharpe_ratio` into an adapter
      that takes an annualized Sharpe and delegates to the kernel. Fix the
      docstring: units, and Bailey & López de Prado (2014) rather than
      Harvey-Liu-Zhu.
- [ ] Walk-forward config: make `n_strategies_tested` an `int | None` with
      default `None`, add `trial_sharpe_std`, and fail closed when no trial
      count is given.
- [ ] Add `ExperimentTrialLedger.trial_sharpe_std()`.
- [ ] Discovery: add the `trial_sharpe_std` field, apply the null floor (D1),
      always recompute DSR, and persist the DSR inputs in the gate report.
- [ ] Rewrite `TestDeflatedSharpe` against R10–R14 and add R15 as a `slow`
      test.
- [ ] Migrate the two `_passing_metrics` fixtures ([Test migration](#test-migration)).
- [ ] Docs: replace `math-hardening.md` §B5 with the corrected formula, and
      update the `deflated_sharpe` row in `docs/modules/backtest-research.md:305`.
- [ ] Write the D3 report: trials whose gate outcome flips.
- [ ] Put `Fixes #1` in the commit or pull request.
- **Done when** the suite is green, R7 (the paper's worked example) passes, and
  `grep -rn "Harvey-Liu-Zhu" src/` returns nothing.

### Batch 2 — Quick fixes (S)

- [ ] **C2:** replay fills on the next bar. Add the look-ahead regression test
      and migrate 2 tests ([C2](#c2)).
- [ ] **C3a:** add a `BacktestMetricsSummary.__post_init__` guard that rejects
      `max_drawdown` outside [0, 1]. Test that −0.35 raises. Measured fallout:
      0 tests.
- [ ] **KI-017:** compute the drawdown with
      `np.divide(..., where=peak > 0)` in `engine.py:648`. Rewrite
      `TestDrawdownDivByZero` to call the kernel instead of copying the
      expression; after that the suite has **0 warnings**.
- [ ] **KI-005 quick win:** round option fills to the ₹0.05 tick in the adverse
      direction ([C5](#c5), part 1). Measured fallout: 0 tests.
- **Done when** the suite is green with 0 warnings and the commits carry
  `Fixes #3` and `Fixes #17`. #4 and #5 stay open: the guard and the tick
  rounding are only their first parts. Use `Refs #4` and `Refs #5`, and tick
  those two items in the
  [tracking issue](https://github.com/akashstephen/Light/issues/24).

### Batch 3 — Metric consolidation (C3, M, stretch)

- [ ] Route every Sharpe, volatility, and drawdown call site through
      `light.quant.performance` (see the table in [C3](#c3)).
- [ ] Label every Sharpe: "Sharpe (rf = 0)" or "Excess Sharpe (rf = 6%)".
- [ ] Fix the feature-store docstring (KI-015).
- Measured on the prototype: moving the dashboard and health score to ddof = 1
  breaks 0 tests.
- **Done when** `√252` and `sqrt(252)` appear only in `light.quant` and
  `core/constants.py`, and the commits carry `Fixes #6`, `Fixes #15`, and
  `Fixes #20`.

### Batch 4 — Signed costs (C5 part 2, M, stretch)

- [ ] Signed slippage against the arrival mid in `calibrator.py` and
      `live_ops.py`.
- [ ] Record `arrival_price` on `CostObservation`.
- [ ] Normalize the shadow spread by mid.
- [ ] Add `implementation_shortfall`.
- [ ] `within_tolerance` checks both mean signed and mean absolute slippage.
- Measured on the prototype: signed slippage breaks 0 tests. **The new tests
  are the only guard,** so write them first.
- **Done when** the commits carry `Fixes #7` and `Fixes #16`.

### Batch 5 — Option exposure (C4, L, start)

- [ ] Add the types, the protocol, and `light.quant.risk.stress_grid_pnl`.
- [ ] Add the gateway checks, including the fail-closed rule for short options.
- [ ] Add a shared fake provider in `tests/conftest.py` and migrate 3 tests.
- [ ] Add the strangle regression test.
- **Done when** the KI-002 strangle is rejected with a stress-loss reason and a
  bounded call spread is still accepted. That closes #2 for paper trading;
  say so in the closing commit.

---

## Change specs

<a id="c1"></a>

### C1 — Deflated Sharpe, PSR, and MinTRL ([KI-001](../known-issues.md#ki-001))

**Kernel: `src/light/quant/significance.py`.** Every Sharpe in this module is
per period, and kurtosis is non-excess.

```python
EULER_GAMMA = 0.5772156649015329

def null_sharpe_std(n_obs: int) -> float:
    """Cross-trial std of per-period Sharpe when no trial has skill: 1/sqrt(n_obs - 1)."""

def expected_max_sharpe(n_trials: int, sr_std: float) -> float:
    """E[max per-period Sharpe of n_trials unskilled trials] (Bailey & López de Prado 2014).

    0.0 when n_trials == 1, else
    sr_std * ((1 - γ) * Φ⁻¹(1 - 1/N) + γ * Φ⁻¹(1 - 1/(N·e))).
    """

def probabilistic_sharpe_ratio(
    sr: float, sr_benchmark: float, n_obs: int, skew: float = 0.0, kurt: float = 3.0
) -> float:
    """P(true SR > sr_benchmark) (Bailey & López de Prado 2012).

    Φ((sr - sr_benchmark) * sqrt(n_obs - 1) / sqrt(1 - skew*sr + (kurt - 1)/4 * sr²)).
    """

def deflated_sharpe_ratio(
    sr: float, n_trials: int, sr_std: float, n_obs: int, skew: float = 0.0, kurt: float = 3.0
) -> float:
    """PSR against expected_max_sharpe(n_trials, sr_std)."""

def min_track_record_length(
    sr: float, sr_benchmark: float = 0.0, confidence: float = 0.95,
    skew: float = 0.0, kurt: float = 3.0,
) -> float:
    """Observations needed for PSR(sr_benchmark) >= confidence; inf when sr <= sr_benchmark.

    1 + (1 - skew*sr + (kurt - 1)/4 * sr²) * (Φ⁻¹(confidence) / (sr - sr_benchmark))².
    """
```

The kernel raises `ValueError` on any of these:

- `n_obs < 2`;
- `n_trials < 1`;
- `sr_std < 0`;
- `confidence` outside (0, 1);
- a variance term ≤ 0, i.e. an impossible combination of skew and kurtosis.

**Units: `src/light/quant/units.py`.** Provides `per_period_sharpe(annual,
periods_per_year=TRADING_DAYS_PER_YEAR)` and `annualize_sharpe(per_period,
periods_per_year=...)`.

**Adapter: `src/light/backtest/walk_forward.py`.** Keep the name and argument
order so callers barely change:

```python
def deflated_sharpe_ratio(
    observed_sr: float,              # ANNUALIZED (excess) Sharpe
    n_strategies_tested: int,
    n_observations: int,
    skewness: float = 0.0,
    kurtosis: float = 3.0,           # non-excess
    *,
    sr_std: float | None = None,     # PER-PERIOD cross-trial std; None → null_sharpe_std(n_observations)
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> float:
    # Fail closed: return 0.0 when n_strategies_tested < 1, n_observations < 2,
    # or the kernel raises ValueError.
```

**Walk-forward.** The class to change is
`light.backtest.walk_forward.WalkForwardConfig`. Don't confuse it with the older
dataclass of the same name in `light.core.types`.

- `n_strategies_tested: int | None = None` and
  `trial_sharpe_std: float | None = None` (per period).
- In `_evaluate`, when `min_deflated_sharpe > 0` and `n_strategies_tested is
  None`, set `passes = False` and add the reason `"Trial count not supplied;
  deflated Sharpe cannot be trusted"`. In the measured prototype, no existing
  walk-forward test depends on the old default.
- Add `n_oos_observations`, `oos_skewness`, and `oos_kurtosis` to
  `WalkForwardResult`, so that downstream summaries use the same series as the
  Sharpe.

**Trial ledger: `src/light/research/trial_ledger.py`.**

```python
def trial_sharpe_std(self, *, periods_per_year: int = 252, min_trials: int = 10) -> float | None:
    """Sample std (ddof=1) of PER-PERIOD Sharpe across trials whose metrics carry
    `sharpe_after_costs` (annualized). None when fewer than `min_trials` qualify."""
```

Genome-search trials record no Sharpe today (`genome_search.py:871-881`). They
count toward N but not toward the dispersion until they record
`sharpe_after_costs` and `n_observations`.

**Discovery: `src/light/research/discovery.py`.**

- `BacktestMetricsSummary` gets `trial_sharpe_std: float | None = None` (per
  period).
- `_apply_trial_counts` fills `trial_sharpe_std` from the ledger when the caller
  left it unset. Any change resets `deflated_sharpe` to `None`, as N changes do
  today.
- `evaluate_gates` always recomputes DSR. A caller-supplied
  `metrics.deflated_sharpe` is informational only; nothing sets it today. It
  passes `sr_std = max(trial_sharpe_std or 0, null_sharpe_std(n_obs))` (D1).
- Keep the `"Deflated Sharpe"` prefix in failure reasons, because tests match
  on it. Append the inputs, for example `(N=3, T=252, SR0=1.23 annualized)`.
- Persist the DSR inputs in the gate report: `n_trials`, N per source,
  `n_observations`, `sr_std_per_period`, `sr_std_source` (`"ledger"` or
  `"null"`), and `sr0_annualized`.

**Behaviour change to expect.** Hurdles move as shown in the
[KI-001 hurdle table](../known-issues.md#ki-001):

- With one trial and 2 years of data, the bar rises from Sharpe 0.07 to 1.17.
- With 100 trials and 10 years, it falls from 2.60 to 1.32.

Candidates that passed on short samples will now fail. That is the intended
result.

**Later (not tonight):** estimate an effective N by clustering trial return
streams (López de Prado & Lewis 2019). This needs trial return series to be
persisted.

<a id="c2"></a>

### C2 — Replay fills on the next bar ([KI-003](../known-issues.md#ki-003))

**Design: `src/light/simulation/digital_twin.py`.**

- `replay` queues the decision made on bar *i* and tries to fill it against
  bar *i + 1*. The fill happens **before** `strategy_fn` sees bar *i + 1*, so
  the strategy reads the updated position.
- A decision made on the final bar is dropped. Count it in a new
  `ReplayResult.orders_dropped: int = 0`.
- `FillModel.attempt_fill` market orders fill at `bar_open ± half_spread`, with
  the spread computed on the open. Update the class docstring.
- Limit orders: if the bar opens through the limit (open ≤ limit for a buy,
  open ≥ limit for a sell), fill at the open. Otherwise fill at the limit if
  the range touches it.
- Delete the `continue` at `:190`. A zero-share fill must still fall through to
  mark-to-market.
- `FillResult.slippage` keeps its current meaning tonight. C5 makes it signed
  against the decision price.

**Regression test.** It fails on the current engine and passes after the fix:

```python
def test_order_cannot_fill_inside_its_decision_bar() -> None:
    bars = [
        _make_bar(0, o=100.0, h=101.0, l=99.0, c=100.0),
        _make_bar(1, o=100.5, h=101.0, l=100.2, c=100.8),
    ]

    def peek(bar: ReplayBar, pos: float) -> tuple[bool, bool, float | None, int] | None:
        return (True, False, bar.low, 10) if pos == 0 else None  # buy limit at the bar's own low

    result = ReplayEngine(fill_model=FillModel(spread_bps=0), cost_engine=None).replay(bars, peek)
    assert result.fills == []  # bar 1 never trades at 99.0
```

Also add:

- a gap-through test: a buy limit at 100.0 against a next bar that opens at
  99.5 fills at 99.5;
- the seed-11 random-walk check from KI-003 as a `slow` test, asserting that
  the peeking strategy's P&L is ≤ 0.

**Migration (measured):** see [Test migration](#test-migration). The prototype
reproduced the honest result exactly: 881 fills, −₹1,72,893.

<a id="c3"></a>

### C3 — `light.quant` kernel and metric conventions ([KI-004](../known-issues.md#ki-004), [KI-006](../known-issues.md#ki-006), [KI-015](../known-issues.md#ki-015), [KI-017](../known-issues.md#ki-017), [KI-020](../known-issues.md#ki-020))

**Conventions.** These are the contract. Put them in the `light.quant` module
docstring.

| Quantity | Convention |
|---|---|
| Returns | Simple, per period, as a fraction. Log returns only where a function asks for them. |
| Sharpe (reported) | Annualized, ddof = 1, `rf_annual` explicit (default 0), converted by `rf_annual / periods_per_year`. Labelled "Sharpe (rf = 0)" or "Excess Sharpe (rf = x%)". |
| Sharpe (inside significance tests) | Per period. Only `light.quant.significance` uses it. |
| Volatility | Annualized, ddof = 1, from simple returns unless `log=True`. |
| Drawdown | **Positive fraction in [0, 1]** in the kernel and in `BacktestMetricsSummary`. Percent appears only at config and UI edges (circuit breaker). |
| bps | 1e-4 of the reference price, **signed: positive = cost.** |
| Kurtosis | Non-excess (normal = 3). |
| Trading days | `TRADING_DAYS_PER_YEAR = 252`, from `core/constants.py`. |

**Kernel: `src/light/quant/performance.py`.**

```python
def sharpe_ratio(returns: ArrayLike, *, rf_annual: float = 0.0,
                 periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float: ...   # 0.0 when std == 0, as the engine does today
def annualized_volatility(returns: ArrayLike, *, log: bool = False,
                          periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float: ...
def drawdown_series(equity: ArrayLike) -> NDArray[np.float64]: ...  # positive fractions; 0 where peak <= 0
def max_drawdown(equity: ArrayLike) -> float: ...                   # positive fraction
def sample_skewness(returns: ArrayLike) -> float: ...               # moved from walk_forward.py:501
def sample_kurtosis(returns: ArrayLike) -> float: ...               # moved from walk_forward.py:513; non-excess
```

Use `np.divide(..., out=np.zeros_like(...), where=peak > 0)` so that 0/0 is
never evaluated.

**Call-site migration.**

| Call site | Today | Change | Measured fallout |
|---|---|---|---|
| `backtest/engine.py:633-640` Sharpe | rf 0, ddof 1, inline | `sharpe_ratio(rets)`. Values unchanged. | 0 |
| `backtest/engine.py:645-649` drawdown | negative fraction; 0/0 warning | `-max_drawdown(equity)`. Keep the negative sign on `BacktestMetrics` for now (D5). | 0 |
| `backtest/walk_forward.py:401` `_annualized_sharpe` | rf 6%, ddof 1 | `sharpe_ratio(rets, rf_annual=cfg.risk_free_rate)`. Values unchanged. | 0 |
| `dashboard/research.py:82-101` rolling Sharpe | ddof 0 | `sharpe_ratio` per window | 0 |
| `portfolio/health_scoring.py:171-173, 199-200` | ddof 0 | `sharpe_ratio`, `annualized_volatility` | 0 |
| `portfolio/volatility_targeting.py:67-86` | simple returns, ddof 1 | `annualized_volatility`. Values unchanged. | — |
| `research/feature_store.py:251-266` | log returns; "Yang-Zhang" docstring | `annualized_volatility(log=True)`, relabelled close-to-close (KI-015) | — |

**Boundary guard (Batch 2).**

- Add `BacktestMetricsSummary.__post_init__`. It raises `ValueError` unless
  `0 ≤ max_drawdown ≤ 1`, `n_observations ≥ 0`, and `trial_sharpe_std` is
  `None` or ≥ 0.
- Add `BacktestMetricsSummary.from_backtest(result, walk_forward, *,
  worst_regime_sharpe, param_sensitivity_cv, n_strategies_tested)`. It is the
  only sanctioned way to build a summary outside tests. It:
  - converts the drawdown sign with `abs()`;
  - takes `n_observations`, `return_skewness`, and `return_kurtosis` from the
    walk-forward OOS fields added in C1;
  - takes `n_trades` from `result.metrics.total_trades`.

<a id="c4"></a>

### C4 — Option exposure in pre-trade risk ([KI-002](../known-issues.md#ki-002), [KI-011](../known-issues.md#ki-011))

**Types (`core/types.py`) and protocol (`core/protocols.py`).**

```python
@dataclass(frozen=True)
class OptionRiskInputs:
    underlying_spot: float
    implied_vol: float          # annualized fraction
    rate: float                 # annualized, continuous
    dividend_yield: float = 0.0

class OptionMarketDataProtocol(Protocol):
    def option_risk_inputs(self, contract: OptionContract, as_of: date) -> OptionRiskInputs | None: ...
```

**Kernel: `src/light/quant/risk.py`.**

- `stress_grid_pnl(legs, spot_shocks, vol_shocks) -> NDArray` does a full
  revaluation with `light.options.greeks.bs_price`.
- The time to expiry is unchanged, an instantaneous shock. For short options
  this is mildly conservative, because one day of decay is ignored.
- P&L = Σ quantity × (shocked price − current price). The quantity is in units,
  since `Order.quantity` is already a multiple of the lot size.
- The default grid is spot moves of −10, −7, −5, −3, −1, 0, +1, +3, +5, +7 and
  +10% × IV shifts of −5, 0, +5 and +10 vol points (absolute, floored at
  1% vol).
- `parametric_var` and `parametric_es` also live here (C7). Their reference
  values are R17 and R18.

**Gateway: `src/light/execution/risk_gateway.py`.**

- `RiskGateway(limits, option_market_data: OptionMarketDataProtocol | None = None)`.
- New `RiskLimits` fields, with defaults from D6. Each is checked on the
  **post-trade** book per underlying, i.e. existing positions plus the new
  order.
  - `max_stress_loss_pct`: the worst grid loss divided by
    `portfolio.total_equity`.
  - `max_short_option_notional_multiple`: Σ |qty| × spot over short legs,
    divided by equity.
  - `max_net_delta_notional_pct`: |Σ qty × Δ × spot| divided by equity.
- **Fail closed.** An order that opens or increases a short option position is
  rejected when there is no provider or the provider returns `None`. Use the
  reason `"No option risk inputs: short option exposure cannot be
  evaluated"`.
- Long options keep the premium checks. Their maximum loss is the premium.
- Production construction site: `execution/shadow_observe.py:417`. Wire in a
  provider backed by the quote and IV data there, or shadow sessions will
  reject short options.

**Tests.**

- **Strangle regression.** Use the KI-002 inputs and a fake provider. The first
  leg alone must be rejected with a reason containing `"stress loss"`; the +5%
  gap at +5 vol points loses far more than 10% of equity.
- A defined-risk call spread within limits passes with the fake provider.
- A short option with no provider is rejected (fail closed).
- `stress_grid_pnl` matches a hand-computed single-leg case.
- **Migration (measured):** 3 tests open grouped short options and need the
  shared fake. See [Test migration](#test-migration).

**Later:** delta-adjusted gross and net in `exposure_monitor.py`; a SPAN-like
margin estimate (the stress grid is its scan-risk component); feeding
`MultiStrategyPortfolio.get_strategy_option_greeks` from the same provider.

<a id="c5"></a>

### C5 — Execution costs ([KI-005](../known-issues.md#ki-005), [KI-007](../known-issues.md#ki-007), [KI-008](../known-issues.md#ki-008), [KI-016](../known-issues.md#ki-016))

**Part 1: tick rounding for options (Batch 2).**

- `BacktestEngine._apply_slippage(..., tick_size: float | None = None)`. The
  caller passes `0.05` when `order.option_contract is not None`. That value is
  the ₹0.05 tick already assumed in `calibrator.py`.
- When `tick_size` is set and `slippage_bps > 0`, round a buy **up** to the
  tick grid and a sell **down**. Then clamp to the bar, as today.
- `slippage_bps == 0` passes the price through unchanged.
- The equity path is unchanged tonight until per-instrument ticks are
  confirmed.

Measured on the prototype: ₹2.16 now buys at ₹2.20 and sells at ₹2.15, and
₹1.04 at ₹1.05 and ₹1.00. The equity path is unchanged and 0 tests break, so
add tests for these cases. No existing test exercises option slippage on a bar
wide enough to show it.

**Part 2: signed slippage and implementation shortfall (Batch 4).**

- `CostObservation` gets `arrival_price: float`: the mid at decision time. The
  shadow executor takes it from `record.quote` as `(bid + ask) / 2`.
- Slippage in bps is `side_sign × (fill − arrival) / arrival × 10,000`, where
  `side_sign` is +1 for buys and −1 for sells. **Positive means cost.** Use it in
  `OnlineCostCalibrator._compute_slippage_bps` and `FillCalibrator.record`.
- Keep model error as a separate signed field,
  `model_error_bps = side_sign × (fill − expected_price) / expected_price × 10,000`.
  That is actual against paper.
- `FillCalibrator.within_tolerance` checks the mean signed slippage (bias) and
  the mean absolute slippage (dispersion) against two thresholds.
- `light.quant.execution.implementation_shortfall(side, decision_price,
  fill_prices, fill_qtys, target_qty=None, final_price=None)` returns the cost
  in currency. The unfilled quantity is charged at
  `(final − decision) × side_sign`. Reference values: R20–R22.
- Shadow spread: `(ask − bid) / mid`. Skip quotes that are crossed, zero, or
  one-sided.
- New tests:
  - an adverse sell fill gives positive slippage;
  - a buy with price improvement gives negative slippage;
  - the MAD filter keeps the sign;
  - shadow mid normalization works.

**Part 3: impact model and wiring (later).**

- **Square-root impact:** `impact_bps = Y × σ_daily × sqrt(Q / ADV) × 10,000`.
  Fit Y per bucket by least squares on signed slippage minus half the spread.
  Use Y = 1 when there are fewer than 30 observations. Reference value: R19.
- **Wiring:**
  - Move `CostSchedule` into `core/types.py` and re-export it from
    `light.costs.calibrator`.
  - Add `BacktestConfig.cost_schedule: CostSchedule | None = None`.
  - `_apply_slippage` then uses half the bucket spread, plus impact at the
    order's %ADV, times the expiry multiplier.
  - The walk-forward gate report records which cost model was used.

<a id="c6"></a>

### C6 — Causal regime labels ([KI-009](../known-issues.md#ki-009), later)

- `src/light/quant/regimes.py` holds a Gaussian HMM written in numpy, with no
  new dependency:
  - Baum-Welch with scaling, fitted on the **training window only**;
  - the forward filter, `P(state_t | r_1..r_t)`, for OOS labels. **Never use
    smoothed probabilities.**
  - `stationary_distribution` and `expected_durations`, which is 1/(1 − pᵢᵢ).
- **Producers:**
  - walk-forward computes the per-regime OOS Sharpe and fills
    `worst_regime_sharpe`;
  - the feature store exposes the filtered `current_regime` for the cemetery.
- **Gate rule:** a regime with fewer than 60 OOS days is excluded from the
  minimum and reported. If no regime qualifies, the gate fails with
  `"insufficient regime evidence"`.
- **Tests:**
  - R24 and R25;
  - causality: appending future data leaves past labels unchanged;
  - parameter recovery on a simulated 2-state series within tolerance.

<a id="c7"></a>

### C7 — Covariance, correlation, VaR and ES ([KI-010](../known-issues.md#ki-010), [KI-011](../known-issues.md#ki-011), later)

- `light.quant.covariance.ledoit_wolf(returns) -> (cov, shrinkage)`. It
  implements Ledoit-Wolf (2004) shrinkage toward a scaled identity.
  - Tests: the result is positive semidefinite; shrinkage lies in [0, 1]; values
    match a pinned independent computation.
- `multi_strategy.py:208` fills `"correlation"` with the shrunk correlation of
  the strategies' daily returns. With fewer than 60 shared observations it
  reports `None` with a reason.
- `light.quant.risk` gets parametric (normal) and historical VaR and ES at 95%
  and 99% for 1 day. The portfolio report shows them per strategy and in total.
  Reference values: R17 and R18.

<a id="c8"></a>

### C8 — Health scoring with sampling error ([KI-012](../known-issues.md#ki-012), later)

- **Performance score:** `100 × probabilistic_sharpe_ratio(sr_pp, target_pp,
  n_obs, skew, kurt)`. This replaces the steepness-5 sigmoid.
  - It returns a neutral 50 with `"insufficient data"` below 20 observations.
  - Expect score changes in `tests/unit/test_health_scoring.py`; re-pin them
    with the reasons written down.
- **Discovery:** keep the `n_trades` floor, but reword its failure reason to
  "too few trades to estimate costs and turnover". It is not a significance
  test; DSR is. Add MinTRL to the gate report as information only.

<a id="c9"></a>

### C9 — Options numerics ([KI-013](../known-issues.md#ki-013), [KI-014](../known-issues.md#ki-014), [KI-018](../known-issues.md#ki-018), [KI-019](../known-issues.md#ki-019), later)

- **IV identifiability.**
  - After solving, return NaN with a reason when `vega_per_unit_sigma × 0.005
    < tick / 2`. That means a half-vol-point move changes the price by less than
    half a tick.
  - Prices of zero, or below intrinsic value, also return NaN.
  - Build surfaces from OTM quotes only: puts below the forward, calls above.
    Drop NaN IVs.
- **`_norm_cdf`:** switch to `scipy.special.ndtr`, using `log_ndtr` where a log
  is needed.
- **SVI** (`iv_surface.py`):
  - Polish the best grid point with `scipy.optimize.minimize(method="Nelder-Mead")`
    over (ρ, m, σ), keeping the linear solve for (a, b). Otherwise, fix the
    docstring.
  - Widen ρ to [−0.99, 0.99].
  - Reject b(1 + |ρ|) > 2 (Lee).
  - Check butterfly arbitrage, g(k) ≥ 0, on a k-grid (Gatheral-Jacquier 2014).
  - Check calendar arbitrage across expiries: w(k, T₂) ≥ w(k, T₁).
- **GEX:**
  - Make dealer positioning a parameter, `dealer_call_sign=+1,
    dealer_put_sign=-1`, the common convention.
  - Fix the docstring and comment.
  - Add a single-strike sign test.
- **Reference tests:** R26 and R27 pin Black-Scholes prices and Greeks in
  Light's units. They are correct today and should stay that way.

<a id="c10"></a>

### C10 — Docs and process ([KI-021](../known-issues.md#ki-021), [KI-022](../known-issues.md#ki-022), [KI-023](../known-issues.md#ki-023), rolling)

- **`docs/testing.md`, reference-value policy.** Every formula test cites a
  source (a paper's worked example, a textbook constant, or an independent
  implementation) and pins a value computed outside Light. Never assert a value
  printed by the code under test.
- **`.github/copilot-instructions.md`,** add a "Quant math rules" section:
  - use `light.quant`; never write a formula inline or do the arithmetic in
    your head;
  - state units;
  - drawdown is a positive fraction, kurtosis is non-excess, and slippage is
    signed with positive = cost;
  - every new formula comes with a reference test.
- **`docs/math-hardening.md` §B5:** tonight's warning banner is replaced by the
  corrected derivation in Batch 1.
- **Modules with no production caller:** say so in their module docstrings
  until they are wired in (KI-022).
- **Licensing:** if any code is copied from `qtmath` (MIT, © 2026 51bodila),
  add its copyright line and MIT text to `NOTICE` and keep the Apache-2.0
  header on our files. Formulas taken from papers need only citations.
- **Optional:** doctests in CI for `light.quant` examples. Note that `qtmath`'s
  own doctests are not run in its CI, and one fails on float formatting.

---

## Reference values

Pin these. Unless the source column says otherwise, every value was computed
with an independent reference implementation and checked against the cited
source.

### Significance (C1)

Sharpe inputs are **per period** unless marked annual. Kurtosis is non-excess.

| # | Function | Inputs | Expected | Tol | Source |
|---|---|---|---|---|---|
| R1 | `expected_max_sharpe` | N = 1, σ = 0.5 | 0.0 | exact | definition |
| R2 | `expected_max_sharpe` | N = 50, σ = 0.5 | 1.138151547 | 1e-9 | B&LdP (2014) |
| R3 | `expected_max_sharpe` | N = 100, σ = 0.5 | 1.265301447 | 1e-9 | B&LdP (2014) |
| R4 | `probabilistic_sharpe_ratio` | SR 0.1, SR\* 0, T 100 | 0.8395254172 | 1e-9 | B&LdP (2012) |
| R5 | `deflated_sharpe_ratio` | SR 0.3, N 100, σ 0.1, T 250 | 0.7656428785 | 1e-9 | B&LdP (2014) |
| R6 | `expected_max_sharpe` | N 100, σ = √(0.5/250) | 0.1132 | 5e-5 | B&LdP (2014) worked example |
| R7 | `deflated_sharpe_ratio` | SR 2.5/√250, N 100, σ √(0.5/250), T 1250, skew −3, kurt 10 | 0.9004 | 5e-5 | B&LdP (2014) worked example |
| R8 | `min_track_record_length` | SR 1/√252 (annual 1.0), SR\* 0, 95% | 684.1 | 0.1 | B&LdP (2012) |
| R9 | `null_sharpe_std` | T = 252 | 1/√251 = 0.0631194403 | 1e-10 | definition |

### Walk-forward adapter (annualized input, null dispersion)

| # | Inputs (annual SR, N, T) | Expected DSR | Tol |
|---|---|---|---|
| R10 | 2.0, 3, 252 | 0.8726 | 5e-5 |
| R11 | 2.0, 3, 756 | 0.9953 | 5e-5 |
| R12 | 2.0, 50, 252 | 0.3901 | 5e-5 |
| R13 | 0.0, 1, 252 | 0.5 | 1e-12 |
| R14 | 1.0, 10, T = 252 / 504 / 1260 / 2520 / 5040 | 0.2823 / 0.4358 / 0.7453 / 0.9436 / 0.9981 | 5e-5 |
| R15 | `slow`: 4,000 zero-edge two-year series, N = 1 | false-pass rate in [3.5%, 6.5%] (measured 4.8% and 5.1%) | band |

### Performance, risk, and execution (C3, C5, C7)

| # | Function | Inputs | Expected | Tol |
|---|---|---|---|---|
| R16 | `max_drawdown` | equity 100, 120, 90, 110, 80, 130 | 1/3 (0.3333333333) | 1e-12 |
| R17 | `parametric_var` | σ 0.02, ₹10,00,000, 95% | 32,897.0725 | 1e-3 |
| R18 | `parametric_es` | σ 0.02, ₹10,00,000, 95% | 41,254.2562 | 1e-3 |
| R19 | `sqrt_impact` | σ 0.02, Q 1, V 100, Y 1 | 0.002 | 1e-12 |
| R20 | `implementation_shortfall` | buy; decision 100; 50 @ 100.1, 50 @ 100.3 | 20.0 | 1e-9 |
| R21 | `implementation_shortfall` | sell; decision 100; 50 @ 99.9, 50 @ 99.7 | 20.0 | 1e-9 |
| R22 | `implementation_shortfall` | buy 100; 50 @ 100.2; final 101 | 60.0 (10 execution + 50 opportunity) | 1e-9 |
| R23 | `spread_bps` | bid 99.98, ask 100.02 | 4.0 | 1e-9 |

### Regimes and options (C6, C9)

| # | Function | Inputs | Expected | Tol |
|---|---|---|---|---|
| R24 | `stationary_distribution` | P = [[0.9, 0.1], [0.2, 0.8]] | [2/3, 1/3] | 1e-12 |
| R25 | `expected_durations` | same P | [10, 5] | 1e-12 |
| R26 | `bs_price` | S 100, K 100, T 1, r 5%, σ 20% | call 10.4505835722, put 5.5735260223 | 1e-8 |
| R27 | `bs_greeks` (call, Light units) | same | Δ 0.6368306512, Γ 0.0187620173, vega 0.3752403469 per vol point, θ −0.0175726782 per calendar day, ρ 0.5323248155 per 1% | 1e-9 |

---

## Test migration

These are the exact tests each change breaks, from full-suite runs on prototype
patches. Nothing outside this list should move. If something else fails,
investigate before editing the test.

| Change | Fails without migration | Migration |
|---|---|---|
| C1 DSR | `tests/unit/test_math_hardening.py::TestDeflatedSharpe::test_sr2_with_50_trials_not_significant` | Rewrite to R12: 0.3901, still not significant. |
| C1 DSR | `…::TestDeflatedSharpe::test_sr2_with_3_trials_significant` | Rewrite. SR 2.0 with N = 3 over one year is **not** significant (R10: 0.8726). Over three years it is (R11: 0.9953). |
| C1 DSR | `tests/unit/test_discovery.py::TestGates::test_passing_metrics_all_gates_pass`, `::TestGates::test_individual_gate_values`, `::TestRunCycle::test_cycle_keep_on_passing`, `::TestRunCycle::test_create_promotion_evidence_persists_and_transitions`; `tests/acceptance/test_research_promotion_evidence.py::test_discovery_promotion_requires_durable_evidence` | In `_passing_metrics()` (`test_discovery.py:53`, `test_research_promotion_evidence.py:29`), set `n_observations` from 252 to 756. Verified: all 5 pass. |
| C1 walk-forward fail-closed | none | — |
| C2 replay | `tests/unit/test_digital_twin.py::TestFillModel::test_market_buy_fills` | Assert `fill_price == pytest.approx(100.0 * (1 + 10.0 / 20_000))`, the open plus half the spread. |
| C2 replay | `…::TestReplayEngine::test_replay_pnl_includes_transaction_costs` | Add a third flat bar so the exit order can fill. P&L stays −20. |
| C2 replay | `…::test_zero_volume_limit_touch_does_not_create_phantom_fill` still passes, but now for the wrong reason: one bar means no fill attempt | Use two zero-volume bars so the order is actually tried. |
| C3 guard, ddof = 1, `np.divide` | none | Rewrite `TestDrawdownDivByZero` to call the kernel. It is the source of the suite's only warning. |
| C5 tick rounding (options only) | none | Add tests for ₹2.16 → 2.20 / 2.15, the equity path unchanged, and zero-slippage passthrough. |
| C5 signed slippage | none | Add direction tests. Nothing guards this today. |
| C4 fail-closed short options | `tests/unit/test_risk_gateway.py::TestEdgeCases::test_grouped_short_option_is_allowed_before_expiry`; `tests/acceptance/test_paper_trading.py::TestPaperTradingPipeline::test_grouped_option_call_spread_round_trips_in_paper_pipeline`, `::test_grouped_option_call_spread_recovers_cleanly_from_audit` | Inject a fake `OptionMarketDataProtocol` (a shared fixture in `tests/conftest.py`). Keep the spread inside the D6 limits. |

---

## Verification

For each batch:

```bash
uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest -q
```

End of night:

```bash
uv run pytest -q -W error::RuntimeWarning               # 0 warnings after Batch 2
uv run pytest -q -m slow                                # R15 calibration, C2 random-walk check
grep -rn "Harvey-Liu-Zhu" src/                          # empty after Batch 1
grep -rn "sqrt(252)\|√252" src/light | grep -v "light/quant\|core/constants"   # empty after Batch 3
```

Then check that every fix commit carries `Fixes #N` (or `Refs #N` for partial
work) and names its guarding test, tick the finished items in the
[tracking issue](https://github.com/akashstephen/Light/issues/24), and add the
fixes, with their issue numbers, under `### Fixed` in
`docs/project/CHANGELOG.md`. Edit `docs/known-issues.md` only where the evidence
has changed.

---

## Out of scope

- New strategies, or loosening thresholds so that current candidates pass.
- Full SPAN margin replication, GARCH or EWMA volatility forecasting, and
  dashboard redesign.
- Flipping `BacktestMetrics.max_drawdown` to positive across the codebase (D5).
  That is a separate PR.

---

## References

- Bailey, D.H. & López de Prado, M. (2012). The Sharpe Ratio Efficient Frontier.
  *Journal of Risk*, 15(2), 3–44. (PSR, MinTRL)
- Bailey, D.H. & López de Prado, M. (2014). The Deflated Sharpe Ratio:
  Correcting for Selection Bias, Backtest Overfitting and Non-Normality.
  *Journal of Portfolio Management*, 40(5), 94–107.
- Lo, A.W. (2002). The Statistics of Sharpe Ratios. *Financial Analysts
  Journal*, 58(4), 36–52.
- Mertens, E. (2002). Comments on Variance of the IID Estimator in Lo (2002).
  Working paper, University of Basel.
- Harvey, C.R., Liu, Y. & Zhu, H. (2016). …and the Cross-Section of Expected
  Returns. *Review of Financial Studies*, 29(1), 5–68. (A different
  multiple-testing method, not the DSR.)
- López de Prado, M. & Lewis, M.J. (2019). Detection of False Investment
  Strategies Using Unsupervised Learning Methods. *Quantitative Finance*,
  19(9), 1555–1565. (Effective number of trials.)
- Perold, A.F. (1988). The Implementation Shortfall: Paper versus Reality.
  *Journal of Portfolio Management*, 14(3), 4–9.
- Tóth, B. et al. (2011). Anomalous Price Impact and the Critical Nature of
  Liquidity in Financial Markets. *Physical Review X*, 1, 021006.
  (Square-root impact.)
- Ledoit, O. & Wolf, M. (2004). A Well-Conditioned Estimator for
  Large-Dimensional Covariance Matrices. *Journal of Multivariate Analysis*,
  88(2), 365–411.
- Hamilton, J.D. (1989). A New Approach to the Economic Analysis of
  Nonstationary Time Series and the Business Cycle. *Econometrica*, 57(2),
  357–384.
- Gatheral, J. & Jacquier, A. (2014). Arbitrage-Free SVI Volatility Surfaces.
  *Quantitative Finance*, 14(1), 59–71.
- Lee, R.W. (2004). The Moment Formula for Implied Volatility at Extreme
  Strikes. *Mathematical Finance*, 14(3), 469–480.
- Yang, D. & Zhang, Q. (2000). Drift-Independent Volatility Estimation Based on
  High, Low, Open, and Close Prices. *Journal of Business*, 73(3), 477–491.
