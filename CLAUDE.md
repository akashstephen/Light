# Light — Claude Code Context

## What This Is
Quantitative research & deployment platform for Indian markets (NSE/BSE).
Built for a solo developer targeting daily-frequency equity and futures strategies via ICICI Breeze API.
All 33 modules across 6 phases are fully implemented with 859+ tests.

## Tech Stack
- Python 3.11+, uv for package management
- Parquet + DuckDB for data storage
- Custom event-driven backtest engine (not Backtrader/Zipline)
- breeze-connect for broker integration (wrapped behind BrokerInterfaceProtocol)
- Dash + Plotly + Bootstrap for dashboards, Telegram for alerts
- TOML config, pytest + hypothesis for testing, ruff + mypy (strict)

## Key Architecture Decisions
- ALL shared types live in `src/light/core/types.py` — never define cross-module dataclasses elsewhere
- ALL interfaces are Protocols in `src/light/core/protocols.py`
- Strategy code is mode-agnostic: same `on_data()` runs in backtest, paper, and live
- Orders fill on NEXT bar (no lookahead by construction)
- Portfolio accounting identity: `cash + positions = equity` (asserted every bar)
- Frozen dataclasses for all value types
- Config via `config/default.toml`, loaded with `light.core.config.load_config()`
- Registry pattern: JSON files in `registry/` subdirectories with auto-incrementing IDs
- Test doubles: FakeXxx classes, NEVER `unittest.mock`

## Commands
```bash
uv run pytest                          # Run all tests (859+)
uv run pytest tests/unit/              # Unit tests only
uv run ruff check src/ tests/          # Lint (MUST check both)
uv run mypy src/                       # Type check
uv run python -m light.dashboard.app   # Launch dashboard (port 8050)
```

## Project Structure
```
src/light/core/       — Shared types, protocols, config, errors, constants
src/light/data/       — M-01 (ingestion), M-02 (symbols), M-03 (universe)
src/light/costs/      — M-04 (cost engine), M-33 (online calibration)
src/light/backtest/   — M-05 (engine), M-06 (walk-forward)
src/light/research/   — M-07 (hypothesis), M-18 (strategy registry), M-19 (postmortem),
                        M-23 (feature store), M-30 (discovery), M-31 (genome search),
                        M-32 (cemetery)
src/light/execution/  — M-09-M-15 (broker, orders, positions, risk, engine),
                        M-16 (live ops)
src/light/portfolio/  — M-20 (multi-strategy), M-21 (exposure), M-22 (vol targeting),
                        M-24 (health scoring)
src/light/safety/     — M-12 (kill switch)
src/light/alerts/     — M-14 (telegram)
src/light/intraday/   — M-26 (intraday pipeline)
src/light/options/    — M-27 (greeks), M-28 (IV surface)
src/light/simulation/ — M-29 (digital twin)
src/light/dashboard/  — M-08, M-17 (Dash/Plotly, 6 pages)
src/light/observability/ — M-25 (metrics, logging, health)
src/light/strategies/ — User strategy implementations
```

## Key Documents
- `architecture.md` — Full 23K-line system design
- `roadmap.md` — 6-phase, 33-module roadmap with dependency graph
- `timeline.md` — Gantt chart and milestones
- `specs/` — 33 individual module specifications (01 through 33)
