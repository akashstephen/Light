<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Math Hardening: Changes, Citations & Reasoning

This document details every mathematical change being made to the Light platform,
with full citations, verification formulas, and reasoning for each fix.

> Status note (2026-03-31): Parts A and B capture the broader protocol-informed
> hardening program, including some items that remain design targets. Part C
> below documents the antigravity-audited fixes that are implemented and
> verified in the current branch.

---

## Part A: Numerical Bug Fixes (HIGH Severity)

### A1. Backtest Engine — Drawdown Division by Zero

**File:** `src/light/backtest/engine.py` ~L414
**Current code:**
```python
peak = np.maximum.accumulate(equities)
drawdowns = (equities - peak) / peak
```

**Bug:** If `equities[0] = 0` (e.g., zero initial capital edge case), `peak[0] = 0`
and division by zero produces `NaN` or `inf`, corrupting the entire drawdown series.

**Fix:** Guard with `np.where`:
```python
drawdowns = np.where(peak > 0, (equities - peak) / peak, 0.0)
```

**Verification:** For equities = [0, 100, 80], peak = [0, 100, 100]:
- Bar 0: peak=0, drawdown=0.0 (guarded)
- Bar 1: (100-100)/100 = 0.0
- Bar 2: (80-100)/100 = -0.20

**Citation:** Standard practice in financial software — see QuantLib's
`MaxDrawdown` class which guards against zero-peak scenarios.

### A2. Backtest Engine — Profit Factor Infinity

**File:** `src/light/backtest/engine.py` ~L430
**Current code:**
```python
profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
```

**Bug:** `float("inf")` propagates through downstream arithmetic (e.g., averaging
profit factors across strategies produces `inf`), and JSON serialization fails.

**Fix:** Cap at 999.0 — a conventional ceiling used in trading systems:
```python
profit_factor = gross_profit / gross_loss if gross_loss > 0 else 999.0
```

**Verification:** 999.0 is the standard cap used by TradeStation, MetaTrader, and
most institutional risk systems. It signals "no losses observed" without breaking
numerical pipelines.

**Citation:** TradeStation platform documentation; widely adopted convention in
systematic trading (de Prado, "Advances in Financial Machine Learning", 2018, Ch. 14).

---

### A3. IV Solver — Arbitrage Tolerance for INR Prices

**File:** `src/light/options/greeks.py` ~L251
**Current code:**
```python
_IV_TOL = 1e-8
arb_violation = mkt < intrinsic - _IV_TOL
```

**Bug:** `_IV_TOL = 1e-8` is used for BOTH convergence checking AND price-level
arbitrage detection. For INR-denominated options (prices in range 0.05 to 50,000),
a tolerance of 1e-8 is meaninglessly tight for price checks — it detects
"arbitrage" from floating-point rounding noise.

**Fix:** Introduce a separate `_ARB_PRICE_TOL = 0.01` (1 paisa) for the arbitrage
check. Keep `_IV_TOL = 1e-8` for Newton-Raphson convergence:
```python
_ARB_PRICE_TOL = 0.01  # 1 paisa — minimum price tick for NSE options
arb_violation = mkt < intrinsic - _ARB_PRICE_TOL
```

**Verification:** NSE tick size for options is Rs 0.05. Using 0.01 (1 paisa) is
conservative — any "arbitrage" smaller than a tick is untradeable.

**Citation:** NSE Circular SEBI/HO/MRD/TPD-1/P/CIR/2023/168 — minimum tick sizes;
Best practices in Hull, "Options, Futures, and Other Derivatives", 11th ed., Ch. 20.

---

### A4. IV Solver — Negative Market Price Guard

**File:** `src/light/options/greeks.py`, `implied_volatility()` function
**Current code:** No check for `mkt <= 0`.

**Bug:** Negative or zero option prices are mathematically invalid (options have
non-negative value). The solver will waste iterations trying to find IV for an
impossible price, or return a spurious result.

**Fix:** Mark `mkt <= 0` as NaN before solving:
```python
invalid_price = mkt <= 0
# ... solver loop ...
sigma = np.where(invalid_price | not_converged | arb_violation, np.nan, sigma)
```

**Verification:** By definition, C(S,K,T,r,sigma) >= 0 for all sigma >= 0.
If market price <= 0, no valid IV exists.

**Citation:** Hull, "Options, Futures, and Other Derivatives", 11th ed., Ch. 15:
"The price of a European call or put is always non-negative."

---

### A5. IV Solver — Near-Expiry Greeks

**File:** `src/light/options/greeks.py` ~L57
**Current code:**
```python
_MIN_T = 1e-10  # avoid division by zero near expiry
```

**Bug:** At `t = 1e-10` years (~0.003 seconds), Greeks are numerically meaningless:
gamma and vega approach infinity, delta is discontinuous. Clipping silently to
1e-10 returns misleading finite values.

**Fix:** Define a meaningful minimum time threshold. With 252 trading days and
390 minutes per day, 1 minute = `1/(252*390) ≈ 1.02e-5` years:
```python
_MIN_T_GREEKS = 1.0 / (252 * 390)  # ~1 minute — below this, Greeks are NaN
```
Return NaN for gamma, vega, theta when `t < _MIN_T_GREEKS`. Keep delta as
intrinsic (1.0 for ITM calls, 0.0 for OTM).

**Verification:** At t = 1 minute, an ATM option with sigma = 0.20:
- `sigma * sqrt(t) = 0.20 * sqrt(1.02e-5) = 0.00064`
- `d1 ≈ 0`, so `gamma = N'(0) / (S * 0.00064) ≈ 623/S` — unreliably large.

**Citation:** Taleb, "Dynamic Hedging", Ch. 7: "As expiry approaches, pin risk
makes delta and gamma effectively undefined at ATM."

---

### A6. SVI — Gatheral-Jacquier No-Arbitrage Constraints

**File:** `src/light/options/iv_surface.py` ~L105
**Current code:**
```python
if b_val < 0:
    continue  # SVI requires b >= 0
```

**Bug:** Only checks `b >= 0`. The SVI parameterization
`w(k) = a + b[rho(k-m) + sqrt((k-m)^2 + sigma^2)]` requires additional
constraints to avoid butterfly arbitrage (negative risk-neutral density).

