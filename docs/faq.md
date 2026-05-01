<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Frequently Asked Questions

## General

### What is Light?

Light is a quantitative research and deployment platform for Indian equity and index-options markets. It takes a trading idea from hypothesis → backtest → paper trading → live execution on ICICI Breeze.

### Who is Light for?

Solo quantitative developers and small research teams targeting Indian markets (NSE/BSE/NFO) with daily-frequency strategies.

### Is Light production-ready?

All 33 modules are implemented and 1157+ tests pass. However, live trading requires careful Phase 0 rollout (see `docs/shadow-onboarding.md`). The remediation roadmap (`docs/remediation-roadmap.md`) tracks known gaps before real capital deployment.

## Setup

### Do I need a GCP VM?

Not for research and backtests. The VM is only needed for broker-connected live execution because ICICI Breeze requires a static whitelisted IP. Historical data ingestion and backtests run fine locally without the VM.

### What Python version do I need?

Python 3.11 or newer. The project uses modern typing features (e.g., `str | None`).

### Why `uv` instead of `pip`?

`uv` is significantly faster for dependency resolution and virtual environment management. It also produces reproducible lock files (`uv.lock`).

### Can I use `pip` instead of `uv`?

Yes, but you'll need to manually manage dependencies from `pyproject.toml`. The documented workflows all use `uv`.

## Data

### Where does market data come from?

- **Equity OHLCV**: NSE bhavcopy archives (free, historical)
- **Options chains**: ICICI Breeze historical API (requires credentials)
- **Security master**: ICICI Direct SecurityMaster.zip

### How much historical data is available?

NSE bhavcopy archives go back to the early 2000s. Breeze API historical data availability depends on your ICICI Direct subscription tier.

### Is data stored in a database?

No database server is required. Light uses Apache Parquet files for storage and DuckDB for in-process analytical queries. This is the "zero-ops data stack."

### How do I bootstrap data for the first time?

```bash
# 1. Bootstrap security master
uv run python -m light.data.icici_security_master

# 2. Bootstrap OHLCV history
uv run python -m light.data.bootstrap_ohlcv --start 2020-01-01 --end 2026-03-31

# 3. Build point-in-time universes
uv run python -m light.data.universe_manager --rebuild
```

See `docs/getting-started.md` for the full workflow.

## Backtesting

### Does Light support intraday backtests?

Daily-frequency backtests are fully supported. Intraday backtests using the digital twin (`light.simulation.digital_twin`) are available for replay-driven simulation.

### How does Light prevent lookahead bias?

By construction: orders placed on bar N fill at bar N+1's open. The engine enforces this; strategies cannot access future prices.

### What cost model does Light use?

The full Indian market cost stack:
- STT (varies by instrument and side)
- GST (18% on fees only, not trade value)
- Stamp duty (buy-only)
- SEBI fees
- Brokerage (configurable)
- Transaction charges

See `light.costs.engine` and `docs/modules/data-layer.md`.

### Can I short sell equities?

Short selling is not supported for equity delivery. Short positions are supported for futures and options strategies.

## Live Trading

### How do I connect to ICICI Breeze?

```bash
# 1. Set up credentials
scripts/setup_breeze_credentials.sh

# 2. Verify connectivity
uv run --extra broker python -m light.execution auth-check --json
```

### What is the shadow observation phase?

Before paper or live trading, Light requires a market-hours shadow quote observation session. This proves that live quotes can be fetched reliably through the WireGuard tunnel. See `docs/shadow-onboarding.md`.

### What happens if the kill switch triggers?

All open orders are cancelled and positions are flattened. The system enters a halted state until manually deactivated with today's override code.

### Can I run live trading without the VM?

No. ICICI Breeze requires a static whitelisted IP, which the GCP VM provides. Local machines typically have dynamic IPs.

## Development

### Why are there no `unittest.mock` usages?

Light uses fake implementations (test doubles) instead of mocks. This catches interface drift at test time and makes tests more readable. See `docs/development.md`.

### Why `from __future__ import annotations`?

This enables postponed evaluation of annotations, which allows forward references without string quoting and improves import organization with `TYPE_CHECKING` blocks.

### Where do I define new types?

ALL shared dataclasses and enums must live in `light.core.types`. Never define cross-module types locally.

### How do I add a new module?

1. Create source file in appropriate subpackage
2. Use `from __future__ import annotations` and `TYPE_CHECKING`
3. Depend on protocols, not implementations
4. Create test file with fake dependencies
5. Run full pipeline: `uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest tests/`

See `docs/development.md` for details.

## Troubleshooting

### `mypy` fails with `no-any-return`

`dict[str, Any].get()` returns `Any`. Wrap in explicit casts:
```python
value = float(data.get("price", 0.0))  # explicit cast
```

### Ruff flags Unicode characters in docstrings

Use ASCII equivalents. For example, use `x` instead of `×`.

### Parquet dates are `pd.Timestamp` instead of `datetime.date`

Convert explicitly:
```python
dates = pd.to_datetime(df["date"]).dt.date
```

### WireGuard tunnel works but broker auth hangs

Check TCP MSS clamping on the VM gateway. Without it, larger quote responses stall.

### Tests fail with float precision issues

Use `pytest.approx`:
```python
assert actual == pytest.approx(expected, rel=1e-6)
```

For more issues, see `docs/troubleshooting.md`.
