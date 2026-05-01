<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# ADR 0005: Fake Implementations, Never unittest.mock

## Status

Accepted

## Context

Testing cross-module interactions requires test doubles. Python's standard approach is `unittest.mock`, but mocks have well-known drawbacks:
- They don't catch interface drift (method renamed, signature changed)
- They make tests harder to read (behavior scattered across `return_value` assignments)
- They can silently pass even when the real implementation would fail

Options considered:
- **unittest.mock** — Standard library, ubiquitous
- **pytest-mock** — Slightly nicer syntax, same underlying issues
- **Fake implementations** — Real classes implementing the same protocol
- **Recording fakes + contract tests** — Fakes plus explicit verification against real implementation

## Decision

Use **fake implementations** (test doubles) for all dependencies. Never use `unittest.mock`.

## Consequences

### Positive
- Fake classes are real Python code with real method signatures
- mypy catches interface drift between fake and protocol
- Tests read like production code
- Fakes can accumulate state and provide introspection helpers
- Can be reused across multiple test files

### Negative
- More lines of code than mocks
- Fakes can have their own bugs
- Need to keep fakes in sync with protocol evolution

## Implementation

```python
# Good — fake implementing BrokerInterfaceProtocol
class FakeBroker:
    def __init__(self) -> None:
        self.orders: list[BrokerOrder] = []

    def place_order(self, order: Order) -> BrokerOrder:
        broker_order = BrokerOrder(
            order_id=f"FAKE-{len(self.orders)}",
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=order.price,
            status=OrderStatus.FILLED,
        )
        self.orders.append(broker_order)
        return broker_order

    def get_quote(self, symbol: str) -> Quote:
        return Quote(symbol=symbol, bid=99.0, ask=101.0, last=100.0)

# Bad — don't do this
broker = Mock(spec=BrokerInterfaceProtocol)
broker.place_order.return_value = BrokerOrder(...)
```

## References

- `docs/development.md` — Test Doubles section
- `tests/unit/test_execution_engine.py` — `FakeBroker` usage
- `tests/unit/test_backtest_engine.py` — `FakeDataStore` usage
