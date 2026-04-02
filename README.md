# Light

A quantitative research and deployment platform for Indian equity and index-options markets (NSE/BSE/NFO).

[![CI](https://github.com/akashstephen/Light/actions/workflows/ci.yml/badge.svg)](https://github.com/akashstephen/Light/actions/workflows/ci.yml)

## What is Light?

Light is an end-to-end quant platform that takes a trading idea from hypothesis → backtest → paper trading → live execution on ICICI Breeze. It implements the complete Indian market cost stack (STT, GST, stamp duty, SEBI fees), supports contract-aware listed-options research flows, and enforces no-lookahead bias by construction.

**Key features:**
- **33 modules** across 6 phases — data, backtest, execution, portfolio, intraday/options, and autonomous research
- **Mode-agnostic strategies** — same `on_data()` runs in backtest, paper, and live
- **No lookahead by construction** — orders fill at next bar's open
- **Full Indian cost model** — STT by instrument/side, GST on fees only, stamp duty buy-only
- **Options & intraday** — listed-options masters, Breeze options collectors, contract-aware daily backtests, grouped multi-leg research sleeves, weekly-options intraday pipeline, Greeks, and IV surface tooling
- **Autonomous research** — hypothesis discovery, alpha genome search, strategy cemetery
- **Interactive dashboard** — Dash/Plotly UI with 6 pages (research, strategies, trading, risk, system)
- **1085+ tests** with strict mypy, ruff linting, and CI on every push

## Quick Start

```bash
# Install
git clone https://github.com/akashstephen/Light.git
cd Light
uv sync --extra broker --extra alerts --extra dashboard --extra dev

# Verify
uv run ruff check src/ tests/
uv run mypy src/
uv run pytest tests/ -v --tb=short

# Launch dashboard
uv run python -m light.dashboard.app
# → open http://localhost:8050
```

See [Getting Started](docs/getting-started.md) for a full tutorial including your first backtest.

## Real-Data Operating Model

- **Local git clone = source of truth** for code, commits, and pushes.
- **Breeze-whitelisted VM = source-only collector** running a copied `~/Light`
  checkout; GitHub auth is intentionally unnecessary there.
- **Canonical data syncs back locally** via `scripts/sync_gcp_data.sh` so
  research and backtests can run on the iMac against the same Parquet layouts
  the VM produced.
- **Historical Nifty options backfills** can be run on the VM with
  `scripts/run_nifty_options_backfill.sh`, which refreshes the ICICI options
  master and resumes interrupted historical pulls safely.

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  Observability: Metrics · Logging · Health Checks                │
├──────────────────────────────────────────────────────────────────┤
│  Research: Discovery Engine · Genome Search · Cemetery           │
├──────────────────────────────────────────────────────────────────┤
│  Portfolio: Multi-Strategy · Exposure · Vol Target · Health      │
├──────────────────────────────────────────────────────────────────┤
│  Intraday & Options: Pipeline · Greeks · IV Surface · Twin       │
├──────────────────────────────────────────────────────────────────┤
│  Execution: Engine · Orders · Positions · Risk · Live Ops        │
├──────────────────────────────────────────────────────────────────┤
│  Research: Backtest · Walk-Forward · Feature Store · Registry    │
├──────────────────────────────────────────────────────────────────┤
│  Data: Store · Ingester · Symbols · Universe · Costs             │
├──────────────────────────────────────────────────────────────────┤
│  Core: Types · Protocols · Config · Errors                       │
└──────────────────────────────────────────────────────────────────┘
```

## Modules (33 Total — All Implemented)

| Phase | Modules | Description |
|-------|---------|-------------|
| **1 — Foundation** | M-01 → M-08 | Data ingestion, backtest engine, walk-forward, hypothesis registry, research dashboard |
| **2 — Execution** | M-09 → M-15 | Breeze adapter, order manager, position tracker, kill switch, risk gateway, execution engine |
| **3 — Live Ops** | M-16 → M-19 | Live trading ops, execution dashboard, strategy registry, postmortem framework |
| **4 — Portfolio** | M-20 → M-25 | Multi-strategy portfolio, exposure monitor, volatility targeting, feature store, health scoring, observability |
| **5 — Intraday & Options** | M-26 → M-29 | Intraday pipeline, options Greeks engine, IV surface constructor, market digital twin |
| **6 — Research & Learning** | M-30 → M-33 | Hypothesis discovery engine, alpha genome search, strategy cemetery, online cost calibration |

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
| [Remediation Roadmap](docs/remediation-roadmap.md) | Ranked plan to close data, validation, execution, accounting, and consistency gaps |
| [Configuration](docs/configuration.md) | All TOML parameters |
| [Testing Guide](docs/testing.md) | Running and writing tests |
| [Development Guide](docs/development.md) | Code conventions, workflow |

## Tech Stack

| Component | Choice |
|-----------|--------|
| Language | Python 3.11+ |
| Data | Apache Parquet + DuckDB |
| Broker | ICICI Breeze API |
| Dashboard | Dash + Plotly + Bootstrap |
| Type Checking | mypy (strict) |
| Linting | ruff |
| Testing | pytest + hypothesis |
| CI | GitHub Actions |

## License

Private repository.
