<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Options Greeks Engine

| Field | Value |
|-------|-------|
| **ID** | M-27 |
| **Phase** | 5 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 3.6 — Options Cost Stack, Section 4.4 — Options Strategies |
| **Status** | `[ ]` Not Started |

## Purpose

Compute options Greeks (delta, gamma, theta, vega, rho) for the full Nifty options chain. Supports options strategy backtesting, portfolio Greeks aggregation, and gamma exposure estimation for expiry-day structural trades.

## Scope

### In Scope
- Black-Scholes-Merton Greeks computation (vectorized via NumPy)
- Implied volatility solver (Newton-Raphson, vectorized)
- Greeks for full options chain: all strikes, multiple expiries
- Aggregate portfolio Greeks (position-weighted)
- Gamma exposure (GEX) estimation from OI data
- Performance target: <2 seconds for 10,000 contracts per day
- Near-expiry portfolio handling: undefined gamma/theta/vega legs do not poison
  mixed portfolios, but remain explicitly unknown when every active leg is
  inside the near-expiry unreliability band

### Out of Scope (Deferred)
- Exotic options pricing
- Local volatility or stochastic volatility models
- Real-time Greeks streaming (use batch computation initially)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-01: Data Ingestion | Options chain data (strikes, OI, prices) | Hard |
| M-04: Cost Engine | Options-specific cost computation | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-28: IV Surface Constructor | Per-strike implied volatilities | Hard |

## Acceptance Criteria

- [ ] Greeks computed for full Nifty options chain
- [ ] IV solver converges for >99% of liquid contracts
- [ ] Performance: <2 seconds for 10,000 contracts (NumPy/Numba)
- [ ] Portfolio aggregate Greeks computed correctly
- [ ] Portfolio aggregate Greeks remain usable when only a subset of legs is in
  the near-expiry NaN regime

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Options cost stack | 3.6 | STT impact on options strategies |
| Options strategy families | 4.4 | What requires Greeks computation |
| Performance considerations | 9.11 | IV computation benchmarks and fallbacks |