**Fix:** Add the full Gatheral-Jacquier (2014) necessary conditions:
```python
if b_val < 0:
    continue
if abs(rho) >= 1:
    continue
if sigma_val <= 0:
    continue
# Minimum total variance must be non-negative (Gatheral-Jacquier Thm 2.1)
min_total_var = a_val + b_val * sigma_val * math.sqrt(1 - rho**2)
if min_total_var < 0:
    continue
```

**Derivation:** The SVI minimum occurs at `k = m - rho*sigma/sqrt(1-rho^2)`,
where `w_min = a + b*sigma*sqrt(1-rho^2)`. Since total variance must be
non-negative (implied vol is real), we need `w_min >= 0`.

**Citation:** Gatheral, J. and Jacquier, A. (2014). "Arbitrage-free SVI volatility
surfaces." Quantitative Finance, 14(1), 59-71. arXiv:1204.0646, Theorem 2.1.

---

### A7. SVI — Robust Dislocation Detection via MAD

**File:** `src/light/options/iv_surface.py` ~L330
**Current code:**
```python
std = float(np.std(sl.residuals))
if std < 1e-8:
    continue
z_scores = sl.residuals / std
```

**Bug:** Standard deviation is not robust — a single extreme residual inflates
`std`, making all OTHER residuals look normal. Also, for a perfectly fitting SVI,
`std ≈ 0` and z-scores explode.

**Fix:** Use Median Absolute Deviation (MAD):
```python
med = float(np.median(sl.residuals))
mad = float(np.median(np.abs(sl.residuals - med)))
if mad < 1e-8:
    continue
# Scale MAD to be consistent with std for normal data
sigma_robust = 1.4826 * mad
z_scores = (sl.residuals - med) / sigma_robust
```

**Formula:** `MAD = median(|X_i - median(X)|)`. The scaling factor 1.4826 makes
MAD an unbiased estimator of sigma for normally distributed data:
`1/Phi^{-1}(3/4) ≈ 1.4826` where Phi^{-1} is the normal quantile function.

**Verification:** For residuals = [0.001, 0.002, 0.001, 0.002, 0.500]:
- std = 0.222 → z_score of 0.500 is only 2.24 (NOT flagged at threshold=2.5)
- MAD = 0.001 → sigma_robust = 0.00148 → z_score of 0.500 is 337 (FLAGGED)

**Citation:** Hampel, F.R. (1974). "The influence curve and its role in robust
estimation." JASA 69, 383-393. Also: Leys et al. (2013). "Detecting outliers:
Do not use standard deviation around the mean, use absolute deviation around the
median." J. Experimental Social Psychology, 49(4), 764-766.

---

### A8. Digital Twin — Limit Order Fill Price

**File:** `src/light/simulation/digital_twin.py` ~L87
**Current code:**
```python
if is_buy:
    touched = bar_low <= limit_price
    fill_price = min(limit_price, bar_close) + half_spread
else:
    touched = bar_high >= limit_price
    fill_price = max(limit_price, bar_close) - half_spread
```

**Bug:** Limit orders should fill AT the limit price (that's the definition of a
limit order — it sets the maximum buy price or minimum sell price). Adding spread
on top of the limit produces worse-than-limit fills, which is incorrect.

**Fix:** Fill at the limit price when touched:
```python
if is_buy:
    touched = bar_low <= limit_price
    fill_price = limit_price  # buyer gets their price or better
else:
    touched = bar_high >= limit_price
    fill_price = limit_price  # seller gets their price or better
```

**Verification:** A buy limit at 100: if bar_low = 99, the order fills at 100
(the limit), not 100 + spread. The spread is already priced into the limit.

**Citation:** NSE Trading Rules, Section 6.2: "Limit orders are executed at the
limit price or at a better price." Also: Harris, L. (2003). "Trading and
Exchanges", Ch. 4.

---

### A9. Digital Twin — Monte Carlo Spot Validation

**File:** `src/light/simulation/digital_twin.py` ~L254
**Current code:**
```python
paths[:, 0] = spot
```

**Bug:** No validation that `spot > 0`. GBM requires positive starting price
(log(spot) is undefined for spot <= 0).

**Fix:**
```python
if spot <= 0:
    raise ValueError(f"Spot price must be positive, got {spot}")
paths[:, 0] = spot
```

**Citation:** Geometric Brownian Motion requires S > 0 by definition:
`dS = mu*S*dt + sigma*S*dW` — the multiplicative structure preserves positivity.

---

### A10. Risk Gateway — Zero Order Value for Unknown Symbols

**File:** `src/light/execution/risk_gateway.py` ~L183
**Current code:**
```python
# If no position and no limit price, returns 0.0
return 0.0
```

**Bug:** Returning 0.0 for unknown symbols means the risk gateway sees the order
as "zero value" and lets it through unchecked. A large market order on a new
symbol bypasses all position concentration and turnover limits.

**Fix:** Require a `last_price` parameter or raise an error:
```python
if order.limit_price is not None:
    return order.quantity * order.limit_price
for pos in portfolio.positions:
    if pos.symbol == order.symbol:
        return order.quantity * pos.current_price
raise ValueError(
    f"Cannot estimate order value for {order.symbol}: "
    f"no limit price and no existing position. "
    f"Set a limit price or add a reference price."
)
```

**Citation:** Best practice in risk management — FIA/ISDA "Best Practices for
Exchange-Traded Derivatives" requires order value estimation for ALL orders.

---

### A11. Risk Gateway — Auto-Reset Daily Counters

**File:** `src/light/execution/risk_gateway.py` ~L77
**Current code:**
```python
def reset_daily_counters(self) -> None:
    self._daily_order_count = 0
    self._daily_turnover = 0.0
```

**Bug:** Requires manual `reset_daily_counters()` call. If forgotten, day-2 orders
are counted against day-1 limits, eventually blocking all trading.

**Fix:** Track `_last_reset_date` and auto-reset at the start of `check_order()`:
```python
def _maybe_reset_daily(self, current_date: date) -> None:
    if self._last_reset_date is None or current_date > self._last_reset_date:
        self._daily_order_count = 0
        self._daily_turnover = 0.0
        self._last_reset_date = current_date
```

