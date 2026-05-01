<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Intraday & Options Modules

Modules M-26 through M-29 handle weekly-options intraday research, real-time Greeks computation, implied-volatility surface construction, and market simulation via a digital twin.

---

## Table of Contents

- [Intraday Pipeline (`light.intraday.pipeline`)](#intraday-pipeline)
- [Options Greeks Engine (`light.options.greeks`)](#options-greeks-engine)
- [IV Surface Constructor (`light.options.iv_surface`)](#iv-surface-constructor)
- [Market Digital Twin (`light.simulation.digital_twin`)](#market-digital-twin)

---

## Intraday Pipeline

**Module:** `light.intraday.pipeline`
**Spec:** [M-26 — Intraday Pipeline](../specs/26-intraday-pipeline.md)

Bar aggregation and session tracking for NSE weekly options. Collapses tick-level or quote-level data into OHLCV bars per contract, tracks session boundaries (pre-open, normal, post-close), and handles contract rollover across weekly expiries.

### Key Capabilities

| Feature | Description |
|---------|-------------|
| Bar aggregation | Tick → 1-min / 5-min / 15-min OHLCV bars |
| Session tracking | Pre-open (9:00), normal (9:15–15:30), post-close (15:40) |
| Contract rollover | Auto-detects nearest weekly expiry and rolls tracked contract |
| Stale quote detection | Flags quotes older than configurable threshold |

### Usage

```python
from light.intraday.pipeline import IntradayPipeline

pipeline = IntradayPipeline(
    bar_interval_seconds=300,  # 5-minute bars
    max_stale_seconds=60,
)
pipeline.ingest_quote(symbol="NIFTY", expiry="2026-04-10", strike=20200, right="CE", quote=quote)
bar = pipeline.latest_bar("NIFTY", "2026-04-10", 20200, "CE")
```

### Data Layout

```
data/intraday/
  {symbol}/
    {expiry}/
      {strike}_{right}.parquet   # Time-indexed OHLCV bars
```

---

## Options Greeks Engine

**Module:** `light.options.greeks`
**Spec:** [M-27 — Options Greeks Engine](../specs/27-options-greeks-engine.md)

Black-Scholes Greeks calculator with IV solver, near-expiry NaN-safe handling, and portfolio-level aggregation. Supports both individual contract Greeks and grouped multi-leg position Greeks.

### Supported Greeks

| Greek | Formula | Use Case |
|-------|---------|----------|
| Delta | ∂V/∂S | Directional exposure |
| Gamma | ∂²V/∂S² | Convexity / rebalancing frequency |
| Theta | ∂V/∂t | Time decay |
| Vega | ∂V/∂σ | Volatility sensitivity |
| Rho | ∂V/∂r | Rate sensitivity (small in Indian context) |

### Key Capabilities

- **IV solver** — Newton-Raphson with bounded bisection fallback
- **Near-expiry safety** — Returns NaN with explicit flags instead of blowing up
- **Portfolio aggregation** — Signed Greeks across grouped multi-leg positions
- **Rate handling** — Uses India 91-day T-bill proxy

### Usage

```python
from light.options.greeks import GreeksEngine, ContractSpec

engine = GreeksEngine()
greeks = engine.compute(
    ContractSpec(
        underlying="NIFTY",
        strike=20200,
        expiry=date(2026, 4, 10),
        right="CE",
        spot=20150.0,
        premium=125.5,
    )
)
print(greeks.delta)   # 0.47
print(greeks.theta)   # -12.3
```

---

## IV Surface Constructor

**Module:** `light.options.iv_surface`
**Spec:** [M-28 — IV Surface Constructor](../specs/28-iv-surface-constructor.md)

Builds implied-volatility surfaces from listed-options chains. Supports SVI parameterization, forward-aware normalization, and true 25-delta skew computation.

### Surface Types

| Surface | Description |
|---------|-------------|
| Raw IV | Strike × expiry grid of market IVs |
| SVI fit | Stochastic-volatility-inspired parametric fit per expiry |
| Forward-normalized | Moneyness (K/F) instead of raw strike |
| 25-delta skew | IV(25Δ put) − IV(25Δ call) per expiry |

### Usage

```python
from light.options.iv_surface import IVSurfaceConstructor

constructor = IVSurfaceConstructor()
surface = constructor.build(
    chain=chain_df,           # DataFrame with strike, expiry, right, premium
    underlying_spot=20150.0,
    risk_free_rate=0.065,
)

# Access fitted SVI parameters for nearest expiry
svi = surface.svi_fit(nearest_expiry)
print(svi.a, svi.b, svi.rho, svi.m, svi.sigma)
```

---

## Market Digital Twin

**Module:** `light.simulation.digital_twin`
**Spec:** [M-29 — Market Digital Twin](../specs/29-market-digital-twin.md)

Replay-driven market simulator for paper and shadow modes. Replays historical quote sequences with realistic latency, slippage, and fill probability. Used to validate strategies against realistic market microstructure before live deployment.

### Key Capabilities

- **Quote replay** — Replays stored historical quote sequences tick-by-tick
- **Latency injection** — Adds realistic network and broker latency
- **Slippage model** — Volume-aware slippage based on order size vs market depth
- **Zero-volume guard** — No phantom fills on zero-volume bars
- **Cost accounting** — Full Indian cost stack applied to simulated fills

### Usage

```python
from light.simulation.digital_twin import DigitalTwin

twin = DigitalTwin(
    quote_history=quote_df,
    latency_ms_mean=180,
    latency_ms_std=45,
)

# Run strategy against replayed market
for event in twin.stream():
    strategy.on_data(event)
    if strategy.signals:
        fill = twin.simulate_fill(strategy.signals[0])
        if fill:
            portfolio.apply_fill(fill)
```

---

## Cross-Module Data Flow

```mermaid
flowchart LR
    Breeze["Breeze Live Quotes"] --> Pipeline["IntradayPipeline"]
    Pipeline --> Bars["5-min Bars"]
    Bars --> Greeks["GreeksEngine"]
    Bars --> Surface["IVSurfaceConstructor"]
    Greeks --> Portfolio["Portfolio Greeks Aggregation"]
    Surface --> Research["IV Skew Signals"]
    Twin["DigitalTwin"] --> Paper["Paper Backtests"]
```

---

## Test Coverage

| Test File | Tests | Key Validations |
|-----------|:-----:|-----------------|
| `test_intraday_pipeline.py` | 44 | Bar aggregation, session tracking, weekly-options contract awareness |
| `test_options_greeks.py` | 50 | Black-Scholes, IV solver, near-expiry NaN safety, portfolio aggregation |
| `test_iv_surface.py` | 29 | Surface construction, SVI constraints, forward normalization, 25-delta skew |
| `test_digital_twin.py` | 37 | Replay accuracy, zero-volume guards, latency injection, cost accounting |
