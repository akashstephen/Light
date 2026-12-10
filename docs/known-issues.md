<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Known Issues

This is the living register of known defects, gaps, and risks in Light. Each
entry says where the problem is, what is wrong, the evidence, and the planned
fix. Status lives in GitHub: each entry links to its issue, and
[issue #24](https://github.com/akashstephen/Light/issues/24) tracks the fixes in
batch order.

The register was opened on 2026-12-10 after an audit of Light's quantitative
math. Formulas were checked against published papers and against an independent
reference implementation: the `qtmath` library from *quant-trading-math*, MIT
licensed, which passes 205/205 of its own tests. The fixes are scheduled in the
[Quant Math Remediation Plan](planning/quant-math-remediation-plan.md).

---

## How to use this register

- **GitHub holds the status; this file holds the evidence.** Every entry is
  filed as a GitHub issue with the `quant-math` label. Don't record status
  here.
- **Close issues from the fix.** Put `Fixes #N` in the commit or pull request
  and name the test that now guards the issue. GitHub closes the issue when
  the fix reaches `main`. Use `Refs #N` for partial work.
- **Decline in the issue.** If an issue will not be fixed, record the rationale
  and the owner in the issue and close it as not planned.
- **IDs are permanent.** Never renumber or reuse an ID. Entries stay in this
  file after their issue closes. For KI-001 to KI-023 the issue number matches
  the ID; later IDs may not.
- **New issues** get the next free ID, a row in the summary table, and a
  GitHub issue that links back to the entry.
- **Update an entry only when its evidence changes,** for example when a fix
  turns out to be partial. Say so in the issue too.

| Severity | Meaning | GitHub label |
|---|---|---|
| Critical | Can promote, size, or trade a strategy on false evidence, or lose a large share of capital, with no other control catching it | `severity: critical` |
| High | Same class of failure, but latent (no production caller yet) or partly masked by another control | `severity: high` |
| Medium | Wrong or missing math that distorts decisions or reports, with bounded impact | `severity: medium` |
| Low | Documentation, performance, or edge-case numerics | `severity: low` |

Types: **Bug** (implemented and wrong), **Latent bug** (wrong, but nothing in
production calls it yet; it becomes a bug the day it is wired in), **Gap**
(missing capability that decisions assume exists), **Doc** (documentation
contradicts the code or the literature), **Structural** (a root cause that spans
modules). On GitHub, bugs and latent bugs carry the `bug` label, gaps
`enhancement`, docs `documentation`, and structural issues `tech-debt`.

---

## Summary

| ID | Severity | Type | Area | Title | Issue | Plan |
|---|---|---|---|---|---|---|
| [KI-001](#ki-001) | Critical | Bug | research, backtest | Deflated Sharpe gate mixes annualized and per-period units | [#1](https://github.com/akashstephen/Light/issues/1) | [C1](planning/quant-math-remediation-plan.md#c1) |
| [KI-002](#ki-002) | High | Gap | execution, portfolio | Option risk is measured on premium, not exposure | [#2](https://github.com/akashstephen/Light/issues/2) | [C4](planning/quant-math-remediation-plan.md#c4) |
| [KI-003](#ki-003) | High | Latent bug | simulation | `ReplayEngine` fills orders on the bar the strategy is looking at | [#3](https://github.com/akashstephen/Light/issues/3) | [C2](planning/quant-math-remediation-plan.md#c2) |
| [KI-004](#ki-004) | High | Latent bug | research, metrics | Drawdown sign conventions disagree; the discovery gate passes negative drawdowns | [#4](https://github.com/akashstephen/Light/issues/4) | [C3](planning/quant-math-remediation-plan.md#c3) |
| [KI-005](#ki-005) | High | Gap | costs, backtest | Backtests ignore calibrated costs; slippage on cheap options rounds to zero | [#5](https://github.com/akashstephen/Light/issues/5) | [C5](planning/quant-math-remediation-plan.md#c5) |
| [KI-006](#ki-006) | Medium | Bug | metrics | The same metric gives different numbers in different modules | [#6](https://github.com/akashstephen/Light/issues/6) | [C3](planning/quant-math-remediation-plan.md#c3) |
| [KI-007](#ki-007) | Medium | Bug | costs, execution | Slippage is unsigned and measured against the wrong reference | [#7](https://github.com/akashstephen/Light/issues/7) | [C5](planning/quant-math-remediation-plan.md#c5) |
| [KI-008](#ki-008) | Medium | Gap | costs | Impact model is linear in size and ignores volatility | [#8](https://github.com/akashstephen/Light/issues/8) | [C5](planning/quant-math-remediation-plan.md#c5) |
| [KI-009](#ki-009) | Medium | Gap | research | Regime gate and cemetery read regime labels that nothing produces | [#9](https://github.com/akashstephen/Light/issues/9) | [C6](planning/quant-math-remediation-plan.md#c6) |
| [KI-010](#ki-010) | Medium | Gap | portfolio | No cross-strategy correlation or covariance | [#10](https://github.com/akashstephen/Light/issues/10) | [C7](planning/quant-math-remediation-plan.md#c7) |
| [KI-011](#ki-011) | Medium | Gap | portfolio, risk | No VaR or expected shortfall | [#11](https://github.com/akashstephen/Light/issues/11) | [C4](planning/quant-math-remediation-plan.md#c4), [C7](planning/quant-math-remediation-plan.md#c7) |
| [KI-012](#ki-012) | Medium | Bug | portfolio, research | Health score and significance gate ignore sampling error | [#12](https://github.com/akashstephen/Light/issues/12) | [C8](planning/quant-math-remediation-plan.md#c8) |
| [KI-013](#ki-013) | Medium | Bug | options | IV solver returns vols the price cannot identify | [#13](https://github.com/akashstephen/Light/issues/13) | [C9](planning/quant-math-remediation-plan.md#c9) |
| [KI-014](#ki-014) | Low | Doc, Gap | options | SVI fit: docstring overstates the optimizer; arbitrage checks are partial | [#14](https://github.com/akashstephen/Light/issues/14) | [C9](planning/quant-math-remediation-plan.md#c9) |
| [KI-015](#ki-015) | Low | Doc | research | Feature-store volatility labelled Yang-Zhang is close-to-close | [#15](https://github.com/akashstephen/Light/issues/15) | [C3](planning/quant-math-remediation-plan.md#c3) |
| [KI-016](#ki-016) | Low | Bug | execution | Shadow spread is normalized by last price instead of mid | [#16](https://github.com/akashstephen/Light/issues/16) | [C5](planning/quant-math-remediation-plan.md#c5) |
| [KI-017](#ki-017) | Low | Bug | backtest | Drawdown computes 0/0 before masking it | [#17](https://github.com/akashstephen/Light/issues/17) | [C3](planning/quant-math-remediation-plan.md#c3) |
| [KI-018](#ki-018) | Low | Bug | options | Normal CDF via vectorized `math.erf` underflows and is slow | [#18](https://github.com/akashstephen/Light/issues/18) | [C9](planning/quant-math-remediation-plan.md#c9) |
| [KI-019](#ki-019) | Low | Doc | options | Gamma-exposure docstring contradicts its sign convention | [#19](https://github.com/akashstephen/Light/issues/19) | [C9](planning/quant-math-remediation-plan.md#c9) |
| [KI-020](#ki-020) | — | Structural | all | No canonical quant kernel | [#20](https://github.com/akashstephen/Light/issues/20) | [C3](planning/quant-math-remediation-plan.md#c3) |
| [KI-021](#ki-021) | — | Structural | tests | Tests pin implementation output, not independent references | [#21](https://github.com/akashstephen/Light/issues/21) | [C10](planning/quant-math-remediation-plan.md#c10) |
| [KI-022](#ki-022) | — | Structural | options, simulation, costs | Math modules with no production caller | [#22](https://github.com/akashstephen/Light/issues/22) | [C4](planning/quant-math-remediation-plan.md#c4), [C10](planning/quant-math-remediation-plan.md#c10) |
| [KI-023](#ki-023) | — | Structural | process | Contributor and agent instructions carry no math rules | [#23](https://github.com/akashstephen/Light/issues/23) | [C10](planning/quant-math-remediation-plan.md#c10) |

---

## Issues

<a id="ki-001"></a>

### KI-001 — Deflated Sharpe gate mixes annualized and per-period units

**Critical · Bug · research, backtest ·** Issue: [#1](https://github.com/akashstephen/Light/issues/1) · Fix: [C1](planning/quant-math-remediation-plan.md#c1)

**Where**

- `src/light/backtest/walk_forward.py:525-583`: `deflated_sharpe_ratio`.
- `src/light/backtest/walk_forward.py:315-321`: walk-forward passes the
  annualized `aggregate_sharpe` (risk-free 6%).
- `src/light/research/discovery.py:521-535`: the discovery gate passes the
  annualized `sharpe_after_costs`.
- `src/light/backtest/walk_forward.py:95`: `n_strategies_tested: int = 1` by
  default, not connected to the trial ledger.
- `src/light/research/discovery.py:874-885`: `_apply_trial_counts` takes N from
  a raw ledger count. Nothing estimates how widely Sharpe ratios vary across the
  trials.
- `docs/math-hardening.md` §B5 and `tests/unit/test_math_hardening.py:535-590`:
  the documented formula, its worked examples, and the unit tests all encode the
  same error.

**What is wrong**

The deflated Sharpe ratio (Bailey & López de Prado, 2014) is defined on
**per-period** Sharpe ratios. Light feeds it **annualized** Sharpe ratios and
drops the scale factor on the noise benchmark:

1. **The standard error is about 9× too small.**
   `var_sr = (1 + ½SR² − skew·SR + (kurt − 3)/4·SR²) / T` is the variance of a
   per-period Sharpe estimate. With an annualized SR of 2.0 and T = 252 it gives
   σ = 0.109. The standard error of an annualized Sharpe over one year is about
   1.0.
2. **The noise benchmark SR\* is unscaled.** It should be
   σ(SRₙ) × [(1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e))], where σ(SRₙ) is the
   spread of Sharpe ratios across the N trials. Light leaves out σ(SRₙ), so SR\*
   is a fixed number (2.28 for N = 50) that does not shrink as the track record
   grows.
3. **Walk-forward does no deflation by default.** N = 1 unless the caller
   overrides it. With N = 1 and the shrunken standard error, any annualized
   Sharpe above about 0.07 over two years passes.
4. **N is a raw count** of every trial in the ledger, genome-search trials
   included, with no dispersion estimate. The ledger already stores each
   discovery trial's `sharpe_after_costs`, which is what that estimate needs.
5. **Misattribution.** The docstring and §B5 credit Harvey, Liu & Zhu (2016).
   The formula is Bailey & López de Prado (2014). Harvey-Liu-Zhu describes a
   different multiple-testing adjustment based on t-statistic hurdles.

The kurtosis term itself is fine: ½ + (kurt − 3)/4 = (kurt − 1)/4, as in
Mertens (2002). The defect is the units, not that algebra.

**Evidence**

"Corrected" below means the reference implementation, using the null dispersion
σ(SRₙ) = 1/√(T − 1), applied to normally distributed daily returns (T in
trading days).

| Track record | Annual SR | Trials | Light today | Corrected |
|---|---|---|---|---|
| 6 months | 1.5 | 1 | 1.0000 | 0.8541 |
| 2 years | 0.5 | 1 | 1.0000 | 0.7600 |
| 1 year | 2.0 | 3 | 1.0000 | 0.8726 |
| 1 year | 2.0 | 50 | 0.0057 | 0.3901 |
| 10 years | 1.0 | 10 | 0.0000 | 0.9436 |
| 10 years | 1.2 | 100 | 0.0000 | 0.8964 |
| 15 years | 1.5 | 1000 | 0.0000 | 0.9946 |

The annualized Sharpe needed to reach DSR ≥ 0.95 (Light today / corrected):

| Trials | 6 months | 2 years | 10 years |
|---|---|---|---|
| 1 | 0.15 / 2.35 | 0.07 / 1.17 | 0.03 / 0.52 |
| 10 | 1.81 / 4.62 | 1.69 / 2.28 | 1.62 / 1.02 |
| 100 | 2.86 / 6.01 | 2.69 / 2.97 | 2.60 / 1.32 |
| 1000 | 3.66 / 7.07 | 3.45 / 3.48 | 3.34 / 1.55 |

A Monte Carlo test used strategies with no edge at all: pure-noise daily
returns over two years. With N = 1, Light's gate passes 44.5% of them. The
corrected gate passes 5.1% (4.8% with a second seed), close to its 5% design
rate.

A second run took the best of 20 noise strategies and deflated with N = 20.
Light passed 3.5% and the corrected gate 0.4%. The corrected gate is
conservative here by design, because DSR compares against the *expected*
maximum of the N trials.

The corrected implementation reproduces the paper's worked example. With an
annual SR of 2.5, T = 1250, N = 100, annualized V[SRₙ] = 0.5, skew −3 and
kurtosis 10, it gives SR₀ = 0.1132 per period and DSR = 0.9004.

**Impact**

The promotion gate is wrong in both directions:

- It admits noise on short track records with few trials.
- It rejects genuine edges on long track records when many trials were run.

Re-evaluate any promotion evidence that relied on `deflated_sharpe` once C1
lands. The discovery gate also requires `n_trades ≥ 100`, which hides part of
the error there. The walk-forward gate has no such floor.

**Tests affected by the fix**

These were measured by running the full suite on a scratch copy with the
corrected formula and the fail-closed walk-forward trial count. After the
fixture change, 1,154 of 1,156 tests pass.

- `tests/unit/test_math_hardening.py::TestDeflatedSharpe::test_sr2_with_50_trials_not_significant`
  and `::test_sr2_with_3_trials_significant`: rewrite both against reference
  values.
- `_passing_metrics()` in `tests/unit/test_discovery.py:53` and
  `tests/acceptance/test_research_promotion_evidence.py:29`: change
  `n_observations` from 252 to 756. An annual SR of 2.0 with 3 trials is not
  significant on one year of data (DSR 0.8726) but is on three (0.9953).
  Without this change, five more tests fail.

<a id="ki-002"></a>

### KI-002 — Option risk is measured on premium, not exposure

**High · Gap · execution, portfolio ·** Issue: [#2](https://github.com/akashstephen/Light/issues/2) · Fix: [C4](planning/quant-math-remediation-plan.md#c4)

**Where**

- `src/light/execution/risk_gateway.py:290`: `_estimate_order_value` is
  quantity × limit (or marked) price, which for options is premium.
- `src/light/execution/risk_gateway.py:166-185`: concentration is
  |qty| × premium / equity.
- `src/light/execution/risk_gateway.py:240-272`: opening short options is allowed
  whenever the order carries a `position_group_id`.
- `src/light/portfolio/exposure_monitor.py:88`: gross exposure is
  Σ|quantity × price|, built on `Position.market_value`
  (`src/light/core/types.py:472`).
- `src/light/options/greeks.py`: the Greeks engine has no production caller.
  `MultiStrategyPortfolio.get_strategy_option_greeks`
  (`src/light/portfolio/multi_strategy.py:136`) needs `OptionGreeksSnapshot`
  objects that only tests create.
- Nothing in `src/` estimates margin (SPAN-like) or stress loss.

**What is wrong**

Every value-based limit is computed from premium. Premium says little about an
option's risk: a short out-of-the-money option has a tiny premium but large,
nonlinear exposure to the underlying and to volatility. Nothing computes
delta-adjusted notional, Greek exposures, or stress loss before an order is
accepted.

**Evidence**

The test used the real `RiskGateway` with default `RiskLimits` and equity of
₹5,00,000. The orders sold a grouped 20-lot NIFTY strangle (lot 75): the
25,000 CE at ₹2.16 and the 23,000 PE at ₹1.04, with 7 days to expiry, spot
24,000 and IV 13%. **Both legs pass with no reasons.**

- **What the controls see:** worst-leg concentration of 0.65% of equity (limit
  10%), and gross exposure of 1.0% of equity (limit 150%).
- **What the position is:** ₹7.2 crore of underlying notional, which is 144×
  equity. Net delta is −10 units and gamma is −0.2 units per point.
- **What it can lose:** full revaluation with Light's own `bs_price` after an
  overnight gap plus 5 vol points:

  | Gap | P&L | Share of equity |
  |---|---|---|
  | −5% | −₹4,60,134 | −92% |
  | −3% | −₹1,37,069 | −27% |
  | +3% | −₹1,81,463 | −36% |
  | +5% | −₹5,37,893 | −108% |

**Impact**

Any options order routed through the gateway, paper or live, is sized and
checked on premium. A book that a 5% gap would wipe out passes every limit. The
drawdown circuit breaker only acts after the loss, and it cannot act during an
overnight gap. This becomes **Critical** before any short-option order is
routed live.

<a id="ki-003"></a>

### KI-003 — `ReplayEngine` fills orders on the bar the strategy is looking at

**High · Latent bug · simulation ·** Issue: [#3](https://github.com/akashstephen/Light/issues/3) · Fix: [C2](planning/quant-math-remediation-plan.md#c2)

**Where**

- `src/light/simulation/digital_twin.py:170-171`: the decision
  (`strategy_fn(bar, position)`) and the fill are both evaluated against the
  same `bar`.
- `src/light/simulation/digital_twin.py:82`: market orders fill at that bar's
  close ± half the spread.
- `src/light/simulation/digital_twin.py:93-99`: limit orders fill if that bar's
  range touched the limit.
- `src/light/simulation/digital_twin.py:190`: when a fill rounds down to zero
  shares, `continue` skips that bar's mark-to-market and drawdown update.

**What is wrong**

The strategy sees the whole bar (open, high, low, close) and then trades at a
price from inside that same bar. It can place a buy limit at the bar's low and a
sell limit at its high, and both fill. This breaks ADR-0004 (no look-ahead by
construction).

**Evidence**

The test ran 2,000 random-walk bars (seed 11) where no edge exists:

| Engine | Strategy | Fills | P&L |
|---|---|---|---|
| Current | Limits at the current bar's low and high | 2,000 | +₹21,07,560 |
| Current | Limits from the previous bar only | 881 | −₹1,72,893 |
| Next-bar prototype | Limits at the current bar's low and high | 881 | −₹1,72,893 |

On the next-bar prototype, the peeking strategy produces exactly the honest
strategy's result, so the profit came entirely from look-ahead.

**Impact**

There is no production caller today. Any research or stress test that uses
the digital twin sees phantom alpha, and the first strategy wired into it would
inherit the bias.

**Tests affected by the fix**

Measured on the prototype:

- `tests/unit/test_digital_twin.py::TestFillModel::test_market_buy_fills`: the
  reference price becomes the open.
- `::TestReplayEngine::test_replay_pnl_includes_transaction_costs`: needs a
  third bar so the exit order can fill.

<a id="ki-004"></a>

### KI-004 — Drawdown sign conventions disagree; the discovery gate passes negative drawdowns

**High · Latent bug · research, metrics ·** Issue: [#4](https://github.com/akashstephen/Light/issues/4) · Fix: [C3](planning/quant-math-remediation-plan.md#c3)

**Where** (convention in brackets)

- `src/light/backtest/engine.py:645-649`: `BacktestMetrics.max_drawdown`
  [negative fraction].
- `src/light/backtest/walk_forward.py:89,341`: `max_oos_drawdown = -0.25`, and
  the gate fails when `worst_dd < max_oos_drawdown` [negative fraction].
- `src/light/research/discovery.py:511`:
  `drawdown_gate = metrics.max_drawdown <= 0.20` [positive fraction].
- `ReplayResult.max_drawdown` in `src/light/simulation/digital_twin.py`, and
  `src/light/portfolio/multi_strategy.py:251-259` [positive fraction].
- `src/light/safety/circuit_breaker.py:64-70` [percent, ×100]. This matches the
  percent thresholds in `config/default.toml` and is correct as it stands.

**What is wrong**

`BacktestMetricsSummary.max_drawdown` expects a positive fraction, but the
engine and walk-forward report negative ones. Nothing converts between them and
nothing rejects a negative value. If you copy `BacktestMetrics.max_drawdown`
into the summary, every drawdown passes: `-0.35 <= 0.20` is `True`.

**Evidence**

For one 63-day path, the engine's formula gives −0.0417. Reading the code, the
replay and multi-strategy modules express the same drawdown as 0.0417 and the
circuit breaker as 4.17 (percent). Passed to the discovery gate unchanged, the
engine's value gives `drawdown_gate = True`. A prototype `__post_init__` guard
that rejects values outside [0, 1] breaks none of the 1,156 existing tests, so
nothing tests this boundary today.

**Impact**

`BacktestMetricsSummary` is currently built only by hand, in tests. The first
production adapter that copies the engine's metric across will silently disable
the drawdown gate.

<a id="ki-005"></a>

### KI-005 — Backtests ignore calibrated costs; slippage on cheap options rounds to zero

**High · Gap · costs, backtest ·** Issue: [#5](https://github.com/akashstephen/Light/issues/5) · Fix: [C5](planning/quant-math-remediation-plan.md#c5)

**Where**

- `src/light/backtest/engine.py:379-392`: `_apply_slippage` applies a fixed
  `BacktestConfig.slippage_bps` (default 5.0, `src/light/core/types.py:529`),
  rounds the result to ₹0.01, and clamps it to the bar.
- `src/light/backtest/nifty_options_validation.py:207,239`: the NIFTY options
  validation backtest uses the same fixed 5 bps of premium.
- `src/light/costs/calibrator.py:404`: `export_for_backtest` has no callers, so
  `CostSchedule` (`:90-97`) is never used.
- `src/light/costs/calibrator.py:112-147`: the calibrator's own conservative
  defaults are never used in backtests either. For OTM NIFTY options they are
  8 bps spread plus 12 bps slippage.

**What is wrong**

Backtests and walk-forward evidence use one constant slippage for every
instrument, order size, time of day, and expiry. For cheap options the rounding
removes it entirely: 5 bps of a ₹2.16 premium is ₹0.001, and `round(…, 2)`
returns ₹2.16. Fills are also rounded to ₹0.01, but the NSE options tick is
₹0.05.

**Evidence**

| Premium | Buy fill with 5 bps | One ₹0.05 tick, in bps |
|---|---|---|
| ₹1.04 | ₹1.04 (+0.000) | 481 |
| ₹2.16 | ₹2.16 (+0.000) | 231 |
| ₹9.95 | ₹9.95 (+0.000) | 50 |
| ₹50.00 | ₹50.02 (+0.020) | 10 |

**Impact**

- Strategies trading cheap options, such as the strangle wings in KI-002, pay
  no slippage in backtests, which inflates the Sharpe the promotion gate sees.
- The cost-calibration loop from Roadmap Rank 4 is open: shadow and live fills
  cannot change backtest assumptions.

<a id="ki-006"></a>

### KI-006 — The same metric gives different numbers in different modules

**Medium · Bug · metrics ·** Issue: [#6](https://github.com/akashstephen/Light/issues/6) · Fix: [C3](planning/quant-math-remediation-plan.md#c3)

**Where**

- **Sharpe:**
  - `src/light/backtest/engine.py:633-640`: rf 0, ddof 1.
  - `src/light/backtest/walk_forward.py:401`: rf 6% p.a., ddof 1.
  - `src/light/dashboard/research.py:82-101`: rf 0, ddof 0.
  - `src/light/portfolio/health_scoring.py:171-173`: rf 0, ddof 0.
- **Volatility:**
  - `src/light/portfolio/volatility_targeting.py:67-86`: simple returns, ddof 1.
  - `src/light/research/feature_store.py:251-266`: log returns, ddof 1.
  - `src/light/portfolio/health_scoring.py:199-200`: ddof 0.
- **Drawdown:** see [KI-004](#ki-004).
- There is no shared trading-days constant in `src/light/core/constants.py`;
  each module hard-codes √252.

**Evidence**

All values below come from one 63-day return series (seed 3, daily returns
drawn from N(0.08%, 0.75%)):

| Metric | Module | Value |
|---|---|---|
| Sharpe | engine; walk-forward with rf 0 | 0.788 |
| Sharpe | walk-forward with rf 6% (what the gate uses) | 0.321 |
| Sharpe | dashboard rolling Sharpe | 0.794 |
| Sharpe | health scoring | 0.79 |
| Volatility | volatility targeting | 12.86% |
| Volatility | feature store | 12.56% |
| Volatility | health scoring | 12.76% |

**Impact**

The dashboard can show a Sharpe of 0.79 while the walk-forward gate evaluates
0.32 on the same returns, and neither number is labelled. Volatility targeting
sizes on one volatility while the feature store reports another. Each
difference is small, but together they make results hard to audit or
reproduce.

<a id="ki-007"></a>

### KI-007 — Slippage is unsigned and measured against the wrong reference

**Medium · Bug · costs, execution ·** Issue: [#7](https://github.com/akashstephen/Light/issues/7) · Fix: [C5](planning/quant-math-remediation-plan.md#c5)

**Where**

- `src/light/costs/calibrator.py:481-486`: `_compute_slippage_bps` is
  |fill − order_price| / order_price.
- `src/light/execution/live_ops.py:530-535`: `FillCalibrator.record` computes
  slippage as |actual − expected| / expected. The cost deviation is also an
  absolute value (`:537-542`).
- `src/light/execution/shadow_executor.py:345-346`: `expected_price` is the paper
  fill. `order_price` is the limit price, or the paper fill when there is no
  limit. No decision-time (arrival) mid price is recorded.
- There is no implementation-shortfall measure. Partial fills are flagged
  (`was_partial`), but the opportunity cost of the unfilled quantity is never
  charged.

**What is wrong**

Price improvement is counted as cost. A buy limit filled below its limit, or a
sell filled above the reference, adds *positive* slippage. Because E|x| ≥ E[x],
the calibrated mean cost is biased upward, and the sign that would expose
adverse selection is lost. The MAD outlier filter in
`OnlineCostCalibrator.observe` (`calibrator.py:262-330`) runs on these unsigned
values. The reference itself is a limit price or another model's output, not
the market at decision time.

**Evidence**

A prototype made both calculations signed. All 1,156 tests still passed, so no
test covers direction, sell orders, or price improvement.

**Impact**

- Calibrated costs are biased upward.
- Systematic adverse fills look the same as favourable ones.
- Paper-versus-live tolerance checks (`within_tolerance`) cannot see the
  direction of the error.

<a id="ki-008"></a>

### KI-008 — Impact model is linear in size and ignores volatility

**Medium · Gap · costs ·** Issue: [#8](https://github.com/akashstephen/Light/issues/8) · Fix: [C5](planning/quant-math-remediation-plan.md#c5)

**Where**

- `src/light/costs/calibrator.py:112-147`: the `impact_per_pct_adv` defaults.
- `src/light/costs/calibrator.py:154-190`: `_BucketModel` fits
  slippage = intercept + coefficient × %ADV.
- `src/light/costs/calibrator.py:355,494`: the estimates apply the same linear
  form.

**What is wrong**

Measured market impact is concave in order size (the square-root law,
I ≈ Y·σ·√(Q/V)) and scales with volatility. A linear model fitted on small
orders underestimates the impact of large ones, and a model fitted on large
orders overestimates small ones. The only regime adjustment is the expiry-day
multiplier, so a quiet day and a volatile day get the same impact estimate.

**Reference value:** `sqrt_impact(σ = 2%, Q = 1, V = 100) = 0.002` (20 bps)
with Y = 1.

**Impact**

Capacity and cost estimates go wrong for order sizes outside the calibration
sample. This matters once position sizes grow, and it shapes the size-dependent
part of the cost schedule that C5 wires into backtests.

<a id="ki-009"></a>

### KI-009 — Regime gate and cemetery read regime labels that nothing produces

**Medium · Gap · research ·** Issue: [#9](https://github.com/akashstephen/Light/issues/9) · Fix: [C6](planning/quant-math-remediation-plan.md#c6)

**Where**

- `src/light/research/discovery.py:113,515-517`: the regime gate requires
  `worst_regime_sharpe ≥ 0.3`.
- `src/light/research/cemetery.py:253,415,474`: resurrection checks read
  `current_regime`.
- Nothing in `src/` assigns regime labels or computes a per-regime Sharpe.

**What is wrong**

Every caller has to make up `worst_regime_sharpe`, and a cemetery regime
condition fires only if someone supplies `current_regime` by hand. Any regime
model added later must be causal. A label at time t may use only data up to t,
which means filtered probabilities, never smoothed ones.

**Impact**

The regime gate is not enforced in practice, and regime-conditional
resurrection cannot work.

<a id="ki-010"></a>

### KI-010 — No cross-strategy correlation or covariance

**Medium · Gap · portfolio ·** Issue: [#10](https://github.com/akashstephen/Light/issues/10) · Fix: [C7](planning/quant-math-remediation-plan.md#c7)

**Where**

- `src/light/portfolio/multi_strategy.py:208`:
  `"correlation": None,  # placeholder for future cross-strategy correlation`.
- Allocations are fixed fractions, and there is no covariance estimator
  anywhere in `src/`.

**What is wrong and its impact**

Two sleeves that make the same bet, such as two short-volatility strategies,
are treated as diversifying. Their combined risk can be far larger than the
per-strategy limits suggest, and nothing reports it. With few strategies and
short histories, the sample covariance is too noisy to use as is. It needs
shrinkage, for example Ledoit-Wolf.

<a id="ki-011"></a>

### KI-011 — No VaR or expected shortfall

**Medium · Gap · portfolio, risk ·** Issue: [#11](https://github.com/akashstephen/Light/issues/11) · Fix: [C4](planning/quant-math-remediation-plan.md#c4) (stress loss), [C7](planning/quant-math-remediation-plan.md#c7) (VaR/ES)

**Where**

Nothing in `src/` estimates loss ahead of time. The existing risk controls are:

- per-order value caps and concentration limits;
- daily order and turnover counts, and open-position counts;
- drawdown circuit breakers, which act only after the loss.

**Impact**

The platform cannot answer "what does this book lose on a bad day?" Combined
with [KI-002](#ki-002), the tail risk of an options book goes unmeasured.

**Reference values:** at σ = 2% on ₹10,00,000, the parametric 1-day 95% VaR is
₹32,897.07 and the expected shortfall is ₹41,254.26.

<a id="ki-012"></a>

### KI-012 — Health score and significance gate ignore sampling error

**Medium · Bug · portfolio, research ·** Issue: [#12](https://github.com/akashstephen/Light/issues/12) · Fix: [C8](planning/quant-math-remediation-plan.md#c8)

**Where**

- `src/light/portfolio/health_scoring.py:163-176`: Sharpe is computed from as
  few as 5 daily returns (ddof 0). A sigmoid centred on the target Sharpe of
  1.0, with steepness 5, turns it into a score.
- `src/light/research/discovery.py:532-535`: `significance_gate` uses
  `n_trades ≥ 100` as its sample-size test.

**What is wrong**

- An annualized Sharpe from 5 daily returns has a standard error of about
  √252/√5 ≈ 7.1.
- The sigmoid maps a Sharpe of 0.5 to a score of 7.6 and a Sharpe of 1.5 to
  92.4, so noise alone moves the performance score across its whole range.
- The number of trades does not measure statistical significance.

The minimum track record length (MinTRL; Bailey & López de Prado 2012) shows
how much data a given Sharpe needs. This assumes daily data, normal returns,
and 95% confidence:

| Annual SR | MinTRL |
|---|---|
| 0.5 | 2,730 days (10.8 years) |
| 1.0 | 684 days (2.7 years) |
| 1.5 | 305 days (1.2 years) |
| 2.0 | 173 days (0.7 years) |

**Impact**

Health alerts and strategy scores react to noise. The gate's "significance"
label claims more than 100 trades can show.

<a id="ki-013"></a>

### KI-013 — IV solver returns vols the price cannot identify

**Medium · Bug · options ·** Issue: [#13](https://github.com/akashstephen/Light/issues/13) · Fix: [C9](planning/quant-math-remediation-plan.md#c9)

**Where**

- `src/light/options/greeks.py:267-349`: `implied_volatility` uses Newton's
  method with a bisection fallback. It treats |model − market| ≤ 1e-6
  (absolute) as converged (`:349`).

**What is wrong**

When vega is tiny, as for a deep in-the-money option days from expiry, many
volatilities reproduce the market price within the tolerance or within one
₹0.05 tick. The solver returns whichever one it lands on. It should report that
the quote carries no volatility information. A zero-price quote returns
σ = 0.010 instead of NaN.

**Evidence**

A grid of 5,000 contracts was priced with known vols and then inverted:

- 99.9% solved.
- 15 of the 4,994 solved IVs are off by more than 1 bp of vol, and 13 of those
  are quotes priced at one tick or more.
- The largest error is 0.246 in σ (24.6 vol points). For example, a deep
  in-the-money call priced at ₹2,102.54 (K/S 0.874, 2.1 days to expiry) with true
  σ 0.093 solves to σ 0.281.

**Impact**

Surface fits and skew metrics would take in spurious vols from deep
in-the-money, short-dated quotes. Nothing in production calls the solver today
([KI-022](#ki-022)).

<a id="ki-014"></a>

### KI-014 — SVI fit: docstring overstates the optimizer; arbitrage checks are partial

**Low · Doc, Gap · options ·** Issue: [#14](https://github.com/akashstephen/Light/issues/14) · Fix: [C9](planning/quant-math-remediation-plan.md#c9)

**Where:** `src/light/options/iv_surface.py:88-150`

**What is wrong**

- The docstring says "grid search + Nelder-Mead". The code is an 11 × 7 × 5
  grid with a linear solve for (a, b) and no refinement step.
- ρ is searched only over [−0.8, 0.2], so a steep index put skew (ρ close to
  −1) cannot be fitted.
- The only arbitrage check is minimum total variance ≥ 0. These are missing:
  - Lee's wing bound on total variance, b(1 + |ρ|) ≤ 2;
  - the Gatheral-Jacquier butterfly condition, g(k) ≥ 0;
  - the calendar condition across expiries, w(k, T₂) ≥ w(k, T₁).

**Impact**

Fitted smiles can admit static arbitrage, and fit quality is limited by the
grid.

<a id="ki-015"></a>

### KI-015 — Feature-store volatility labelled Yang-Zhang is close-to-close

**Low · Doc · research ·** Issue: [#15](https://github.com/akashstephen/Light/issues/15) · Fix: [C3](planning/quant-math-remediation-plan.md#c3)

**Where:** `src/light/research/feature_store.py:256` (docstring) and `:265-266`
(log close-to-close returns, rolling std × √252).

The Yang-Zhang estimator combines overnight, open-to-close, and
Rogers-Satchell terms, so it needs open, high, low, and close prices. This code
uses closes only. Either relabel the feature or implement the real estimator in
the kernel.

<a id="ki-016"></a>

### KI-016 — Shadow spread is normalized by last price instead of mid

**Low · Bug · execution ·** Issue: [#16](https://github.com/akashstephen/Light/issues/16) · Fix: [C5](planning/quant-math-remediation-plan.md#c5)

**Where:** `src/light/execution/shadow_executor.py:344`:
`(ask − bid) / max(|last|, 0.05) × 10,000`.

In an illiquid option, `last` can be stale and far from the current market, so
the spread in bps is most wrong exactly where spreads matter most. Normalize by
mid = (bid + ask)/2, and skip quotes that are crossed or one-sided.

<a id="ki-017"></a>

### KI-017 — Drawdown computes 0/0 before masking it

**Low · Bug · backtest ·** Issue: [#17](https://github.com/akashstephen/Light/issues/17) · Fix: [C3](planning/quant-math-remediation-plan.md#c3)

**Where:** `src/light/backtest/engine.py:648`:
`np.where(peak > 0, (equities - peak) / peak, 0.0)`.

`np.where` evaluates both branches, so the division still runs where
`peak == 0`. That raises `RuntimeWarning: invalid value encountered in divide`,
the only warning in the test suite (`tests/unit/test_math_hardening.py:55`).
That test copies the expression instead of calling the engine (see
[KI-021](#ki-021)). Fix it with
`np.divide(..., out=np.zeros_like(...), where=peak > 0)`, using the kernel's
drawdown function.

<a id="ki-018"></a>

### KI-018 — Normal CDF via vectorized `math.erf` underflows and is slow

**Low · Bug · options ·** Issue: [#18](https://github.com/akashstephen/Light/issues/18) · Fix: [C9](planning/quant-math-remediation-plan.md#c9)

**Where:** `src/light/options/greeks.py:120-122`:
`0.5 * (1 + np.vectorize(math.erf)(x / √2))`.

**Evidence**

- N(−10) returns 0; the true value is 7.62e−24.
- N(−8) returns 6.106e−16; the true value is 6.221e−16, so it is off by 1.8%.
- It is about 6× slower than `scipy.special.ndtr`: 0.69 ms versus 0.125 ms per
  10,000 values.

Outside the far tails, prices and Greeks are fine: they match the reference to
within 7e−12 on a 5,000-contract grid.

<a id="ki-019"></a>

### KI-019 — Gamma-exposure docstring contradicts its sign convention

**Low · Doc · options ·** Issue: [#19](https://github.com/akashstephen/Light/issues/19) · Fix: [C9](planning/quant-math-remediation-plan.md#c9)

**Where:** `src/light/options/greeks.py:443-449` (docstring) and `:459`
(comment).

The docstring says dealers are "assumed net short calls and net long puts".
The code adds call gamma and subtracts put gamma. That is the dealer gamma of
the opposite book, long calls and short puts, which is the common GEX
convention. The inline comment "short calls → +gamma" is wrong: short options
are short gamma. Which positioning fits NSE order flow is an empirical
question, so make it an explicit parameter and document the choice.

<a id="ki-020"></a>

### KI-020 — No canonical quant kernel

**Structural · all ·** Issue: [#20](https://github.com/akashstephen/Light/issues/20) · Fix: [C3](planning/quant-math-remediation-plan.md#c3)

Sharpe, volatility, drawdown, and DSR are each implemented several times, with
different units and conventions ([KI-001](#ki-001), [KI-004](#ki-004),
[KI-006](#ki-006), [KI-017](#ki-017)). There is no single place where a formula,
its units, and its reference test live together. Most of the issues above are
symptoms of this.

<a id="ki-021"></a>

### KI-021 — Tests pin implementation output, not independent references

**Structural · tests ·** Issue: [#21](https://github.com/akashstephen/Light/issues/21) · Fix: [C10](planning/quant-math-remediation-plan.md#c10)

- `TestDeflatedSharpe` asserts values produced by the wrong formula. §B5's
  worked examples were computed with that same formula. Both confirm
  [KI-001](#ki-001) rather than catch it.
- `TestDrawdownDivByZero` (`tests/unit/test_math_hardening.py:49-65`) copies the
  engine's expression into the test, so it would still pass if the engine
  changed.
- No test compares a formula with a published value, such as a paper's worked
  example, a textbook constant, or an independent library.

<a id="ki-022"></a>

### KI-022 — Math modules with no production caller

**Structural · options, simulation, costs ·** Issue: [#22](https://github.com/akashstephen/Light/issues/22) · Fix: [C4](planning/quant-math-remediation-plan.md#c4), [C10](planning/quant-math-remediation-plan.md#c10)

Only tests call these:

- the Greeks engine and the IV surface;
- `ReplayEngine`, `MonteCarloEngine`, and `FillModel`;
- `OnlineCostCalibrator.export_for_backtest` and `CostSchedule`;
- `MultiStrategyPortfolio.get_strategy_option_greeks`.

Fixing them does not change live behaviour until they are wired in. Meanwhile,
risk decisions are made without them ([KI-002](#ki-002), [KI-005](#ki-005)).
Until a module is wired, its docstring should say "no production caller".

<a id="ki-023"></a>

### KI-023 — Contributor and agent instructions carry no math rules

**Structural · process ·** Issue: [#23](https://github.com/akashstephen/Light/issues/23) · Fix: [C10](planning/quant-math-remediation-plan.md#c10)

`.github/copilot-instructions.md` covers setup and architecture, but says
nothing about units, conventions, or using shared formula implementations. The
only quant-specific agent guidance is a third-party skill pinned in
`skills-lock.json`, and it knows nothing about Light's conventions. As a
result, new code re-derives formulas locally, which is the pattern behind
[KI-001](#ki-001) and [KI-006](#ki-006).

---

## Checked and found correct

- **Circuit-breaker drawdown units.** Drawdown is converted to percent
  (`circuit_breaker.py:64-70`) and compared with the percent thresholds in
  `config/default.toml`. This is correct; only the cross-module convention
  drift in [KI-004](#ki-004) remains.
- **Black-Scholes prices and Greeks** (`greeks.py`). They match the reference to
  within 7.3e−12 on a 5,000-contract grid, and put-call parity holds to within
  5.5e−12. Theta is per calendar day; vega and rho are per percentage point.
- **Monte Carlo jump-diffusion paths** (`digital_twin.py`). The Merton drift
  compensation is applied correctly.
- **DSR variance algebra.** ½SR² + (kurt − 3)/4·SR² equals (kurt − 1)/4·SR²,
  as in Mertens (2002). [KI-001](#ki-001) is a units error, not an algebra
  error.
- **Walk-forward Sharpe confidence interval.** It uses a percentile
  moving-block bootstrap (block size 5, fixed seed), which suits
  autocorrelated returns.

## How the evidence was produced

All numbers in this register were reproduced on 2026-12-10 in three ways:

- by comparing each formula with an independent reference implementation
  (`qtmath`) and with published worked examples;
- by running Light's own code on synthetic inputs with fixed seeds: the real
  `RiskGateway`, `ReplayEngine`, `bs_price`, `implied_volatility`, and metric
  functions;
- by applying each proposed fix to a scratch copy of the repository and running
  the full suite (baseline: 1,156 passed) to list exactly which tests change.

Those scripts were throwaway. The remediation plan turns each finding into a
permanent test with pinned reference values, so the evidence will live in the
test suite rather than in this file.
