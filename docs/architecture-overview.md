<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Architecture Overview

Light is a quantitative research and deployment platform for Indian equity and
index-options markets (NSE/BSE/NFO), targeting the ICICI Breeze API for live
execution and static-IP broker egress through a lightweight GCP VM.

## Design Principles

1. **Mode-Agnostic Strategies** — The same `on_data()` method runs identically in backtest, paper trading, and live trading. No mode-specific code in strategy logic.
2. **No Lookahead by Construction** — Orders placed on bar N fill at bar N+1's open. The engine enforces this; strategies cannot circumvent it.
3. **Accounting Identity** — `cash + Σ(position × price) = equity` is asserted every bar in backtest and every reconciliation cycle in live.
4. **Protocol-Based Boundaries** — All module interactions happen through `typing.Protocol` interfaces defined in `light.core.protocols`. Modules depend on protocols, not implementations.
5. **Zero-Ops Data Stack** — Parquet files + in-process DuckDB. No database servers to manage.

## Deployment Model

- **Local research machine** keeps the canonical git clone and remains the source
  of truth for commits, reviews, public-data pulls, and backtests.
- **GCP static-IP VM** runs WireGuard and preserves the whitelisted IP for
  ICICI/Breeze traffic. A copied `~/Light` checkout can remain there as a
  rollback path, but it is no longer the default compute host.
- **Broker-connected commands execute locally** and egress through the VM over
  WireGuard, while public historical ingestion remains local and untunneled.
- **`scripts/sync_gcp_data.sh` is fallback-only** for cases where a VM-side run
  was still required.

## Operational Notes

- The VM gateway is not just "WireGuard up". Correct operation also depends on
  GCP `UDP/51820`, the VM host firewall allow rule, and TCP MSS clamping on the
  forwarded path.
- The local broker runtime should prefer a durable `BREEZE_SESSION_TOKEN`
  whenever possible. `BREEZE_API_SESSION` remains useful for interactive
  re-authentication, but the session token is the safer local steady state.
- On macOS, the first tunnel bring-up should use the bootstrap profile before
  the full-tunnel profile is enabled.

## System Layers

The platform is layered so data bootstrap, research, execution, and monitoring can
evolve independently while still sharing a common type/protocol foundation.

```mermaid
flowchart TB
    Core["Layer 0 · Core<br/>Types · Protocols · Config · Errors · Constants"]
    Data["Layer 1 · Data Foundation<br/>DataStore · DataIngester · SymbolMaster · UniverseManager · CostEngine"]
    Research["Layer 2 · Research Engine<br/>BacktestEngine · WalkForward · HypothesisRegistry · StrategyRegistry · FeatureStore · PostmortemRegistry"]
    Execution["Layer 3 · Execution<br/>ExecutionEngine · OrderManager · PositionTracker · RiskGateway · PaperBroker · BreezeAdapter · LiveOps"]
    Dashboards["Layer 4 · Dashboards<br/>ResearchDashboard · ExecutionDashboard"]
    Portfolio["Layer 5 · Portfolio Management<br/>MultiStrategyPortfolio · HealthScorer · ExposureMonitor · VolatilityTargeter"]
    Observability["Layer 6 · Observability<br/>MetricsCollector · StructuredLogger · HealthChecker"]

    Core --> Data --> Research --> Execution --> Portfolio
    Research --> Dashboards
    Execution --> Dashboards
    Portfolio --> Dashboards
    Execution -. metrics and logs .-> Observability
    Portfolio -. health and risk events .-> Observability
    Dashboards -. runtime telemetry .-> Observability
```

## Data Flow

### Backtest Mode

```mermaid
flowchart LR
    Bhavcopy["NSE bhavcopy bootstrap"] --> Ingester["DataIngester"]
    Ingester --> Parquet["Parquet files"]
    Parquet --> Store["DataStore"]
    Store --> Engine["BacktestEngine"]
    Engine -->|history + portfolio snapshot| Strategy["Strategy.on_data()"]
    Strategy -->|signals| Engine
    Engine --> Cost["CostEngine"]
    Cost --> Engine
    Engine --> Metrics["Portfolio accounting + metrics"]
```

### Paper Trading Mode

```mermaid
flowchart LR
    Replay["DataStore / replay feed"] --> Strategy["Strategy.on_data()"]
    Strategy -->|signals| Risk["RiskGateway"]
    Risk --> Order["OrderManager"]
    Order --> Broker["PaperBroker"]
    Broker --> Position["PositionTracker"]
    Position --> Alerts["AlertDispatcher / Telegram"]
```

### Live Trading Mode

```mermaid
flowchart LR
    Breeze["Breeze WebSocket / broker state"] --> Strategy["Strategy.on_data()"]
    Strategy -->|signals| Risk["RiskGateway"]
    Risk --> Kill["Kill-switch / safety checks"]
    Kill --> Order["OrderManager"]
    Order --> Adapter["BreezeAdapter"]
    Adapter --> Recon["Reconciliation"]
    Adapter --> Position["PositionTracker"]
    Recon --> Position
    Position --> Exposure["ExposureMonitor"]
    Exposure --> Alerts["AlertDispatcher / Telegram"]
```

## Key Modules (33 Total)