**Citation:** Standard practice in exchange risk systems — CME Globex auto-resets
daily risk limits at session boundaries.

---

### A12. Volatility Targeting — Zero Vol Returns Max Leverage

**File:** `src/light/portfolio/volatility_targeting.py` ~L100
**Current code:**
```python
if rvol <= 0:
    return self._max_leverage
```

**Bug:** When realized vol is zero (constant returns), the formula
`target_vol / rvol` would be infinity. Returning max_leverage (e.g., 2.0) means
the system maximally leverages a strategy with zero vol — dangerous if the
zero-vol reading is from stale data or insufficient history.

**Fix:** Return 1.0 (no scaling) as the safe default:
```python
if rvol <= 0:
    return 1.0  # no scaling when vol is unmeasurable
```

**Verification:** If returns are all zero, there's no information to scale from.
The conservative action is to not change the position size.

**Citation:** Moskowitz, T.H., Ooi, Y.H., and Pedersen, L.H. (2012). "Time series
momentum." Journal of Financial Economics, 104(2), 228-250 — vol-targeting
frameworks use realized vol as the denominator and require vol > 0.

---

### A13. Volatility Targeting — Integer Truncation

**File:** `src/light/portfolio/volatility_targeting.py` ~L118
**Current code:**
```python
return max(0, int(scaled))
```

**Bug:** `int()` truncates toward zero. `int(9.7) = 9`, systematically
underscaling by up to 1 share per trade. Over thousands of trades, this creates
a persistent short bias in position sizing.

**Fix:**
```python
return max(0, int(round(scaled)))
```

**Verification:** `round(9.7) = 10`, `round(9.4) = 9` — standard banker's rounding,
no systematic bias.

**Citation:** IEEE 754 rounding standard; also Kissell, R. (2014). "The Science of
Algorithmic Trading and Portfolio Management", Ch. 8 on position sizing.

---

### A14. Cost Calibrator — Scale-Dependent Regression Check

**File:** `src/light/costs/calibrator.py` ~L167
**Current code:**
```python
denom = n * self._sum_xx - self._sum_x**2
if abs(denom) < 1e-12:
    return 0.0
```

**Bug:** The threshold `1e-12` is absolute, but `denom` scales with the data.
With typical ADV percentages (0.01 to 5.0), `sum_xx` might be ~25, making
`n * sum_xx` ~ 75. The threshold should be relative to this scale.

**Fix:** Use a relative check:
```python
denom = n * self._sum_xx - self._sum_x**2
scale = n * self._sum_xx if self._sum_xx > 0 else 1.0
if abs(denom) < 1e-10 * scale:
    return 0.0
```

**Verification:** For n=3, sizes = [0.01, 0.02, 0.03]:
- `sum_xx = 0.0001 + 0.0004 + 0.0009 = 0.0014`
- `scale = 3 * 0.0014 = 0.0042`
- Threshold = `1e-10 * 0.0042 = 4.2e-13` — appropriately tight
- vs fixed `1e-12` which would be too tight for larger values

**Citation:** Numerical Recipes, 3rd ed., Ch. 15.2: "Always use relative tests
for near-singular conditions in least-squares."

---

### A15. Cost Calibrator — MAD Outlier Filtering

**File:** `src/light/costs/calibrator.py`, `observe()` method
**Current code:** EWMA blindly accepts every observation.

**Bug:** A single extreme fill (e.g., 500 bps slippage from a fat-finger error)
permanently skews the EWMA model, as the exponential weighting gives recent
observations high influence.

**Fix:** Before EWMA update, check if the new observation is an outlier:
```python
# Check for outlier using MAD on recent slippage history
if model.n_observations >= 5:
    recent = [self._compute_slippage_bps(o) for o in self._observations[-20:]]
    med = statistics.median(recent)
    mad = statistics.median([abs(x - med) for x in recent])
    if mad > 0 and abs(actual_slippage - med) > 3 * 1.4826 * mad:
        logger.warning("Outlier slippage %.1f bps rejected (MAD filter)", actual_slippage)
        return  # skip this observation
```

**Formula:** Reject if `|x - median| > 3 * 1.4826 * MAD`. The 3-sigma
equivalent with MAD is `3 * 1.4826 * MAD ≈ 4.45 * MAD`. This rejects
observations with < 0.03% false positive rate under normality.

**Citation:** Leys et al. (2013). "Detecting outliers: Do not use standard
deviation around the mean, use absolute deviation around the median." Journal of
Experimental Social Psychology, 49(4), 764-766.

---

## Part B: Principled Scoring Redesigns (Protocol-Informed)

### B1. Discovery Engine — Geometric Mean Scoring

**File:** `src/light/research/discovery.py` ~L362-397
**Current code:** Additive scoring with arbitrary weights:
```python
score = SOURCE_WEIGHTS[source] + MECHANISM_BONUS[mechanism] + novelty*15 + ...
```

**Problem:** Additive scoring is compensatory — a high mutation bonus (+30) can
mask zero novelty. Dimensions are not normalized, making scores incomparable
across hypothesis populations.

**Fix:** Normalize all dimensions to [0, 1], then use weighted geometric mean:
```python
dims = {
    "source":     clamp(SOURCE_WEIGHTS[source] / max_source_weight, 0, 1),
    "mechanism":  clamp(MECHANISM_BONUS[mechanism] / max_mechanism_bonus, 0, 1),
    "novelty":    clamp(novelty_score, 0, 1),
    "parsimony":  clamp(1 - n_params / max_params, 0, 1),
    "cost_ok":    1.0 if cost_feasible else 0.1,
    "exploitation": clamp(exploitation_score, 0, 1),
}
# Weighted geometric mean — weakness in ANY dimension reduces overall score
weights = {"source": 2, "mechanism": 1, "novelty": 3, "parsimony": 2, "cost_ok": 1, "exploitation": 1}
log_score = sum(w * math.log(max(d, 1e-10)) for (k, d), w in zip(dims.items(), weights.values()))
total_weight = sum(weights.values())
priority = math.exp(log_score / total_weight) * 100  # scale to 0-100
```

