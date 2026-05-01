<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Volatility Targeting System

| Field | Value |
|-------|-------|
| **ID** | M-22 |
| **Phase** | 4 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 14.3 — Volatility Targeting System |
| **Status** | `[ ]` Not Started |

## Purpose

Automatically adjust position sizes to target 12% annualized portfolio volatility. Uses Yang-Zhang estimator (accounts for overnight gaps — critical in Indian markets). Includes intraday PnL circuit breakers.

## Scope

### In Scope
- Target 12% annualized vol
- Yang-Zhang volatility estimator (20-day lookback)
- Vol floor 8%, cap 80%
- Daily position size recalculation
- Circuit breakers: -3% intraday → reduce 50%, -5% → flatten

### Out of Scope (Deferred)
- Per-strategy vol targets (use uniform target initially)
- Regime-conditioned vol targets

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-20: Multi-Strategy Portfolio | Portfolio state for sizing | Hard |

## Acceptance Criteria

- [ ] Position sizes scale inversely with volatility
- [ ] Yang-Zhang estimator used (not simple close-to-close)
- [ ] Circuit breakers trigger at configured thresholds
- [ ] Target vol achieved within 2% over rolling 60-day window

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Volatility targeting | 14.3 | Full system design |
| Yang-Zhang estimator | 14.3 | Why it matters for Indian markets |
