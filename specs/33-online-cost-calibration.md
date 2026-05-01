<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Online Cost Calibration

| Field | Value |
|-------|-------|
| **ID** | M-33 |
| **Phase** | 6 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 13.2 — Online Cost Calibrator |
| **Status** | `[ ]` Not Started |

## Purpose

Continuously learn the **true cost of trading** each instrument at each time of day, and feed calibrated costs back into the backtest engine, portfolio optimizer, and execution layer so the system never operates on stale cost assumptions. Cost assumptions are the single largest source of backtest-to-live divergence.

## Scope

### In Scope
- Per-instrument, per-time-bucket cost model:
  - `spread_bps`: EWMA of quoted spreads
  - `slippage_bps`: EWMA of actual vs expected fill price
  - `impact_bps`: Regression of slippage on order_size / ADV
  - `rejection_rate`: Fraction of orders rejected/cancelled
  - `partial_fill_rate`: Fraction of orders partially filled
  - `fill_latency_ms`: EWMA of order-to-fill time
- 8 time buckets (IST):
  1. **OPEN_AUCTION**: 9:00-9:15
  2. **EARLY_MORNING**: 9:15-9:45
  3. **MID_MORNING**: 9:45-11:30
  4. **LUNCH**: 11:30-13:00
  5. **AFTERNOON**: 13:00-14:30
  6. **CLOSING_APPROACH**: 14:30-15:15
  7. **CLOSE_AUCTION**: 15:15-15:30
  8. **EXPIRY_DAY_OVERRIDE**: overrides all buckets on expiry days
- Observation extraction from every fill (paper or live):
  - Instrument, timestamp, time bucket, side
  - Order size (lots + % of ADV)
  - Price progression: signal_price → order_price → fill_price
  - Quoted spread, fill latency, partial/rejected flags, expiry day flag
  - Timezone-aware timestamps are normalized to IST before bucketing so UTC
    broker/audit timestamps land in the correct intraday regime
- Decay model: observations >60 trading days old receive exponentially
  decreasing weight (half-life = 20 trading days)
- Outlier handling: rejected slippage outliers are not persisted into the
  rolling observation store, and zero-dispersion histories use a small positive
  MAD floor so absurd fills do not fail open
- Conservative fallback defaults (when <10 observations per bucket):
  - NIFTY futures: spread 0.5, slippage 1.0, impact 3.0 bps
  - NIFTY options ATM: spread 3, slippage 5, impact 15 bps
  - NIFTY options OTM: spread 8, slippage 12, impact 30 bps
  - Stock futures liquid: spread 2, slippage 3, impact 8 bps
  - Stock futures illiquid: spread 8, slippage 10, impact 25 bps
  - Equity large cap: spread 3, slippage 5, impact 10 bps
  - Equity mid cap: spread 8, slippage 12, impact 30 bps
- Cost estimate API: given (instrument, side, size, timestamp) → returns
  spread_bps, slippage_bps, rejection_prob, partial_fill_prob,
  fill_latency, confidence level (CALIBRATED vs INSUFFICIENT_DATA)
- Export for backtest: calibrated costs → CostSchedule (time-varying spreads,
  size-impact regression, base slippage, expiry day multiplier)
- Closes the feedback loop: live fills → cost calibrator → updated backtest assumptions

### Out of Scope (Deferred)
- Real-time spread monitoring via market data websocket (uses fill data only initially)
- Cross-instrument cost correlation modeling
- Cost prediction (forecasting future costs vs calibrating from past fills)
- Automated brokerage negotiation alerts
- Regulatory change detection (STT rate changes must be manually updated)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-04: Cost Engine | Baseline cost schema and computation | Hard |
| M-15: Execution Engine | Fill events with price progression data | Hard |
| M-16: Live Trading Ops | Live fills to learn from | Hard |
| M-26: Intraday Pipeline | Intraday data for calibrating time-bucket costs | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-31: Alpha Genome Search | Calibrated costs for realistic fitness evaluation | Soft |
| M-05: Backtest Engine | Import updated cost schedules for future backtests | Soft |
| M-20: Multi-Strategy Portfolio | Cost-aware allocation decisions | Soft |

## Data Structures

### CostObservation (from each fill event)
```
Fields:
  instrument: str (symbol)
  timestamp: datetime
  time_bucket: TimeBucket (one of 8)
  side: str (BUY/SELL)
  order_size_lots: int
  order_size_pct_adv: float (quantity_inr / instrument_adv_inr)
  expected_price: float (signal_price — when signal fired)
  order_price: float (when order submitted)
  fill_price: float (actual fill price)
  quoted_spread_bps: float
  fill_latency_ms: float
  was_partial: bool
  was_rejected: bool
  is_expiry_day: bool
```

### TimeBucket (enum)
```
OPEN_AUCTION       = "09:00-09:15"
EARLY_MORNING      = "09:15-09:45"
MID_MORNING        = "09:45-11:30"
LUNCH              = "11:30-13:00"
AFTERNOON          = "13:00-14:30"
CLOSING_APPROACH   = "14:30-15:15"
CLOSE_AUCTION      = "15:15-15:30"
EXPIRY_DAY_OVERRIDE = "expiry_override"
```

### CostModel (per instrument-bucket pair)
```
Fields:
  spread_bps: float (EWMA)
  slippage_bps: float (EWMA)
  impact_bps: float (regression coefficient: slippage vs order_size_pct_adv)
  impact_intercept: float (regression intercept)
  rejection_rate: float (fraction, EWMA)
  partial_fill_rate: float (fraction, EWMA)
  fill_latency_ms: float (EWMA)
  n_observations: int
  last_updated: datetime
  expiry_multiplier: float (cost ratio on expiry days vs normal days)
```