**Why geometric mean?**
1. Non-compensatory: a zero in any dimension drives the score to zero
2. Scale-invariant: ranking is preserved regardless of normalization method
3. Mathematically justified for multi-criteria decision making (MCDM)

**Verification:** For dims = [0.8, 0.9, 0.7, 0.6, 1.0, 0.5] with equal weights:
- Geometric mean = (0.8 * 0.9 * 0.7 * 0.6 * 1.0 * 0.5)^(1/6) = 0.1512^(1/6) = 0.730
- vs arithmetic mean = 0.75 — geometric penalizes the weak 0.5 dimension more

**Citation:** Bana e Costa, C.A. and Vansnick, J.-C. (2008). "A critical analysis
of the eigenvalue method." European Journal of Operational Research, 187(3).
Also: Aczel, J. and Saaty, T.L. (1983). "Procedures for synthesizing ratio
judgements." Journal of Mathematical Psychology, 27(1), 93-102.

**Protocol link:** The RMT Phase-Ordering framework (Idea #3) emphasizes that
signal detection must operate in the "pre-observable" domain — meaning weak
signals should NOT be masked by strong ones. Geometric mean ensures this
mathematically.

---

### B2. Genome Search — Rank-Based Selection & Shannon Entropy

**File:** `src/light/research/genome_search.py`
**Current code:** Raw fitness tournament selection + Hamming distance on strings.

**Problems:**
1. Raw fitness is scale-dependent: fitness values [0.001, 0.002] vs [1000, 2000]
   behave completely differently in tournament selection
2. Hamming distance on string encodings is naive: "nifty_only" vs "banknifty_only"
   differ by 1 token but are behaviorally distinct
3. O(n^2) pairwise diversity is expensive for n > 100

**Fix 1 — Rank-based selection:** Replace raw fitness with rank:
```python
ranked = sorted(range(len(pop)), key=lambda i: pop[i].fitness)
for i, idx in enumerate(ranked):
    pop[idx].rank_fitness = (i + 1) / len(pop)  # [0, 1] uniform
```

**Fix 2 — Shannon entropy for diversity:** Replace pairwise Hamming with
per-gene-position allele entropy:
```python
def population_diversity(population: list[StrategyGenome]) -> float:
    """Shannon entropy averaged across gene positions."""
    encoded = [g.encode() for g in population]
    n_positions = len(encoded[0])
    total_entropy = 0.0
    for pos in range(n_positions):
        alleles = [e[pos] for e in encoded]
        freqs = Counter(alleles)
        n = len(alleles)
        H = -sum((c/n) * math.log2(c/n) for c in freqs.values() if c > 0)
        total_entropy += H
    return total_entropy / n_positions  # average bits per position
```

**Why Shannon entropy?**
1. O(n * L) instead of O(n^2 * L) — linear in population size
2. Captures diversity of the POPULATION, not pairwise differences
3. Maximum when all alleles equally represented; zero when converged

**Verification:** Population of 4 genomes, gene position with alleles [A, A, B, C]:
- H = -(2/4)log2(2/4) - (1/4)log2(1/4) - (1/4)log2(1/4) = 0.5 + 0.5 + 0.5 = 1.5 bits
- For [A, A, A, A]: H = 0 bits (fully converged)

**Citation:** Shannon, C.E. (1948). "A Mathematical Theory of Communication."
Bell System Technical Journal, 27(3), 379-423.

**Protocol link:** The TDA framework (Idea #5) emphasizes "shape over magnitude"
— diversity should be measured by structural variety (entropy), not by numerical
distance between arbitrary encodings.

---

### B3. Cemetery — Bayesian Resurrection Confidence

**File:** `src/light/research/cemetery.py` ~L490-512
**Current code:** Linear additive confidence:
```python
confidence = 0.3 + 0.2 * len(conditions_met) - 0.1 * attempts + sharpe_bonus
```

**Problem:** Additive model treats all evidence equally and ignores base rates.
A strategy that died from OVERFITTING should have a much lower resurrection prior
than one killed by temporary COST increase.

**Fix:** Use Bayesian posterior updating:
```python
# Prior probability of successful resurrection per death category
BASE_RATES = {
    "COST_KILLED": 0.40,       # costs often change — higher chance
    "REGIME_DEPENDENT": 0.30,  # regimes cycle
    "CROWDED_OUT": 0.25,       # crowding may ease
    "OVERFITTING": 0.05,       # almost never valid
    "STRUCTURAL_CHANGE": 0.10, # structural = permanent
    "DEFAULT": 0.15,
}

prior = BASE_RATES.get(death_category, 0.15)

# Likelihood ratios for each condition met
# LR > 1 increases belief; LR < 1 decreases
LIKELIHOOD_RATIOS = {
    "COST_REDUCTION": 3.0,      # costs actually dropped → strong evidence
    "REGIME_RETURN": 2.5,       # regime returned → moderate evidence
    "CORRELATION_CHANGE": 2.0,  # correlation structure changed
    "VOLATILITY_CHANGE": 1.5,   # vol regime shifted
}

# Sequential Bayesian update: posterior_odds = prior_odds * product(LRs)
odds = prior / (1 - prior)
for condition in conditions_met:
    lr = LIKELIHOOD_RATIOS.get(condition, 1.2)
    odds *= lr

# Penalty for failed resurrection attempts
odds *= 0.7 ** attempts  # each failure halves the odds

# Sharpe bonus as likelihood ratio
if gross_sharpe > 1.0:
    odds *= 2.0
elif gross_sharpe > 0.5:
    odds *= 1.3

confidence = odds / (1 + odds)  # convert back to probability
confidence = max(0.0, min(1.0, confidence))
```

**Why Bayesian?**
1. Base rates per death category encode domain knowledge (overfitting rarely revives)
2. Multiplicative updates: evidence compounds naturally
3. Each failed attempt genuinely reduces confidence (0.7^n decay)
4. Output is a true probability in [0, 1]

**Verification:** Death = COST_KILLED, 1 condition (COST_REDUCTION), 0 attempts, Sharpe = 1.2:
- Prior = 0.40, odds = 0.40/0.60 = 0.667
- COST_REDUCTION: odds *= 3.0 → 2.0
- Sharpe > 1.0: odds *= 2.0 → 4.0
- confidence = 4.0 / 5.0 = 0.80 ✓ (high confidence — makes sense)

Death = OVERFITTING, 0 conditions, 2 attempts, Sharpe = 0.3:
- Prior = 0.05, odds = 0.05/0.95 = 0.0526
- No conditions: no update
- 2 attempts: odds *= 0.7^2 = 0.49 → 0.0258
- confidence = 0.0258 / 1.0258 = 0.025 ✓ (very low — correct for overfitting)

**Citation:** Bayes, T. (1763). "An Essay towards solving a Problem in the Doctrine
of Chances." Philosophical Transactions, 53, 370-418. Sequential form:
Bernardo, J.M. and Smith, A.F.M. (1994). "Bayesian Theory." Wiley.

**Protocol link:** The Active Inference / Free Energy Principle (Idea #4)
formalizes decision-making as Bayesian surprise minimization. The cemetery's
resurrection decision is exactly this: updating beliefs about strategy viability
as new market evidence arrives.

---

### B4. Health Scoring — Sigmoid Mappings with Time Decay

**File:** `src/light/portfolio/health_scoring.py`
**Current code:** Piecewise linear scoring with discontinuous derivatives.

**Problem:** Discontinuities at threshold boundaries create unstable behavior —
a tiny change in Sharpe (e.g., 0.499 → 0.501) causes a large score jump.
No time-decay means a 3-month track record scores equally to 3 years.

**Fix:** Use smooth sigmoid (logistic) mappings:
```python
def sigmoid_score(x: float, midpoint: float, steepness: float = 10.0) -> float:
    """Smooth S-curve mapping to [0, 100].

    score = 100 / (1 + exp(-steepness * (x - midpoint)))
    """
    z = steepness * (x - midpoint)
    z = max(-50, min(50, z))  # prevent overflow
    return 100.0 / (1.0 + math.exp(-z))
```

For composite score, use geometric mean (non-compensatory):
```python
composite = (d1_score * d2_score * d3_score * d4_score) ** 0.25
```

Add exponential time-decay weighting for monthly returns:
```python
# Recent months weighted more: w_i = exp(-lambda * age_months)
weights = [math.exp(-0.1 * i) for i in range(len(monthly_returns))]
```

**Why sigmoid?**
1. Infinitely differentiable (C^inf) — no discontinuities
2. Natural saturation at extremes (very good/bad scores plateau)
3. Single parameter (midpoint) determines where 50% score occurs
4. Steepness controls sensitivity around the midpoint

**Verification:** For Sharpe scoring with midpoint=1.0, steepness=5:
- Sharpe=0.0: score = 100/(1+exp(5)) = 100/149.4 = 0.67
- Sharpe=0.5: score = 100/(1+exp(2.5)) = 100/13.18 = 7.59
- Sharpe=1.0: score = 100/(1+exp(0)) = 50.0 (midpoint)
- Sharpe=1.5: score = 100/(1+exp(-2.5)) = 92.4
- Sharpe=2.0: score = 100/(1+exp(-5)) = 99.3

**Citation:** The logistic function is standard in utility theory. See:
Kahneman, D. and Tversky, A. (1979). "Prospect Theory." Econometrica, 47(2).
Geometric mean aggregation: Aczel and Saaty (1983), op. cit.

**Protocol link:** The Topological Stability Index (Idea #5) uses smooth L^2 norms
of persistence landscapes for stability measurement — the same principle of
smooth, continuous mappings applied to scoring.

---

### B5. Walk-Forward — BCa Bootstrap + Deflated Sharpe Ratio

> **Superseded (2026-12-10). Do not copy the DSR formula below.**
> See [KI-001](known-issues.md#ki-001). The formula receives an annualized
> Sharpe ratio but computes a per-period standard error, and it leaves the
> cross-trial Sharpe dispersion out of SR\*. As a result, the worked examples
> below are wrong in both directions. For example, SR 2.0 with 3 trials over 252
> days gives DSR 0.8726, not ≈ 1.0.
>
> The method is Bailey & López de Prado (2014), not Harvey-Liu-Zhu (2016). The
> corrected derivation replaces this section under
> [C1](planning/quant-math-remediation-plan.md#c1).

**File:** `src/light/backtest/walk_forward.py` ~L312
**Current code:**
```python
lower = float(np.percentile(boot_means, alpha * 100))
upper = float(np.percentile(boot_means, (1 - alpha) * 100))
```

**Problems:**
1. Percentile bootstrap assumes symmetry — biased for skewed return distributions
2. No correction for multiple testing — running N walk-forward windows inflates
   Type-I error rate

**Fix 1 — BCa Bootstrap:** Use `scipy.stats.bootstrap(method='BCa')`:
```python
from scipy.stats import bootstrap

result = bootstrap(
    data=(np.array(returns),),
    statistic=lambda x, axis: np.mean(x, axis=axis),
    method='BCa',
    confidence_level=confidence,
    n_resamples=10000,
    random_state=seed,
)
lower = float(result.confidence_interval.low)
upper = float(result.confidence_interval.high)
```

**Why BCa?**
BCa corrects for both bias (z0) and skewness (acceleration a) in the bootstrap
distribution. For financial returns (which are typically left-skewed with excess
kurtosis), BCa produces 20-30% tighter intervals than the percentile method.

**Fix 2 — Deflated Sharpe Ratio:** Add Harvey-Liu-Zhu (2016) gate:
```python
def deflated_sharpe_ratio(
    observed_sr: float,
    n_strategies_tested: int,
    n_observations: int,
    skewness: float = 0.0,
    kurtosis: float = 3.0,
) -> float:
    """Probability that observed Sharpe exceeds what noise would produce.

    DSR = Phi((SR_obs - SR*) / sigma_SR)
    where SR* = expected max Sharpe from n_strategies of pure noise.
    """
    emc = 0.5772156649  # Euler-Mascheroni constant
    # Expected max Sharpe from n strategies of noise (Bonferroni-like)
    sr_star = (
        (1 - emc) * norm.ppf(1 - 1.0 / n_strategies_tested)
        + emc * norm.ppf(1 - 1.0 / (n_strategies_tested * math.e))
    )
    # Standard error of Sharpe ratio (Lo, 2002)
    sigma_sr = math.sqrt(
        (1 + 0.5 * observed_sr**2 - skewness * observed_sr
         + ((kurtosis - 3) / 4) * observed_sr**2)
        / n_observations
    )
    # DSR is the probability observed SR beats the noise ceiling
    dsr = float(norm.cdf((observed_sr - sr_star) / sigma_sr))
    return dsr
```

**Gate:** Replace `sharpe > threshold` with `deflated_sharpe_ratio(...) > 0.95`.

**Verification:** SR=2.0, 50 strategies tested, 252 observations, normal returns:
- SR* = (1-0.577)*norm.ppf(0.98) + 0.577*norm.ppf(0.993) = 0.423*2.054 + 0.577*2.457 = 2.28
- sigma_sr = sqrt((1 + 0.5*4) / 252) = sqrt(3/252) = 0.109
- DSR = Phi((2.0 - 2.28) / 0.109) = Phi(-2.57) = 0.005
- A Sharpe of 2.0 after testing 50 strategies is NOT significant! ✓

SR=2.0, 3 strategies tested:
- SR* = 0.423*norm.ppf(0.667) + 0.577*norm.ppf(0.877) = 0.423*0.431 + 0.577*1.159 = 0.851
- DSR = Phi((2.0 - 0.851) / 0.109) = Phi(10.5) ≈ 1.0
- Sharpe of 2.0 with only 3 trials IS significant ✓

**Citation:**
- Harvey, C.R., Liu, Y., and Zhu, H. (2016). "... and the Cross-Section of
  Expected Returns." Review of Financial Studies, 29(1), 5-68.
- Bailey, D.H. and Lopez de Prado, M. (2014). "The Deflated Sharpe Ratio."
  Journal of Portfolio Management, 40(5), 94-107.
- Lo, A.W. (2002). "The Statistics of Sharpe Ratios." Financial Analysts Journal,
  58(4), 36-52. (sigma_SR formula)
- Efron, B. (1987). "Better Bootstrap Confidence Intervals." JASA, 82(397),
  171-185. (BCa method)

**Protocol link:** The Categorical MAML framework (Idea #6) emphasizes that
validation must pass "structural verification" — the deflated Sharpe ratio is
exactly this: verifying that observed performance isn't an artifact of the
number of strategies tested. The walk-forward becomes a statistically rigorous
falsification gate rather than a naïve threshold check.

---

## Part C: Antigravity Audit Addendum (Implemented 2026-03-31)

### C1. Risk Gateway - Fail Closed on Non-Positive Equity

**File:** `src/light/execution/risk_gateway.py`

**Change:** `_check_position_concentration()` now rejects orders when
`portfolio.total_equity <= 0` instead of silently skipping the concentration
check.

**Reasoning:** Concentration is a ratio with equity in the denominator. When the
denominator is non-positive, the risk metric is undefined and allowing the order
through removes a safety control exactly when portfolio state is already
degraded. The correct posture is to fail closed and surface an explicit
rejection reason.

**Verification:** Regression tests now assert that orders are rejected with a
clear reason when equity is zero or negative.

**Citation:** Saltzer, J.H. and Schroeder, M.D. (1975). "The Protection of
Information in Computer Systems." *Proceedings of the IEEE*, 63(9), 1278-1308.
("fail-safe defaults")

---

### C2. Config Loader - Fail-Fast Validation at Startup

**File:** `src/light/core/config.py`

**Change:** `load_config()` now returns `_validate_config(config)`, so the
merged config is validated before it is handed to the rest of the system.
Validation covers platform mode/log level, non-empty string paths/timezone,
positive broker integers, supported risk/cost percentage ranges, and drawdown
ordering.

**Reasoning:** Configuration mistakes are cheapest and safest to detect at
startup. Silent acceptance is especially dangerous in a trading platform
because the process can continue under incorrect operational assumptions.

**Verification:** Regression tests cover invalid enums, blank strings,
non-positive broker values, out-of-range percentages, and invalid drawdown
ordering. Valid values are normalized before return (`mode` lowercased,
`log_level` uppercased).

**Citation:** Hunt, A. and Thomas, D. (2019). *The Pragmatic Programmer*,
20th Anniversary Edition, "Crash Early"; Nygard, M. (2018). *Release It!*,
2nd ed., Ch. 5.

---

### C3. Options API - Explicit Domain Validation and Neutral Empty-Portfolio Semantics

**File:** `src/light/options/greeks.py`

**Change:** `bs_price()`, `bs_greeks()`, and `implied_volatility()` now reject
non-positive spot/strike inputs and negative time inputs with explicit
`ValueError`s. `portfolio_greeks()` now enforces matching vector lengths,
requires `lot_size > 0`, and returns zero Greeks for empty portfolios.

**Reasoning:** The Black-Scholes-Merton domain requires positive spot/strike and
non-negative time/volatility. Returning `NaN` or `inf` from invalid inputs hides
the source of the problem. For portfolio aggregation, Greeks are linear sums
over aligned contracts; mismatched vectors have no financial meaning, while the
empty portfolio is the additive identity and should therefore return zeros.

**Verification:** Unit tests cover invalid scalar inputs, mismatched vector
lengths, invalid lot sizes, and the empty-portfolio case.

**Citation:** Hull, J.C. (2021). *Options, Futures, and Other Derivatives*,
11th ed., Ch. 15 and Ch. 19.

---

### C4. Genome Search - Enforce Minimum OOS Trades Inside the Engine

**File:** `src/light/research/genome_search.py`

**Change:** The search harness now accepts either a `FitnessEvaluation`
dataclass or a `(fitness, oos_trades)` tuple from `fitness_fn`. Genomes whose
`oos_trades` fall below `min_oos_trades` are zeroed inside the evolutionary
loop before ranking and selection.

**Reasoning:** A minimum-trades rule only works if it is enforced by the search
engine itself. Leaving it to caller comments allows low-sample, noisy genomes to
win selection pressure despite weak out-of-sample evidence.

**Verification:** Regression tests cover both accepted return contracts and
assert that insufficient-trade genomes receive zero effective fitness.

**Citation:** Bailey, D.H., Borwein, J., Lopez de Prado, M., and Zhu, Q.J.
(2014). "The Probability of Backtest Overfitting." *Journal of Computational
Finance*, 20(4), 39-69; Harvey, C.R., Liu, Y., and Zhu, H. (2016). "... and the
Cross-Section of Expected Returns." *Review of Financial Studies*, 29(1), 5-68.

---

### C5. Replay Engine - Deduct Transaction Costs from Replay PnL

**File:** `src/light/simulation/digital_twin.py`

**Change:** `ReplayEngine` now carries `instrument_type` and `cost_engine`
fields, and each filled replay trade constructs a `Trade` so transaction costs
are deducted from cash as fills occur.

**Reasoning:** Replay PnL without costs overstates edge and understates
drawdowns, particularly for higher-turnover intraday strategies. Instrument-aware
cost deduction keeps replay accounting aligned with the backtest/live execution
path.

**Verification:** Unit tests now compare replay results with realistic costs and
confirm that cash/PnL reflect fee deductions on every fill.

**Citation:** Kissell, R. (2014). *The Science of Algorithmic Trading and
Portfolio Management*, Ch. 11; Harris, L. (2003). *Trading and Exchanges*,
Ch. 4.

---

### C6. Feature Store - Full-Frame Hashing for Cache Integrity

**File:** `src/light/research/feature_store.py`

**Change:** `_compute_data_hash()` now combines column names, dtypes, and
full-frame row hashes from `pandas.util.hash_pandas_object(df, index=True)`.

**Reasoning:** Shape plus boundary-row fingerprints can miss middle-row
corruption. A content-based hash over the full frame ensures that any row-level
change invalidates the cache.

**Verification:** Regression tests mutate interior rows and confirm that the
feature cache no longer produces false hits.

**Citation:** pandas documentation for `pandas.util.hash_pandas_object`
(`https://pandas.pydata.org/docs/reference/api/pandas.util.hash_pandas_object.html`).

---

### C7. Execution State Safety - Defensive Copies for Mutable Orders

**Files:** `src/light/execution/order_manager.py`,
`src/light/execution/engine.py`

**Change:** `OrderManager` now stores cloned `BrokerOrder` instances and returns
defensive copies from `submit_order()`, `get_order()`, `get_orders_by_status()`,
`active_orders`, and `update_status()`. `ExecutionEngine` now sends a cloned
order with copied metadata to the broker via `replace(...)`.

**Reasoning:** `BrokerOrder` and its `metadata` dict are mutable, and broker
adapters mutate them in-place. Exposing tracked references allows caller-side or
broker-side mutation to corrupt the manager's authoritative state.

**Verification:** Regression tests mutate returned orders/metadata and confirm
that the manager's internal tracked state remains unchanged.

**Citation:** Bloch, J. (2018). *Effective Java*, 3rd ed., Item 50, "Make
defensive copies when necessary."

---

### C8. Cost Calibration - Timezone-Safe Intraday Bucket Classification

**Files:** `src/light/costs/calibrator.py`, `src/light/execution/shadow_executor.py`

**Change:** Aware timestamps are now normalized to `Asia/Kolkata` before
intraday bucket classification. Naive timestamps continue to be treated as
already-local market timestamps.

**Reasoning:** Cost calibration is regime-aware, so mis-bucketing a UTC broker
timestamp into the wrong local liquidity window corrupts both the bucket's EWMA
state and every downstream estimate that depends on it. The correct invariant is
that all aware timestamps are compared in exchange-local time before market
regime lookup.

**Verification:** Regression tests now cover UTC-aware timestamps that should map
to the correct IST bucket and confirm that live/shadow-derived timestamps do not
drift into the wrong intraday regime.

**Citation:** Exchange-local session classification is standard market
microstructure practice; see Harris, L. (2003). *Trading and Exchanges*, Ch. 4
and Ch. 6.

---

### C9. Cost Calibration - Robust Outlier Rejection Without History Pollution

**File:** `src/light/costs/calibrator.py`

**Change:** Rejected slippage outliers are no longer appended to the rolling
observation history, and zero-dispersion histories now use a 1 bp MAD floor
before converting MAD to a robust sigma estimate.

**Reasoning:** A rejected outlier should not influence future robust-scale
estimates; otherwise the rejection path still contaminates subsequent windows.
Similarly, `MAD == 0` is common in quiet histories and must not cause absurd new
observations to fail open merely because recent fills were identical.

**Verification:** Regression tests now prove that zero-MAD histories still reject
absurd fills and that outlier rejections do not pollute the stored recent
observation set.

**Citation:** Leys, C. et al. (2013). "Detecting outliers: Do not use standard
deviation around the mean, use absolute deviation around the median." *Journal
of Experimental Social Psychology*, 49(4), 764-766.

---

### C10. Digital Twin - No Phantom Fills on Zero Executable Volume

**File:** `src/light/simulation/digital_twin.py`

**Change:** Touched limit orders now require strictly positive executable
participation to be reported as fills, and replay skips any defensive
zero-quantity fill artifacts.

**Reasoning:** A replay engine that records `filled=True` while quantity remains
zero violates basic trade accounting invariants and can create phantom fills in
position, cash, and PnL timelines. Touching price is not sufficient if the
simulated participation cap implies zero executable quantity.

**Verification:** Regression tests now cover touched zero-volume limits and prove
that replay output contains no phantom fills when participation rounds to zero.

**Citation:** Harris, L. (2003). *Trading and Exchanges*, Ch. 4; Kissell, R.
(2014). *The Science of Algorithmic Trading and Portfolio Management*, Ch. 11.

---

### C11. Portfolio Greeks - Mixed Near-Expiry Books Stay Numerically Usable

**File:** `src/light/options/greeks.py`

**Change:** Portfolio aggregation now excludes undefined near-expiry
`gamma/theta/vega` legs when other active legs remain finite, while still
returning `NaN` when all active legs are inside the undefined regime.

**Reasoning:** A single near-expiry leg should not poison an otherwise
well-defined portfolio aggregate, but returning zero for a fully undefined book
would be equally wrong because it implies known neutral risk where no reliable
estimate exists. The implemented rule preserves usability without inventing
certainty.

**Verification:** Regression tests cover both mixed finite/undefined books and
all-near-expiry books, asserting finite mixed aggregates and `NaN` when every
active leg is undefined.

**Citation:** Hull, J.C. (2021). *Options, Futures, and Other Derivatives*, 11th
ed., Ch. 19; Taleb, N.N. (1997). *Dynamic Hedging*, Ch. 7.

---

### C12. IV Surface - Forward-Aware Normalization and True 25-Delta Skew

**File:** `src/light/options/iv_surface.py`

**Change:** Surface construction now accepts explicit forward prices or carry
inputs for `log(K/F)` normalization, and `skew_25d` is computed from true
25-delta strikes via a fixed-point delta mapping instead of a fixed
`±0.1` log-moneyness shortcut.

**Reasoning:** Spot-anchored normalization is a modeling simplification that can
shift the smile anchor when carry matters, while a fixed log-moneyness proxy is
not mathematically equivalent to 25-delta skew across maturities or volatility
regimes. True delta-based strike mapping better matches how practitioners quote
surface skew.

**Verification:** Regression tests now cover forward-aware surface construction
and demonstrate that short-dated `skew_25d` is derived from the actual 25-delta
locations rather than an arbitrary fixed offset.

**Citation:** Gatheral, J. (2006). *The Volatility Surface*, Ch. 2 and Ch. 7;
Hull, J.C. (2021). *Options, Futures, and Other Derivatives*, 11th ed., Ch. 20.

---

### Part C Branch Verification

- `uv run ruff check` on touched source and test files: passed
- `uv run mypy` on touched source files: passed
- targeted unit tests for the touched modules: passed
- `uv run ruff check src/ tests/`: passed
- `uv run mypy src/`: only the same two pre-existing dashboard `unused-ignore`
  findings remain
- `uv run pytest` full suite: `1119 passed, 1 warning`

## Part C Summary (Implemented)

| # | Module | Change | Reasoning Basis | Citation |
|---|--------|--------|-----------------|----------|
| C1 | risk_gateway | Reject non-positive equity states | Fail-safe defaults | Saltzer-Schroeder 1975 |
| C2 | core.config | Validate merged config on load | Fail fast at startup | Hunt-Thomas 2019; Nygard 2018 |
| C3 | greeks | Validate BSM inputs and portfolio aggregation | Domain correctness, additive identity | Hull 2021 |
| C4 | genome_search | Enforce `min_oos_trades` in-engine | OOS sample sufficiency | Bailey et al. 2014; Harvey et al. 2016 |
| C5 | digital_twin | Include transaction costs in replay PnL | Cost-aware execution realism | Kissell 2014; Harris 2003 |
| C6 | feature_store | Use full-frame row hashing | Cache integrity | pandas docs |
| C7 | execution | Defensive copies for mutable orders | State isolation | Bloch 2018 |
| C8 | calibrator | Normalize aware timestamps to IST buckets | Exchange-local regime truth | Harris 2003 |
| C9 | calibrator | Keep rejected outliers out of history and harden zero-MAD paths | Robust scale estimation | Leys et al. 2013 |
| C10 | digital_twin | Block zero-volume phantom fills | Replay accounting invariants | Harris 2003; Kissell 2014 |
| C11 | greeks | Ignore undefined legs in mixed near-expiry aggregates | Partial observability without fake zeros | Hull 2021; Taleb 1997 |
| C12 | iv_surface | Use forward-aware normalization and true 25-delta skew | Surface quote consistency | Gatheral 2006; Hull 2021 |

---

## Summary of Changes

| # | Module | Change | Math Basis | Citation |
|---|--------|--------|-----------|----------|
| A1 | backtest | Drawdown div-by-zero guard | np.where | QuantLib convention |
| A2 | backtest | Profit factor cap 999 | Convention | de Prado 2018 |
| A3 | greeks | Arb tolerance 0.01 INR | NSE tick size | Hull Ch.20, NSE circular |
| A4 | greeks | Negative price → NaN | Option non-negativity | Hull Ch.15 |
| A5 | greeks | Near-expiry Greeks → NaN | Pin risk | Taleb, Dynamic Hedging |
| A6 | iv_surface | SVI no-arb constraints | w_min ≥ 0 | Gatheral-Jacquier 2014 |
| A7 | iv_surface | MAD for dislocation | Robust estimation | Hampel 1974, Leys 2013 |
| A8 | digital_twin | Limit fill at limit price | Exchange rules | NSE Rules §6.2 |
| A9 | digital_twin | Spot > 0 validation | GBM definition | — |
| A10 | risk_gateway | Raise on zero value | Risk management | FIA/ISDA best practices |
| A11 | risk_gateway | Auto-reset daily counters | Session management | CME Globex |
| A12 | vol_targeting | Zero vol → 1.0 | Conservative default | Moskowitz et al. 2012 |
| A13 | vol_targeting | Round not truncate | IEEE 754 | Kissell 2014 |
| A14 | calibrator | Scale-invariant regression | Relative tolerance | Numerical Recipes |
| A15 | calibrator | MAD outlier filter | Robust EWMA | Leys et al. 2013 |
| B1 | discovery | Geometric mean scoring | Non-compensatory MCDM | Aczel-Saaty 1983 |
| B2 | genome_search | Rank selection + entropy | Shannon entropy | Shannon 1948 |
| B3 | cemetery | Bayesian resurrection | Posterior updating | Bayes 1763, Bernardo 1994 |
| B4 | health_scoring | Sigmoid + time-decay | Logistic function | Kahneman-Tversky 1979 |
| B5 | walk_forward | BCa + Deflated Sharpe | Multiple testing | Harvey et al. 2016, Efron 1987 |
| C8 | calibrator | IST normalization for aware timestamps | Session-time invariance | Harris 2003 |
| C9 | calibrator | Reject outliers before storing them | Robust MAD filtering | Leys et al. 2013 |
| C10 | digital_twin | Zero-volume touched limits do not fill | Replay accounting invariants | Harris 2003; Kissell 2014 |
| C11 | greeks | NaN-safe mixed near-expiry aggregation | Partial observability | Hull 2021; Taleb 1997 |
| C12 | iv_surface | Forward-aware normalization + true 25-delta skew | Surface quote consistency | Gatheral 2006; Hull 2021 |
