<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Development Guide

## Setup

```bash
git clone https://github.com/akashstephen/Light.git
cd Light
uv sync --extra dev
```

## Code Quality Tools

### Ruff (Linter & Formatter)

```bash
# Lint
uv run ruff check src/ tests/

# Auto-fix
uv run ruff check --fix src/ tests/

# Format
uv run ruff format src/ tests/
```

**Configuration** (in `pyproject.toml`):
- Line length: 100 characters
- Target: Python 3.11
- Rules: E, W, F, I, N, UP, B, SIM, TCH, RUF

### Mypy (Type Checker)

```bash
uv run mypy src/
```

- **Strict mode** is enabled — all functions must have type annotations
- Use `TYPE_CHECKING` blocks for import-only types to avoid circular dependencies
- When pyarrow/pandas types don't match stubs exactly, use `# type: ignore[arg-type]`

## Code Conventions

### Imports

```python
from __future__ import annotations      # Always first

import copy                              # stdlib
from datetime import date, datetime
from typing import TYPE_CHECKING

import pandas as pd                      # third-party

from light.core.types import Side, Trade  # local

if TYPE_CHECKING:                        # type-check-only imports
    from light.core.protocols import DataStoreProtocol
```

### Type Annotations

Every function must have full type annotations (mypy strict):

```python
def compute_costs(self, trade: Trade) -> CostBreakdown:
    ...
```

### Shared Types

ALL shared dataclasses and enums live in `light.core.types`. Never define domain types locally in a module. Import from there:

```python
from light.core.types import (
    OHLCV, CostBreakdown, InstrumentType, Order, OrderStatus,
    OrderType, Position, Side, Signal, Trade, TradeRecord,
)
```

### Error Handling

Use the exception hierarchy in `light.core.errors`:

```python
from light.core.errors import (
    LightError,           # Base exception
    ConfigError,          # Bad configuration
    DataError,            # Data issues
    DataNotFoundError,    # Missing data (subclass of DataError)
    SymbolNotFoundError,  # Unknown symbol (subclass of DataError)
    BrokerError,          # Broker communication issues
    RiskLimitError,       # Risk check failures
    UnsupportedInstrumentError,  # Unknown instrument type
)
```

### Test Doubles

Use fake implementations, **never** `unittest.mock`:

```python
# Good
class FakeBroker:
    def __init__(self) -> None:
        self.orders: list[BrokerOrder] = []

    def place_order(self, order: BrokerOrder) -> BrokerOrder:
        order.status = OrderStatus.FILLED
        self.orders.append(order)
        return order

# Bad - don't do this
broker = Mock(spec=BrokerInterface)
broker.place_order.return_value = ...
```

### Comments

Only comment code that needs clarification. Do not add obvious comments:

```python
# Good — explains WHY
# GST applies to (brokerage + exchange fees), not to trade value
gst = (brokerage + exchange_fee) * gst_rate

# Bad — states the obvious
# Calculate the total
total = a + b
```

## Module Architecture

### Adding a New Module

1. Create the source file in the appropriate subpackage:
   ```
   src/light/{subpackage}/my_module.py
   ```

2. Use `from __future__ import annotations` and `TYPE_CHECKING` guards

3. Depend on protocols, not implementations:
   ```python
   from light.core.protocols import DataStoreProtocol

   class MyModule:
       def __init__(self, data_store: DataStoreProtocol) -> None:
           self._data_store = data_store
   ```

4. Create corresponding test file:
   ```
   tests/unit/test_my_module.py
   ```

5. Write fake implementations for all dependencies in the test file

6. Ensure all tests pass: `uv run pytest tests/unit/test_my_module.py -v`

7. Run full pipeline before committing:
   ```bash
   uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest tests/ -v --tb=short
   ```

### Protocol Boundaries

Module interactions are defined by protocols in `light.core.protocols`:

```
DataStoreProtocol      — Read market data
BrokerInterfaceProtocol — Place/cancel orders
StrategyProtocol       — Generate trading signals
CostEngineProtocol     — Compute transaction costs
```

When adding cross-module communication, define a new protocol rather than importing the concrete class.

## Git Workflow

### Commit Convention

```
feat(module): description          # New feature
fix(module): description           # Bug fix
docs: description                  # Documentation
test(module): description          # Test additions
refactor(module): description      # Code refactoring
```

### Pre-Commit Checklist

```bash
# 1. Lint
uv run ruff check src/ tests/

# 2. Type check
uv run mypy src/

# 3. Tests
uv run pytest tests/ -v --tb=short

# 4. Commit
git add -A
git commit -m "feat(module): description"
```

## Known Gotchas

1. **`TradeRecord.trade_date`** — Named `trade_date` (not `date`) because `date` shadows the built-in type

2. **PaperBroker mutates orders** — `ExecutionEngine` now clones broker orders with
   `replace(..., metadata=dict(...))`, and `OrderManager` returns defensive copies
   so caller or broker mutation cannot corrupt tracked state

3. **Parquet date types** — NSE dates come as strings; use `pd.to_datetime().dt.date` for conversion to `datetime.date`