### CostEstimate (returned by get_cost_estimate)
```
Fields:
  spread_bps: float
  slippage_bps: float (base + impact * size_fraction)
  rejection_prob: float
  partial_fill_prob: float
  expected_fill_latency_ms: float
  confidence: enum (CALIBRATED, INSUFFICIENT_DATA)
  n_observations: int
```

### CostSchedule (exported for backtest engine)
```
Fields:
  time_varying_spread: dict[TimeBucket, float]
  size_impact_regression: {coefficient: float, intercept: float}
  base_slippage: float
  expiry_day_multiplier: float
```

### CostCalibrationConfig
```
Fields:
  ewma_span: int (default 20 — controls EWMA decay)
  decay_start_days: int (default 60 — observations older than this decay)
  decay_half_life_days: int (default 20)
  min_observations_for_calibrated: int (default 10)
  fallback_defaults: dict[str, CostDefaults]
```

## Algorithms

### Fill Observation Extraction
```
On every fill (paper or live):
1. Classify timestamp to TimeBucket:
    - Check is_expiry_day flag first → EXPIRY_DAY_OVERRIDE
   - Else: normalize aware timestamps to IST, then match IST time to bracket boundaries
2. Compute derived fields:
   - actual_slippage_bps = (fill_price - order_price) / order_price * 10000
   - size_fraction = order_size_lots * lot_value / instrument_adv_inr
3. Create CostObservation, append to store
4. Update relevant CostModel
```

### EWMA Model Update
```
For metric M (spread, slippage, latency, rejection, partial_fill):
  alpha = 2 / (ewma_span + 1)
  model.M = alpha * new_observation.M + (1 - alpha) * model.M

For impact regression (slippage vs size):
  Maintain running regression statistics
  slippage = intercept + coefficient * size_fraction
  Update using weighted least squares (EWMA weights)
```

### Observation Decay
```
For observations older than decay_start_days (60):
  weight = exp(-(age_days - decay_start_days) / decay_half_life_days)
  
Applied when computing EWMA and regression updates.
Effectively: recent observations dominate, old observations fade.
```

### Cost Estimate
```
get_cost_estimate(instrument, side, size_lots, timestamp):
1. Classify timestamp to TimeBucket
2. Look up CostModel for (instrument, bucket)
3. If model exists and n_observations >= 10:
   - slippage = slippage_bps + impact_bps * (size_lots * lot_value / adv_inr)
   - Return CostEstimate with confidence = CALIBRATED
4. Else:
   - Look up instrument class (nifty_futures, nifty_options_atm, etc.)
   - Return conservative fallback defaults with confidence = INSUFFICIENT_DATA
```

### Backtest Export
```
export_for_backtest():
For each (instrument, bucket) with sufficient data:
  Create CostSchedule:
    - time_varying_spread: map of bucket → calibrated spread
    - size_impact_regression: {coefficient, intercept} from impact model
    - base_slippage: overall slippage across buckets
    - expiry_day_multiplier: ratio of expiry-day costs to normal-day costs
```

### Fallback Hierarchy
```
When no calibration data exists:
1. Try: per-instrument model (aggregate across time buckets)
2. Try: instrument-class model (e.g., all NIFTY options pooled)
3. Fallback: conservative defaults from COST_DEFAULTS table

Transition automatically as observations accumulate:
  <10 obs per class → level 3 (defaults)
  10-50 obs per instrument → level 2 (instrument aggregate)
  50+ obs per instrument-bucket → level 1 (full calibrated model)
```

## Validation

### Cheap Validation Path (from architecture)
1. **Week 1**: Log all paper trade fills with quoted spread and fill price. Compute slippage.
2. **Week 2**: Compare hardcoded cost assumptions vs observed. If they differ by >50%, backtest results are suspect.
3. **Week 3**: Build time-bucket model. F-test slippage by bucket. If significant → model adds value.

### Statistical Validation
- After 200+ fills: F-test on slippage grouped by time bucket
  - If between-group variance > within-group: time bucketing justified
  - If not: collapse to single per-instrument model (still better than hardcoded)

## Acceptance Criteria

- [ ] Observations extracted from every fill (paper and live) with full price progression
- [ ] Time bucket classification correct for all 8 IST time windows
- [ ] UTC/aware timestamps are normalized to IST before bucket lookup
- [ ] EWMA updates spread, slippage, latency, rejection, partial fill correctly
- [ ] Rejected slippage outliers do not pollute stored history or future MAD windows
- [ ] Impact regression (slippage vs order size) computed via weighted least squares
- [ ] Decay model: observations >60 days old weighted by exp decay (half-life 20d)
- [ ] Conservative fallback defaults returned when <10 observations
- [ ] Cost estimate API returns correct confidence level (CALIBRATED vs INSUFFICIENT_DATA)
- [ ] Export produces valid CostSchedule for backtest engine consumption
- [ ] Fallback hierarchy transitions automatically as data accumulates
- [ ] Online cost calibration reduces live-vs-model slippage gap to <20% (12-month milestone)

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Online Cost Calibrator | 13.2 | Full calibrator design, time buckets, decay, defaults |
| Cost Stack | 3.2 | Indian market cost breakdown by instrument type |
| Execution Engine | 9 | Fill events that feed the calibrator |
| Session Structure | 3.3 | IST trading sessions defining time buckets |
| Expiry Dynamics | 3.4 | Why expiry day override is needed |
