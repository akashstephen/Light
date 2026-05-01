<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# ADR 0004: No Lookahead by Construction

## Status

Accepted

## Context

Lookahead bias is the most common and dangerous bug in backtesting: using information that would not have been available at decision time. Traditional frameworks rely on developer discipline ("don't use future data"), which is error-prone.

Options considered:
- **Developer discipline + code review** — Cheap, but unreliable
- **Lag all data by N bars** — Simple, but reduces signal power and doesn't catch all cases
- **Event-driven engine with explicit bar boundaries** — Orders on bar N fill on bar N+1; strategy only sees history up to bar N
- **Separate decision and execution timestamps** — More explicit, but complex to implement

## Decision

Use an **event-driven engine where orders placed on bar N fill at bar N+1's open**. The strategy receives only history up to and including bar N.

## Consequences

### Positive
- Impossible to access future prices by construction
- Fills are realistic (you can't trade at the close of the bar you decided on)
- Accounting identity (`cash + positions = equity`) can be asserted every bar
- Clear semantic model: decision → next bar execution

### Negative
- Strategies cannot react to intrabar movements
- One-bar delay means some high-frequency signals are unattainable
- Requires careful handling of splits, dividends, and corporate actions in the lag period

## Implementation

```python
# Inside BacktestEngine
for i, current_bar in enumerate(bars):
    # 1. Strategy decides based on history up to current_bar
    history = bars.iloc[: i + 1]
    signals = strategy.on_data(history, portfolio)

    # 2. Orders are recorded but NOT executed yet
    orders = [self._to_order(s) for s in signals]

    # 3. At next bar, orders fill at next_open
    if i + 1 < len(bars):
        next_bar = bars.iloc[i + 1]
        for order in orders:
            fill_price = next_bar["open"]
            portfolio.apply_fill(order, fill_price)
```

## References

- `src/light/backtest/engine.py` — `BacktestEngine._run_bar()`
- `tests/acceptance/test_first_backtest.py` — No-lookahead invariant tests
- `docs/modules/backtest-research.md`
