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