4. **Ruff RUF002** — Unicode characters (like ×) in docstrings get flagged; use ASCII equivalents

5. **Float precision** — Use `pytest.approx()` in tests and epsilon guards (e.g., `if std > 1e-12`) in production code

6. **GST calculation** — GST (18%) applies to `(brokerage + exchange_fees)`, NOT to trade value. This is a regulatory requirement.

7. **STT asymmetry** — STT rates differ by trade side AND instrument type. Equity delivery charges STT on both buy and sell; futures/options charge only on sell.

8. **mypy `no-any-return`** — `dict[str, Any].get()` returns `Any`, which contaminates downstream expressions. Wrap in explicit `float()`, `bool()`, or `int()` casts to restore type narrowing.

9. **Registry pattern** — JSON files in `registry/` subdirectories use auto-incrementing numeric IDs (`1.json`, `2.json`, etc.). Never assume ID format; always read from disk.

10. **CI runs ruff on BOTH `src/` AND `tests/`** — Always check both locally before pushing. `TC003` (import from TYPE_CHECKING) applies to test files too.

## Options & Intraday Conventions

### Options Contract Identity

Options are identified by `(underlying, expiry, strike, right)` tuples. Always use the canonical `ContractSpec` from `light.core.types` rather than raw tuples:

```python
from light.core.types import ContractSpec

spec = ContractSpec(
    underlying="NIFTY",
    expiry=date(2026, 4, 10),
    strike=20200,
    right="CE",
)
```

### Greeks Aggregation

Portfolio-level Greeks must account for position sign (long = positive, short = negative) and contract multiplier:

```python
# Correct — signed aggregation
portfolio_delta = sum(
    pos.quantity * pos.multiplier * greeks.delta
    for pos, greeks in zip(positions, greeks_list)
)

# Wrong — ignores short positions
portfolio_delta = sum(g.delta for g in greeks_list)
```

### Near-Expiry NaN Handling

The Greeks engine returns `NaN` with explicit flags for near-expiry contracts. Never silently ignore these:

```python
from math import isnan

greeks = engine.compute(spec)
if greeks.nan_flags:
    logger.warning(f"NaN Greeks for {spec}: {greeks.nan_flags}")
    # Skip signal or use fallback logic
```

### Intraday Bar Boundaries

The intraday pipeline uses explicit session boundaries. Bars straddling a session boundary are split:

| Session | Start | End | Bars |
|---------|-------|-----|------|
| Pre-open | 9:00 | 9:14 | Optional |
| Normal | 9:15 | 15:30 | Primary |
| Post-close | 15:40 | 15:59 | Optional |

```python
from light.intraday.pipeline import SessionType

# Only generate signals during normal session
if pipeline.current_session() != SessionType.NORMAL:
    return []
```

### Digital Twin Replay

When using the digital twin for paper simulation, always seed with historical quotes before starting replay:

```python
twin = DigitalTwin(quote_history=df)
twin.seed_initial_quotes()  # Required before first stream() call
for event in twin.stream():
    ...
```

### Weekly Options Rollover

The intraday pipeline auto-detects the nearest weekly expiry. For strategies that hold across rollover, handle the transition explicitly:

```python
if pipeline.is_rollover_day():
    # Close old contract, open new contract
    old_contract = pipeline.current_contract("NIFTY")
    new_contract = pipeline.next_contract("NIFTY")
    signals = [
        Signal(symbol=old_contract, side=Side.SELL, quantity=pos_qty),
        Signal(symbol=new_contract, side=Side.BUY, quantity=pos_qty),
    ]
```

## Options & Intraday Gotchas

11. **Option expiry settlement** — The backtest engine handles expiry automatically if `expiry` is set in symbol metadata. Ensure `options_master.json` includes expiry dates.

12. **IV solver convergence** — The Newton-Raphson IV solver can fail for deep ITM/OTM options. The engine falls back to bounded bisection, but the result may be less precise. Log `convergence_method` if precision matters.

13. **Surface SVI constraints** — SVI parameters must satisfy `b >= 0` and `|rho| < 1`. Invalid fits are rejected and the raw IV grid is used as fallback.

14. **Zero-volume bar fills** — The digital twin explicitly rejects fills on zero-volume bars. This prevents phantom fills during market halts.

15. **Slippage in digital twin** — Slippage is volume-proportional. Large orders relative to market depth incur higher slippage. The model assumes linear impact; real markets may be convex.

16. **Cost calibrator warmup** — The EWMA cost calibrator needs ~30 observations per (instrument, time_bucket) before rates are reliable. Until then, fallback to static config rates.

17. **Greeks time convention** — All Greeks computations use calendar days, not trading days. Theta is per calendar day.

18. **IV surface forward rate** — The IV surface constructor needs a risk-free rate. Light uses the India 91-day T-bill yield. Update this periodically for live trading.

19. **Intraday stale quotes** — Quotes older than `max_stale_seconds` are flagged but not discarded. Strategies should check `quote.is_stale` before acting.

20. **Weekly expiry detection** — Nifty weekly options expire on Thursdays (or Wednesday if Thursday is a holiday). The pipeline uses `is_trading_day()` to handle holiday-adjusted expiries.
