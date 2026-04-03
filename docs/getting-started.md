# Getting Started

## Prerequisites

- **Python 3.11+**
- **[uv](https://docs.astral.sh/uv/)** — Fast Python package manager
- **Git**

## Installation

```bash
# Clone the repository
git clone https://github.com/akashstephen/Light.git
cd Light

# Install dependencies (including broker, dashboard, alerts, and dev tools)
uv sync --extra broker --extra alerts --extra dashboard --extra dev

# Verify installation
uv run python -c "import light; print('Light installed successfully')"
```

## Quick Verification

Run the full test suite to confirm everything works:

```bash
# Lint
uv run ruff check src/ tests/

# Type check
uv run mypy src/

# Unit tests
uv run pytest tests/unit/ -v --tb=short

# All tests (including acceptance)
uv run pytest tests/ -v --tb=short
```

## Real-Data Workflow

For real Breeze-backed research, Light currently works best with a split setup:

1. **GCP VM** — Breeze-whitelisted collector that runs the repository checkout at
   `~/Light` and pulls raw plus canonical market data.
2. **Local iMac** — main git clone, research machine, and backtest environment.
3. **Sync bridge** — `scripts/sync_gcp_data.sh` copies canonical Parquet data and
   instrument masters back from the VM before local backtests.

The VM checkout can be a copied source tree rather than a git clone. The Breeze
wrapper scripts support either `uv run ...` or a repo-local `.venv/bin/python`
runtime on that collector machine.

## Your First Backtest

The shortest path to a real-data backtest is shown below. Each stage is a
separate module, which keeps failures localized and makes the bootstrap path
easier to debug.

```mermaid
flowchart LR
    Strategy["1. Define strategy<br/>src/light/strategies/my_momentum.py"] --> Symbols["2a. Bootstrap symbols<br/>light.data.icici_security_master"]
    Symbols --> History["2b. Bootstrap OHLCV<br/>light.data.bootstrap_ohlcv"]
    History --> Clean["Data inputs ready<br/>config/instruments + data/clean"]
    Clean --> Backtest["3. Run BacktestEngine"]
    Backtest --> Analysis["4. Analyze with ResearchDashboard"]
```

### 1. Define a Strategy

Create a file `src/light/strategies/my_momentum.py`:

```python
from __future__ import annotations

from typing import TYPE_CHECKING

from light.core.types import Side, Signal

if TYPE_CHECKING:
    import pandas as pd
    from datetime import date

class SimpleMomentum:
    """Buy if 20-day return > 0, sell otherwise."""

    def __init__(self) -> None:
        self.lookback = 20

    def on_data(
        self,
        symbol: str,
        current_date: date,
        history: pd.DataFrame,
    ) -> Signal | None:
        if len(history) < self.lookback:
            return None

        ret = history["close"].iloc[-1] / history["close"].iloc[-self.lookback] - 1

        if ret > 0.02:  # 2% threshold
            return Signal(
                symbol=symbol,
                side=Side.BUY,
                quantity=10,
                reason=f"momentum={ret:.2%}",
            )
        elif ret < -0.02:
            return Signal(
                symbol=symbol,
                side=Side.SELL,
                quantity=10,
                reason=f"momentum={ret:.2%}",
            )
        return None
```

### 2. Prepare Data

Bootstrap the symbol registry first:

```bash
uv run python -m light.data.icici_security_master \
  --master-file config/instruments/symbol_master.json
```

This downloads ICICI Direct's daily `SecurityMaster.zip` and generates a
minimal `config/instruments/symbol_master.json` by mapping `ExchangeCode` to
Light's NSE symbol, `ISINCode` to ISIN, and `CompanyName` to the display name.
If the file already exists, reruns preserve richer manual metadata such as
`sector`, `previous_symbols`, and unmatched historical entries.

For index options, bootstrap the listed-contract registry too:

```bash
uv run python -m light.data.icici_options_master \
  --master-file config/instruments/options_master.json \
  --underlying NIFTY
```

This reads `FONSEScripMaster.txt`, keeps index option rows (`OPTIDX`), uses
ICICI `ShortName` as Light's canonical underlying, and preserves historical
contracts already present in the local options master. Reruns stamp
`listing_status`, `first_seen_on`, and `last_seen_on`; contracts that disappear
from ICICI's live file are retained with `listing_status=preserved` instead of
being dropped.

A brand-new bootstrap only contains contracts that ICICI lists **today**. If
you want expired contracts to remain available for backtests, keep
`config/instruments/options_master.json` under version control and rerun the
bootstrap so new live contracts are merged in without dropping older entries.

Then bootstrap historical bhavcopies:

```bash
uv run python -m light.data.bootstrap_ohlcv \
  --start 2024-01-01 \
  --end 2024-12-31 \
  --data-dir data
```

The bootstrap command exits non-zero if any trading day fails to ingest or if the
post-ingestion QC checks fail, so it is safe to wire into automation.

If your real historical data must be pulled from a Breeze-whitelisted VM, use the
equity-only Breeze bootstrap there instead. It writes the same canonical
`data/clean/ohlcv/equity/{YYYY}.parquet` files that `DataStore` consumes locally.

```bash
uv run --extra broker python -m light.data.bootstrap_breeze_ohlcv \
  --all-symbols \
  --master-file config/instruments/symbol_master.json \
  --start 2024-01-01 \
  --end 2024-12-31 \
  --data-dir data
```

Credentials are loaded from `BREEZE_API_KEY`, `BREEZE_API_SECRET`, and
`BREEZE_SESSION_TOKEN` (preferred) or fallback `BREEZE_API_SESSION`, or
automatically from `~/.config/light/breeze.env` (preferred) and then
`/etc/light/breeze.env` when those files exist. `BREEZE_SESSION_TOKEN` should
be the `Success.session_token` value returned by the Breeze `customerdetails`
response. `BREEZE_API_SESSION` is the short-lived `API_Session` value from the
login redirect URL and is supported as a fallback exchange token when you do
not have the durable session token yet. Only one of those session fields is
required. To add credentials without pasting them into chat or committing them
to the repo, run:

```bash
scripts/setup_breeze_credentials.sh
```

This writes a local `0600`-permission env file that the Breeze job scripts pick
up automatically. Raw Breeze request/response payloads are archived under
`data/raw/breeze/ohlcv/equity/<symbol>/` for auditability before the cleaned
Parquet output is updated.

Before you rely on the VM for broker-connected collection or shadow execution,
run the new Phase 0 preflight and auth check:

```bash
scripts/phase0_preflight_check.sh
uv run --extra broker python -m light.execution auth-check --json
```

The full VM checklist lives in `docs/vm-deployment.md`, and the next rollout
step after preflight is documented in `docs/shadow-onboarding.md`.

For listed index options, use the options bootstrap against the contract master:

```bash
uv run --extra broker python -m light.data.bootstrap_breeze_options \
  --underlying NIFTY \
  --master-file config/instruments/options_master.json \
  --start 2026-04-01 \
  --end 2026-04-30 \
  --data-dir data
```

This archives raw responses under
`data/raw/breeze/options/<underlying_slug>/<expiry>/<contract>/` and writes
canonical per-expiry chain files under
`data/clean/options/{underlying_slug}/{YYYY}/{expiry}.parquet`.

For the first VM smoke run, start smaller so you validate auth, expiry
resolution, and storage layout before widening the history range:

```bash
scripts/run_breeze_options_job.sh \
  --underlying NIFTY \
  --master-file config/instruments/options_master.json \
  --expiry 2026-04-07 \
  --option-type CE \
  --strike 20200 \
  --limit 1 \
  --start 2026-04-02 \
  --end 2026-04-02 \
  --data-dir data \
  --skip-qc
```

After that succeeds, widen the date range and remove `--limit`.

For the historical backfill needed by local options backtests, use the higher
level Nifty wrapper on the Breeze-whitelisted VM:

```bash
scripts/run_nifty_options_backfill.sh
```

By default it:

- refreshes `config/instruments/options_master.json` from ICICI's daily security master,
- backfills up to 365 calendar days of history for the Nifty contracts already tracked in
  `options_master.json`, including preserved expiries,
- resumes from any existing Parquet coverage so interrupted runs can continue safely, and
- tolerates empty deep-OTM/untraded contracts so wide historical backfills do not stop early, and
- sleeps `0.75` seconds between API calls to stay under ICICI's published
  `100 API calls per minute` limit.

Override the historical window or narrow the run with environment variables when
needed:

```bash
LIGHT_NIFTY_BACKFILL_DAYS=90 \
LIGHT_NIFTY_EXPIRY_LOOKBACK_DAYS=60 \
LIGHT_NIFTY_UPCOMING_EXPIRIES=3 \
scripts/run_nifty_options_backfill.sh
```

`LIGHT_NIFTY_EXPIRY_LOOKBACK_DAYS` keeps routine archive-maintenance runs focused
on recent and future expiries while the canonical `options_master.json` still
preserves older expired contracts for research.

After the VM finishes collecting history, sync the canonical data artifacts back
to your local research machine before running backtests there:

```bash
scripts/sync_gcp_data.sh <instance> <zone> ~/Light .
```

The VM checkout can be a copied source tree rather than a git clone; the sync
script only needs the repository files and generated data under `~/Light`.

For a first real-data local validation run after sync, use:

```bash
scripts/run_nifty_options_validation.sh
```

That runner loads the nearest available local Nifty expiry, picks a liquid CE
vertical spread from the synced chain, and runs a next-bar call-spread
backtest. It is an **infrastructure validation** run for the local options path,
not a production alpha strategy.

That copies:

- `data/clean/`
- `data/raw/breeze/`
- `config/instruments/`

Place Parquet files in the expected directory structure:

```
data/clean/ohlcv/equity/2024.parquet
data/clean/ohlcv/equity/2025.parquet
data/clean/options/nifty/2025/2025-02-27.parquet
```

Each Parquet file should have columns: `symbol`, `date`, `open`, `high`, `low`, `close`, `volume`, `adjusted_close`.

At ingestion time, `adjusted_close` is stored as the raw close. Corporate-action-adjusted
views are derived later from `SymbolMaster` factor files (canonical path:
`data/clean/adjustment_factors/`) when you query through `DataStore` with adjustment
metadata configured.

You can also call the `DataIngester` API directly to download NSE bhavcopies:

```python
from light.data.ingester import DataIngester
from datetime import date

ingester = DataIngester("data")
results = ingester.ingest_date_range(date(2024, 1, 1), date(2024, 12, 31))
print(f"Ingested {len(results)} days")

# Run quality checks
qc = ingester.run_qc()
print(f"QC: {qc.checks_passed} passed, {qc.checks_failed} failed")
```

### 3. Run the Backtest

```python
from datetime import date
from light.core.config import load_config
from light.backtest.engine import BacktestEngine
from light.costs.engine import CostEngine
from light.data.store import DataStore

config = load_config("config/default.toml")
data_store = DataStore("data/clean")
cost_engine = CostEngine(config)

engine = BacktestEngine(
    data_store=data_store,
    cost_engine=cost_engine,
    initial_capital=5_000_000.0,  # ₹50 Lakhs
)

# Your strategy's on_data will be called for each bar
results = engine.run(
    symbols=["RELIANCE", "TCS", "INFY", "HDFCBANK"],
    start_date=date(2024, 1, 1),
    end_date=date(2024, 12, 31),
    strategy=SimpleMomentum(),
)

print(f"Final equity: ₹{results.final_equity:,.2f}")
print(f"Total return: {results.total_return:.2%}")
print(f"Sharpe ratio: {results.sharpe_ratio:.2f}")
print(f"Max drawdown: {results.max_drawdown:.2%}")
print(f"Total trades: {results.total_trades}")
print(f"Total costs: ₹{results.total_costs:,.2f}")
```

### 4. Analyze Results

```python
from light.dashboard.research import ResearchDashboard

dashboard = ResearchDashboard()
summary = dashboard.generate_summary(results)

# Rolling Sharpe ratio
sharpe_series = dashboard.rolling_sharpe(results.equity_curve, window=60)

# Monthly returns grid
monthly = dashboard.monthly_returns(results.equity_curve)
```

## Configuration

Light uses TOML configuration files. See [Configuration Reference](configuration.md) for all parameters.

Key settings in `config/default.toml`:

```toml
[platform]
mode = "backtest"       # "backtest" | "paper" | "live"
timezone = "Asia/Kolkata"

[backtest]
initial_capital = 5000000  # ₹50 Lakhs
fill_model = "next_bar_open"
default_slippage_bps = 5

[costs.equity_delivery]
brokerage_pct = 0.03
stt_sell_pct = 0.1
```

## Project Structure

```
Light/
├── src/light/         # All source code
│   ├── core/          # Shared types, protocols, config
│   ├── data/          # Data ingestion and storage
│   ├── costs/         # Transaction cost engine + online calibration
│   ├── backtest/      # Backtest engine + walk-forward
│   ├── research/      # Hypothesis, strategy registry, discovery, genome search
│   ├── execution/     # Order management, broker adapters, live ops
│   ├── portfolio/     # Multi-strategy, exposure, vol targeting
│   ├── intraday/      # Intraday pipeline + Nifty weekly options session helpers
│   ├── options/       # Greeks engine, IV surface
│   ├── simulation/    # Market digital twin
│   ├── dashboard/     # Dash/Plotly dashboard (6 pages)
│   ├── observability/ # Metrics, logging, health checks
│   └── ...            # See architecture-overview.md
├── tests/             # Test suite (1085+ tests)
├── config/            # TOML configuration
├── docs/              # Documentation (you are here)
└── specs/             # Module specifications (33)
```

## Next Steps

- Launch the **dashboard** to explore strategies and monitor trading:
  ```bash
  uv run python -m light.dashboard.app
  # → open http://localhost:8050
  ```
  The dashboard has 6 pages: Home, Research, Strategies, Trading, Risk, and System.

- Read the [Architecture Overview](architecture-overview.md) for system design
- Browse [Module Documentation](modules/) for detailed API references
- Check the [Testing Guide](testing.md) for writing and running tests
- Review [Configuration](configuration.md) for all tunable parameters
