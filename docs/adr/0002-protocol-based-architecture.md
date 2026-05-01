<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# ADR 0002: Protocol-Based Module Boundaries

## Status

Accepted

## Context

Light has 33 modules across 6 phases. Without explicit interfaces, modules would become tightly coupled, making testing, refactoring, and incremental development difficult.

Options considered:
- **Abstract Base Classes (ABC)** — Pythonic, but forces inheritance, brittle with complex hierarchies
- **Direct imports** — Simplest, but creates tight coupling
- **Dependency injection containers** — Powerful, but adds framework complexity
- **typing.Protocol** — Structural subtyping, no inheritance required, zero runtime overhead

## Decision

Use **Python `typing.Protocol`** for all cross-module boundaries.

## Consequences

### Positive
- Modules depend on interfaces, not implementations
- Easy to swap implementations (e.g., BreezeAdapter → PaperBroker)
- Fake implementations for testing require no inheritance
- mypy enforces protocol compliance at type-check time
- No runtime framework or decorator magic

### Negative
- Protocols cannot carry default implementations (unlike ABCs)
- Structural subtyping can be surprising (any class with right methods matches)
- Cannot use `isinstance(x, Protocol)` reliably at runtime

## Implementation

All protocols live in `light.core.protocols`:

```python
from typing import Protocol

class BrokerInterfaceProtocol(Protocol):
    def connect(self, credentials: dict[str, str]) -> bool: ...
    def place_order(self, order: Order) -> BrokerOrder: ...
    def cancel_order(self, order_id: str) -> bool: ...
    def get_quote(self, symbol: str) -> Quote: ...
```

Concrete implementations:
- `BreezeAdapter` → `BrokerInterfaceProtocol`
- `PaperBroker` → `BrokerInterfaceProtocol`
- `FakeBroker` (tests) → `BrokerInterfaceProtocol`

## References

- `src/light/core/protocols.py`
- `docs/development.md` — Protocol boundaries section
