<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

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
- **1157+ tests** with strict mypy, ruff linting, and CI on every push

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

- **Local git clone = source of truth** for code, public-data pulls, research,
  and backtests.
- **GCP VM = static-IP egress gateway** for ICICI/Breeze traffic, with an
  optional copied `~/Light` checkout kept only as a fallback path.
- **Broker/Breeze commands can run locally** once WireGuard is up and
  `scripts/verify_static_ip_egress.sh` confirms that the VM's public IP is in
  use.
- **The local broker path is now proven** for preflight, `auth-check`, targeted
  equity and options smoke runs, and an after-hours `shadow-observe` dry run.
- **`scripts/sync_gcp_data.sh` remains available as a fallback**, not the
  default operating model, for cases where a VM-side run was still required.
- **Historical Nifty options backfills** can run locally over the tunnel; the
  existing VM wrapper remains the rollback path if the egress tunnel is not yet
  proven.

## Important rollout notes

- **Use the bootstrap WireGuard profile first on macOS.** The first full-tunnel
  bring-up can steal the default route before the peer is proven and make the
  Mac look "offline". `scripts/render_wireguard_client_config.sh --bootstrap`
  now creates a short `wg-quick`-safe bootstrap profile for that first step.
- **A successful WireGuard handshake is not enough.** The VM gateway also needs
  `UDP/51820` allowed in both GCP and the VM host firewall, plus TCP MSS
  clamping on forwarded SYN packets. Without that MSS clamp, broker auth can
  look partially healthy while larger quote responses stall or reset.
- **Prefer a local `BREEZE_SESSION_TOKEN` for tunnelled broker runs.**
  `BREEZE_API_SESSION` is still supported, but the durable session token is the
  safer steady-state credential for unattended local broker commands.
- **The remaining meaningful Phase 0 gap is market-hours local quote evidence.**
  The next live proof should be a persisted market-hours
  `scripts/run_shadow_quote_observation.sh` run from the iMac through the VM
  tunnel.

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
| [Intraday & Options](docs/modules/intraday-options.md) | Weekly-options pipeline, Greeks, IV surface, digital twin |
| [Research & Learning](docs/modules/research-learning.md) | Hypothesis discovery, genome search, cemetery, cost calibration |
| [Remediation Roadmap](docs/remediation-roadmap.md) | Ranked plan to close data, validation, execution, accounting, and consistency gaps |
| [Known Issues](docs/known-issues.md) | Register of known defects and gaps, with evidence and links to their GitHub issues |
| [Quant Math Remediation Plan](docs/planning/quant-math-remediation-plan.md) | Batches, design specs, reference values, and measured test migrations for the quant-math fixes |
| [FAQ](docs/faq.md) | Common questions |
| [Troubleshooting](docs/troubleshooting.md) | Debugging guide |
| [Configuration](docs/configuration.md) | All TOML parameters |
| [Testing Guide](docs/testing.md) | Running and writing tests |
| [Operational Runbook](docs/operational-runbook.md) | Daily operations, broker checks, kill-switch procedures |
| [VM Deployment](docs/vm-deployment.md) | GCP VM setup, WireGuard tunnel, static-IP egress |
| [Shadow Onboarding](docs/shadow-onboarding.md) | Shadow quote observation and paper trading rollout |
| [Local-First Steps](docs/local-first-step-by-step.md) | Step-by-step local development setup |
| [Math Hardening](docs/math-hardening.md) | Defensive numerics, epsilon guards, edge-case handling |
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

## Architecture Decision Records

Key design decisions are documented in `docs/adr/`:

| ADR | Decision |
|-----|----------|
| [ADR-0001](docs/adr/0001-parquet-duckdb-data-stack.md) | Parquet + DuckDB zero-ops data stack |
| [ADR-0002](docs/adr/0002-protocol-based-architecture.md) | Protocol-based module boundaries |
| [ADR-0003](docs/adr/0003-mode-agnostic-strategies.md) | Mode-agnostic strategies |
| [ADR-0004](docs/adr/0004-no-lookahead-by-construction.md) | No lookahead by construction |
| [ADR-0005](docs/adr/0005-fake-not-mock-testing.md) | Fake implementations, never unittest.mock |

## Changelog

See [CHANGELOG.md](docs/project/CHANGELOG.md) for release history.

## License

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) for details.
