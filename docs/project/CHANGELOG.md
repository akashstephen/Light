<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Changelog

All notable changes to Light are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Comprehensive Apache-2.0 licensing with per-file SPDX headers across 222 files
- `NOTICE` file with third-party attributions
- `CONTRIBUTING.md` with DCO terms
- `CHANGELOG.md`
- `SECURITY.md`
- `CODE_OF_CONDUCT.md`
- Missing module category documentation:
  - `docs/modules/intraday-options.md`
  - `docs/modules/research-learning.md`
  - `docs/modules/observability.md`
- Architecture Decision Records (ADRs) in `docs/adr/`
- FAQ and troubleshooting guides
- `docs/known-issues.md`: known-issues register (KI-001 to KI-023) from the
  2026-12-10 quant-math audit, filed as GitHub issues #1 to #23 with tracking
  issue #24
- `docs/planning/quant-math-remediation-plan.md`: implementation plan,
  reference values, and measured test migrations for those fixes

### Changed
- `docs/math-hardening.md` §B5 is marked superseded. Its deflated Sharpe
  formula mixes annualized and per-period units (KI-001).

## [0.1.0] — 2026-04-03

### Added — Phase 6: Research & Learning (M-30 → M-33)
- **M-30 — Hypothesis Discovery Engine** (`light.research.discovery`)
  - Combinatorial signal generators, DSR-aware priority ranking, durable trial ledger
  - 46 tests
- **M-31 — Alpha Genome Search** (`light.research.genome_search`)
  - Evolutionary search with crossover, mutation, quarantine, resurrection
  - 46 tests
- **M-32 — Strategy Cemetery** (`light.research.cemetery`)
  - Burial, failure mining, deduplication, resurrection scans
  - 22 tests
- **M-33 — Online Cost Calibration** (`light.costs.calibrator`)
  - EWMA models, IST time buckets, robust outlier rejection
  - 24 tests

### Added — Phase 5: Intraday & Options (M-26 → M-29)
- **M-26 — Intraday Pipeline** (`light.intraday.pipeline`)
  - Bar aggregation, session tracking, weekly-options contract awareness
  - 44 tests
- **M-27 — Options Greeks Engine** (`light.options.greeks`)
  - Black-Scholes, IV solver, near-expiry NaN safety, portfolio aggregation
  - 50 tests
- **M-28 — IV Surface Constructor** (`light.options.iv_surface`)
  - Surface construction, SVI parameterization, forward normalization, 25-delta skew
  - 29 tests
- **M-29 — Market Digital Twin** (`light.simulation.digital_twin`)
  - Quote replay, latency injection, slippage, zero-volume guards
  - 37 tests

### Added — Phase 4: Portfolio (M-20 → M-25)
- **M-20 — Multi-Strategy Portfolio** (`light.portfolio.multi_strategy`)
  - Capital allocation, grouped option sleeves, signed Greeks aggregation
  - 27 tests
- **M-21 — Exposure Monitor** (`light.portfolio.exposure_monitor`)
  - Gross/net/sector tracking
  - 19 tests
- **M-22 — Volatility Targeting** (`light.portfolio.volatility_targeting`)
  - Realized vol scaling
  - 20 tests
- **M-23 — Feature Store** (`light.research.feature_store`)
  - Versioned caching, point-in-time compute, leakage prevention
  - 21 tests
- **M-24 — Strategy Health Scoring** (`light.portfolio.health_scoring`)
  - Composite scoring, float precision handling
  - 17 tests
- **M-25 — Observability** (`light.observability.metrics`, `light.observability.audit`)
  - Metrics collector, structured JSONL audit log
  - 31 tests

### Added — Phase 3: Live Ops (M-16 → M-19)
- **M-16 — Live Trading Ops** (`light.execution.live_ops`)
  - GTT lifecycle, stale quotes, durable session recovery, paper-to-live gate
  - 57 tests
- **M-17 — Execution Dashboard** (`light.dashboard.execution`)
  - Positions, PnL, risk summary
  - 12 tests
- **M-18 — Strategy Registry** (`light.research.strategy_registry`)
  - Strategy lifecycle, durable promotion evidence
  - 14 tests
- **M-19 — Postmortem Framework** (`light.research.postmortem`)
  - Trade analysis, metrics
  - 16 tests

### Added — Phase 2: Execution (M-09 → M-15)
- **M-09 — Breeze Adapter** (`light.execution.breeze_adapter`)
  - Rate limiter, durable session/auth fallback, quote-driven paper fills
  - 33 tests
- **M-10 — Order Manager** (`light.execution.order_manager`)
  - State machine, idempotency, defensive-copy isolation
  - 32 tests
- **M-11 — Position Tracker** (`light.execution.position_tracker`)
  - Weighted-avg cost, grouped fill identity, flatten-all recovery
  - 36 tests
- **M-12 — Kill Switch** (`light.safety.kill_switch`, `light.kill` CLI)
  - Emergency flatten, override-code flow, durable audit
  - 26 tests
- **M-13 — Risk Gateway** (`light.execution.risk_gateway`)
  - Pre-trade checks, block list, quote-backed validation, option guardrails
  - 40 tests
- **M-14 — Telegram Alerting** (`light.alerts.telegram`)
  - Alert dispatch, formatting
  - 19 tests
- **M-15 — Execution Engine** (`light.execution.engine`)
  - Signal→fill pipeline, durable audit, grouped fill recovery
  - 33 tests

### Added — Phase 1: Foundation (M-01 → M-08)
- **M-01 — Data Ingestion** (`light.data.ingester`)
  - Bhavcopy parsing, options schema, QC, dedup
  - 35 tests
- **M-02 — Symbol Master** (`light.data.symbol_master`, `light.data.icici_security_master`)
  - ISIN lookup, corporate actions, ICICI bootstrap
  - 26 tests
- **M-03 — Universe Manager** (`light.data.universe_manager`)
  - Point-in-time membership, change log replay
  - 24 tests
- **M-04 — Cost Engine** (`light.costs.engine`)
  - Full Indian cost stack (STT, GST, stamp duty, SEBI fees)
  - 18 tests
- **M-05 — Backtest Engine** (`light.backtest.engine`)
  - No-lookahead, contract-aware options fills, expiry settlement
  - 30 tests
- **M-06 — Walk-Forward Validation** (`light.backtest.walk_forward`)
  - Explicit fit/evaluate, embargoed windows, bootstrap CIs
  - 20 tests
- **M-07 — Hypothesis Registry** (`light.research.registry`)
  - Hypothesis lifecycle, persistence
  - 16 tests
- **M-08 — Research Dashboard** (`light.dashboard.research`)
  - Rolling Sharpe, equity curves, monthly grid
  - 12 tests

### Infrastructure
- Custom event-driven backtest engine (not Backtrader/Zipline)
- Parquet + DuckDB zero-ops data stack
- Protocol-based module boundaries (`typing.Protocol`)
- Strict mypy + ruff CI pipeline
- GitHub Actions CI on every push
- 1157 total tests across 54 test modules

[0.1.0]: https://github.com/akashstephen/Light/releases/tag/v0.1.0
