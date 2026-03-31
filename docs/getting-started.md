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

# Install dependencies (including dev tools)
uv sync --extra dev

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

Then bootstrap historical bhavcopies:

```bash
uv run python -m light.data.bootstrap_ohlcv \
  --start 2024-01-01 \
  --end 2024-12-31 \
  --data-dir data
```

The bootstrap command exits non-zero if any trading day fails to ingest or if the
post-ingestion QC checks fail, so it is safe to wire into automation.

Place Parquet files in the expected directory structure:

```
data/clean/ohlcv/equity/2024.parquet
data/clean/ohlcv/equity/2025.parquet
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
│   ├── intraday/      # Intraday pipeline
│   ├── options/       # Greeks engine, IV surface
│   ├── simulation/    # Market digital twin
│   ├── dashboard/     # Dash/Plotly dashboard (6 pages)
│   ├── observability/ # Metrics, logging, health checks
│   └── ...            # See architecture-overview.md
├── tests/             # Test suite (859+ tests)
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
