<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Implied Volatility Surface Constructor

| Field | Value |
|-------|-------|
| **ID** | M-28 |
| **Phase** | 5 |
| **Priority** | P2 Parallel |
| **Effort** | 2 weeks |
| **Architecture Refs** | Section 4.4.3 — Options Surface Dislocations |
| **Status** | `[ ]` Not Started |

## Purpose

Construct and store implied volatility surfaces (strike × expiry → IV) for Nifty options. Enables skew and term structure analysis, surface dislocation detection, and relative-value options strategies. Surfaces stored historically for backtesting skew-based strategies.

## Scope

### In Scope
- IV surface construction from per-strike IVs (parametric fit: SABR or SVI)
- Key metrics: ATM IV, 25-delta skew, term structure slope, smile curvature
- Daily surface snapshots stored in feature store
- Historical surface database (minimum 3 years for backtesting)
- Surface dislocation detection (residuals from fitted surface)
- Forward-aware strike normalization when a forward price or carry inputs are
  available
- 25-delta skew computed from delta-implied strikes, not a fixed log-moneyness shortcut

### Out of Scope (Deferred)
- Real-time surface updates (intraday)
- Volatility surface forecasting models
- Cross-asset volatility correlation analysis

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-27: Options Greeks Engine | Per-strike implied volatilities | Hard |
| M-26: Intraday Pipeline | Intraday options chain snapshots (for higher resolution) | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-29: Market Digital Twin | Realistic IV surface for simulation | Soft |

## Acceptance Criteria

- [ ] IV surface fitted for Nifty options chain (all active expiries)
- [ ] Key metrics extracted: ATM IV, skew, term structure
- [ ] Surface construction accepts forward-aware strike references without
  shifting the ATM anchor
- [ ] 25-delta skew reflects true 25-delta strikes rather than a fixed ±0.1
  log-moneyness proxy
- [ ] Historical surfaces stored and queryable by date
- [ ] Surface dislocation residuals computed

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Skew trade hypotheses | 4.4.3 | Surface dislocation strategy family |
| IV computation fallbacks | 9.11 | Performance and pre-computation strategies |
| Feature store integration | 7 | Surface snapshots as features |
