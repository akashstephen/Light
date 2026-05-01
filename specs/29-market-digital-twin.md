<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Market Digital Twin

| Field | Value |
|-------|-------|
| **ID** | M-29 |
| **Phase** | 5 |
| **Priority** | P3 Enhancement |
| **Effort** | 3 weeks |
| **Architecture Refs** | Section 8 — Market Digital Twin |
| **Status** | `[ ]` Not Started |

## Purpose

High-fidelity simulator calibrated to NSE/BSE microstructure for stress-testing strategies against synthetic adverse scenarios: flash crashes, expiry-day gamma squeezes, liquidity withdrawal events, broker outages. Goes beyond historical replay to generate scenarios that haven't happened yet but could.

## Scope

### In Scope
- Historical intraday replay engine (replay bars with realistic fill model)
- Simple fill model: fill at bar close if price touched limit price
- Synthetic path generator: Monte Carlo with calibrated volatility and jump processes
- Scenario library: flash crash, liquidity drought, gap open, expiry-day squeeze
- Integration with backtest engine for stress-test runs
- Calibration from real market data (realized vol, jump frequency, spread patterns)
- Liquidity-aware replay semantics: touched limit orders only fill when bar
  participation implies a strictly positive executable quantity

### Out of Scope (Deferred)
- Full L2 order book simulation
- Agent-based market modeling
- Real-time twin running alongside live trading

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-26: Intraday Pipeline | Intraday data for replay and calibration | Hard |
| M-05: Backtest Engine | Simulation infrastructure | Hard |
| M-28: IV Surface Constructor | Realistic IV dynamics for options scenarios | Soft |

## Acceptance Criteria

- [ ] Historical replay engine works with intraday bars
- [ ] At least 3 synthetic scenarios implemented (flash crash, liquidity drought, gap open)
- [ ] Fill model accounts for spread and partial fills
- [ ] Zero-volume / zero-quantity touched limits never create phantom fills in replay results
- [ ] Strategies can be stress-tested against scenario library

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Market Digital Twin design | 8 | Full simulator architecture |
| Fill simulation | 8 | Order book simulator concept |
| Stress testing in validation | 11 | Adversarial condition testing |
