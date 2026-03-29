# Light

A quantitative research and deployment platform for Indian equity markets (NSE/BSE).

[![CI](https://github.com/akashstephen/Light/actions/workflows/ci.yml/badge.svg)](https://github.com/akashstephen/Light/actions/workflows/ci.yml)

## What is Light?

Light is an end-to-end quant platform that takes a trading idea from hypothesis → backtest → paper trading → live execution on ICICI Breeze. It implements the complete Indian market cost stack (STT, GST, stamp duty, SEBI fees) and enforces no-lookahead bias by construction.

**Key features:**
- **33 modules** covering data ingestion, backtesting, execution, risk management, and observability
- **Mode-agnostic strategies** — same `on_data()` runs in backtest, paper, and live
- **No lookahead by construction** — orders fill at next bar's open
- **Full Indian cost model** — STT by instrument/side, GST on fees only, stamp duty buy-only
- **596+ tests** with strict mypy, ruff linting, and CI on every push

## Quick Start

```bash
# Install
git clone https://github.com/akashstephen/Light.git
cd Light
uv sync --extra dev

# Verify
uv run ruff check src/ tests/
uv run mypy src/
uv run pytest tests/ -v --tb=short
```

See [Getting Started](docs/getting-started.md) for a full tutorial including your first backtest.

## Architecture

```
┌──────────────────────────────────────────────────────┐
│  Observability: Metrics · Logging · Health Checks    │
├──────────────────────────────────────────────────────┤
│  Portfolio: Multi-Strategy · Exposure · Vol Target   │
├──────────────────────────────────────────────────────┤
│  Execution: Engine · Orders · Positions · Risk       │
├──────────────────────────────────────────────────────┤
│  Research: Backtest · Walk-Forward · Feature Store   │
├──────────────────────────────────────────────────────┤
│  Data: Store · Ingester · Symbols · Universe · Costs │
├──────────────────────────────────────────────────────┤
│  Core: Types · Protocols · Config · Errors           │
└──────────────────────────────────────────────────────┘
```

## Documentation

| Document | Description |
|----------|-------------|
| [Architecture Overview](docs/architecture-overview.md) | System design, layers, data flow |
| [Getting Started](docs/getting-started.md) | Setup, first backtest tutorial |
| [API Reference](docs/api-reference.md) | Core types, protocols, config |
| [Data Layer](docs/modules/data-layer.md) | DataStore, ingester, costs |
| [Backtest & Research](docs/modules/backtest-research.md) | Backtest engine, walk-forward |
| [Execution](docs/modules/execution.md) | Orders, positions, broker adapters |
| [Portfolio & Safety](docs/modules/portfolio-safety-observability.md) | Multi-strategy, risk, observability |
| [Configuration](docs/configuration.md) | All TOML parameters |
| [Testing Guide](docs/testing.md) | Running and writing tests |
| [Development Guide](docs/development.md) | Code conventions, workflow |

## Tech Stack

| Component | Choice |
|-----------|--------|
| Language | Python 3.11+ |
| Data | Apache Parquet + DuckDB |
| Broker | ICICI Breeze API |
| Type Checking | mypy (strict) |
| Linting | ruff |
| Testing | pytest + hypothesis |
| CI | GitHub Actions |

## License

Private repository.