| ID | Module | Layer | Purpose |
|----|--------|-------|---------|
| M-01 | Data Ingestion | 1 | NSE bhavcopy download → Parquet |
| M-02 | Symbol Master | 1 | ISIN-based identity, corporate actions |
| M-03 | Universe Manager | 1 | Point-in-time index membership |
| M-04 | Cost Engine | 1 | Full Indian cost stack (STT, GST, stamp duty) |
| M-05 | Backtest Engine | 2 | Event-driven daily simulation |
| M-06 | Walk-Forward | 2 | Anchored expanding window validation |
| M-07 | Hypothesis Registry | 2 | Research hypothesis lifecycle |
| M-08 | Research Dashboard | 4 | Equity curves, rolling Sharpe |
| M-09 | Breeze Adapter | 3 | ICICI Breeze API wrapper |
| M-10 | Order Manager | 3 | Order state machine + audit log |
| M-11 | Position Tracker | 3 | Weighted-avg cost, reconciliation |
| M-12 | Kill Switch | 3 | Emergency position flatten |
| M-13 | Risk Gateway | 3 | Pre-trade exposure/drawdown checks |
| M-14 | Telegram Alerting | 3 | Alert dispatch to Telegram |
| M-15 | Execution Engine | 3 | Signal → risk → order → fill pipeline |
| M-16 | Live Trading Ops | 3 | GTT, stale quotes, fill calibration |
| M-17 | Execution Dashboard | 4 | Positions, PnL, risk summary |
| M-18 | Strategy Registry | 2 | Strategy versioning + metadata |
| M-19 | Postmortem | 2 | Trade analysis framework |
| M-20 | Multi-Strategy | 5 | Parallel strategy orchestration |
| M-21 | Exposure Monitor | 5 | Gross/net/sector exposure tracking |
| M-22 | Volatility Targeting | 5 | Realized vol position scaling |
| M-23 | Feature Store | 2 | Versioned Parquet feature caching |
| M-24 | Health Scoring | 5 | Composite 0–100 system health |
| M-25 | Observability | 6 | Metrics, structured logging, health checks |
| M-26 | Intraday Pipeline | 2 | Sub-daily bar aggregation, session management |
| M-27 | Options Greeks | 1 | Black-Scholes, delta/gamma/theta/vega, IV solver |
| M-28 | IV Surface | 1 | Strike × expiry surface, smile interpolation |
| M-29 | Digital Twin | 2 | Market microstructure simulator |
| M-30 | Hypothesis Discovery | 2 | Autonomous hypothesis generation, 7 generators |
| M-31 | Alpha Genome Search | 2 | Evolutionary strategy search, 6-gene genomes |
| M-32 | Strategy Cemetery | 2 | Dead strategy archive, resurrection scanning |
| M-33 | Online Cost Calibration | 1 | EWMA cost models from live fills |

## Indian Market Cost Model

A critical domain-specific feature. The cost engine implements the complete regulatory cost stack:

| Component | Rule |
|-----------|------|
| **STT** | Rate varies by instrument type AND trade side |
| **GST (18%)** | Applied to (brokerage + exchange fees), NOT trade value |
| **Stamp Duty** | Buy-side only |
| **SEBI Fee** | 0.0001% on all trades |
| **Exchange Fee** | Varies by instrument type |
| **Brokerage** | Configurable per instrument |

## Technology Stack

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Language | Python 3.11+ | Type hints, pattern matching |
| Data Format | Apache Parquet | Columnar, compressed, fast reads |
| Query Engine | DuckDB (in-process) | Zero-ops, SQL on Parquet |
| Broker API | ICICI Breeze | Indian market access |
| Type Checking | mypy (strict) | Catch bugs at compile time |
| Linting | ruff | Fast, comprehensive |
| Testing | pytest + hypothesis | Property-based testing |
| CI | GitHub Actions | Automated on every push |
| Alerts | Telegram Bot API | Real-time notifications |
| Dashboard | Dash + Plotly | Interactive web UI (port 8050) |

## Directory Structure

```
Light/
├── src/light/
│   ├── core/          # Types, protocols, config, errors, constants
│   ├── data/          # DataStore, ingester, symbol master, universe
│   ├── costs/         # CostEngine, OnlineCostCalibrator
│   ├── backtest/      # BacktestEngine, walk-forward validation
│   ├── research/      # Hypothesis, strategy, feature store, postmortem,
│   │                  # discovery engine, genome search, cemetery
│   ├── execution/     # Engine, orders, positions, broker adapters, live ops
│   ├── portfolio/     # Multi-strategy, exposure, vol targeting, health
│   ├── safety/        # Kill switch, circuit breaker
│   ├── alerts/        # Telegram client + dispatcher
│   ├── intraday/      # Intraday pipeline, session management, weekly options
│   ├── options/       # Greeks engine, IV surface constructor
│   ├── simulation/    # Market digital twin
│   ├── dashboard/     # Dash/Plotly UI (6 pages)
│   ├── observability/ # Metrics, logging, health checks
│   └── strategies/    # User strategy implementations
├── tests/
│   ├── unit/          # 1000+ unit tests across 40+ test files
│   └── acceptance/    # Gate 2 & Gate 3 invariant tests
├── config/            # TOML configuration files
├── specs/             # 33 module specifications
├── registry/          # JSON registries (hypotheses, strategies, etc.)
└── docs/              # This documentation
```

## Further Reading

- [API Reference](api-reference.md) — Core types, protocols, and shared interfaces
- [Data Layer](modules/data-layer.md) — DataStore, ingester, symbol master, costs
- [Backtest & Research](modules/backtest-research.md) — Backtest engine, walk-forward, registries
- [Execution](modules/execution.md) — Order management, broker adapters, live ops
- [Portfolio & Safety](modules/portfolio-safety-observability.md) — Multi-strategy, risk, observability
- [Configuration](configuration.md) — All config parameters explained
- [Testing Guide](testing.md) — How to run and write tests
- [Getting Started](getting-started.md) — Setup and first backtest tutorial
