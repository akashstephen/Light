<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# ADR 0003: Mode-Agnostic Strategies

## Status

Accepted

## Context

Strategies typically diverge across backtest, paper, and live modes:
- Backtest strategies access historical DataFrames
- Paper strategies call simulated broker APIs
- Live strategies handle real-time websockets and error recovery

This divergence means a strategy validated in backtest may not work in live, undermining the entire research pipeline.

Options considered:
- **Separate strategy classes per mode** — Clean separation, but code duplication and drift
- **Strategy base class with mode overrides** — Reduced duplication, but override points multiply
- **Single `on_data()` with injected dependencies** — One strategy class, same logic, different injected broker/data store
- **DSL / configuration-driven strategies** — Very flexible, but adds learning curve and indirection

## Decision

Use a **single `on_data()` method with dependency injection**. The strategy receives `history` and `portfolio` as value objects and returns `Signal` objects. All mode differences are handled by the caller (engine), not the strategy.

## Consequences

### Positive
- Same strategy code runs in backtest, paper, and live without modification
- Strategy author focuses on alpha logic, not infrastructure
- Backtest validation is credible for live deployment
- Easy to test: inject fake history and portfolio, assert returned signals

### Negative
- Strategy cannot access mode-specific features (e.g., websocket depth in live)
- Some live behaviors (market impact, slippage) must be simulated externally
- Requires disciplined engine design to keep `history`/`portfolio` interfaces stable

## Implementation

```python
class StrategyProtocol(Protocol):
    def on_data(
        self,
        history: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Signal]: ...
```

The `BacktestEngine`, `PaperBroker`, and `LiveOps` all call the same `on_data()` with appropriately constructed inputs.

## References

- `src/light/core/protocols.py` — `StrategyProtocol`
- `src/light/backtest/engine.py` — `BacktestEngine`
- `docs/architecture-overview.md` — Design principles
