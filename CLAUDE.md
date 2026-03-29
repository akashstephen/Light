# Light — Claude Code Context

## What This Is
Quantitative research & deployment platform for Indian markets (NSE/BSE).
Built for a solo developer targeting daily-frequency equity and futures strategies via ICICI Breeze API.

## Tech Stack
- Python 3.11+, uv for package management
- Parquet + DuckDB for data storage
- Custom event-driven backtest engine (not Backtrader/Zipline)
- breeze-connect for broker integration (wrapped behind BrokerInterfaceProtocol)
- Streamlit for dashboards, Telegram for alerts
- TOML config, pytest + hypothesis for testing, ruff + mypy (strict)

## Key Architecture Decisions
- ALL shared types live in `src/light/core/types.py` — never define cross-module dataclasses elsewhere
- ALL interfaces are Protocols in `src/light/core/protocols.py`
- Strategy code is mode-agnostic: same `on_data()` runs in backtest, paper, and live
- Orders fill on NEXT bar (no lookahead by construction)
- Portfolio accounting identity: `cash + positions = equity` (asserted every bar)
- Frozen dataclasses for all value types
- Config via `config/default.toml`, loaded with `light.core.config.load_config()`

## Commands
```bash
uv run pytest                          # Run all tests
uv run pytest tests/unit/              # Unit tests only
uv run ruff check src/ tests/          # Lint
uv run mypy src/                       # Type check
```

## Project Structure
```
src/light/core/     — Shared types, protocols, config, errors, constants
src/light/data/     — M-01 (ingestion), M-02 (symbols), M-03 (universe)
src/light/costs/    — M-04 (cost engine)
src/light/backtest/ — M-05 (engine), M-06 (walk-forward)
src/light/research/ — M-07 (hypothesis registry)
src/light/execution/— M-09-M-15 (broker, orders, positions, risk, engine)
src/light/safety/   — M-12 (kill switch)
src/light/alerts/   — M-14 (telegram)
src/light/dashboard/— M-08, M-17 (streamlit)
src/light/strategies/— User strategies
```

## Key Documents
- `architecture.md` — Full 23K-line system design
- `roadmap.md` — 6-phase, 33-module roadmap with dependency graph
- `timeline.md` — Gantt chart and milestones
- `specs/` — 29 individual module specifications
