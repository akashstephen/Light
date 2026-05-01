<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Backtest Engine (Daily)

| Field | Value |
|-------|-------|
| **ID** | M-05 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path (convergence point) |
| **Effort** | 2-3 weeks |
| **Architecture Refs** | Section 9 — Backtest Engine |
| **Status** | `[ ]` Not Started |

## Purpose

Event-driven daily bar backtesting engine. The core simulation loop where hypotheses become numbers. Handles portfolio accounting, cost application, slippage, lot sizes, and PnL decomposition. Must enforce no-lookahead-bias by construction — strategies see data up to the current bar, orders fill on the NEXT bar.

## Scope

### In Scope
- Event-driven daily bar loop with portfolio state
- Strategy protocol (on_data → list of orders)
- Portfolio accounting: positions, cash, PnL, exposure
- Integration with M-04 Cost Engine (full Indian cost stack)
- Slippage model: fixed bps per instrument type (configurable)
- Lot size enforcement for F&O instruments
- Basic margin tracking (SPAN approximation)
- PnL decomposition: gross, net, cost breakdown by component
- Performance metrics: Sharpe, CAGR, max DD, Calmar, profit factor, win rate, avg trade, trade count, turnover
- Trade ledger (every trade logged with timestamp, signal, cost)
- Equity curve, monthly returns output

### Out of Scope (Deferred)
- Intraday bars (Phase 5, M-26)
- Options pricing/expiry handling (Phase 5, M-27)
- Partial fills (Phase 3+)
- Multi-strategy portfolio simulation (Phase 4, M-20)
- Dynamic margin calculation
- Order type simulation beyond market orders

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-01: Data Ingestion | Cleaned OHLCV data | Hard |
| M-02: Symbol Master | Adjusted prices, symbol identity | Hard |
| M-03: Universe Manager | Tradeable universe per date | Hard |
| M-04: Cost Engine | Cost per trade | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-06: Walk-Forward | Runs backtests in rolling windows | Hard |
| M-08: Dashboard Research | Backtest results to visualize | Soft |
| M-20: Multi-Strategy Portfolio | Extends to portfolio-level sim | Hard |
| M-26: Intraday Pipeline | Extends to intraday bars | Hard |

## Interface

### Public API

```python
from typing import Protocol

@dataclass(frozen=True)
class Order:
    symbol: str
    side: str          # "BUY" or "SELL"
    quantity: int
    order_type: str    # "MARKET" (Phase 1 only)
    reason: str        # "ENTRY", "EXIT", "REBALANCE"

class Strategy(Protocol):
    def on_data(self, date: date, data: pd.DataFrame,
                portfolio: PortfolioState) -> list[Order]:
        """Called once per bar. Returns orders to execute on NEXT bar."""
        ...

@dataclass(frozen=True)
class BacktestConfig:
    start_date: date
    end_date: date
    initial_capital: float
    slippage_bps: float       # e.g., 10.0 for 10 bps
    cost_multiplier: float    # 1.0 = actual costs, 1.5 = 50% higher
    universe: str             # "nifty50", "nifty200"

@dataclass(frozen=True)
class BacktestResult:
    equity_curve: pd.Series          # date → portfolio value
    trades: list[dict]               # trade ledger
    metrics: dict                    # Sharpe, CAGR, max_dd, etc.
    monthly_returns: pd.DataFrame    # year × month grid
    pnl_decomposition: dict          # gross, net, cost components
    config: BacktestConfig           # for reproducibility

class BacktestEngine:
    def run(self, strategy: Strategy, config: BacktestConfig) -> BacktestResult:
        """Run a full backtest. Returns immutable result object."""
```

## Key Design Decisions

1. **Next-bar execution**: Strategy sees data up to bar T, orders fill at bar T+1 open + slippage. This is enforced in the engine, not strategy code. No lookahead possible by construction.
2. **Immutable portfolio state**: Each bar produces a new PortfolioState snapshot. No mutation. Strategy receives a frozen view.
3. **Custom engine, not a framework**: ~2000 lines of Python. No Backtrader/Zipline — they don't handle Indian costs correctly. Custom is the only serious option.
4. **PnL decomposition is mandatory**: Every backtest must separately report gross PnL, each cost component (STT, brokerage, GST, stamp duty, exchange fees), and net PnL. If costs eat the edge, you need to see exactly where.
5. **Trade ledger**: Every trade logged with: date, symbol, side, quantity, price, slippage, each cost component, signal that generated it.
6. **Performance target**: 10 years × 200 stocks in < 30 seconds. Use vectorized pandas/numpy, profile early.

## Acceptance Criteria

- [ ] Buy-and-hold-Nifty strategy matches Nifty total returns within 2%
- [ ] Signal date is ALWAYS before trade date (no lookahead — hand-verify for 10 trades)
- [ ] Cost breakdown matches M-04 manual calculation for sample trades
- [ ] Lot size enforcement prevents fractional F&O positions
- [ ] PnL decomposition: gross - costs = net (invariant)
- [ ] Cash + position value = portfolio value (invariant, every bar)
- [ ] Metrics: Sharpe, CAGR, max DD, profit factor all computed correctly
- [ ] Trade ledger captures every trade with full cost breakdown
- [ ] 10 years × 200 stocks completes in < 60 seconds
- [ ] Equity curve + monthly returns + trade list output works

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Lookahead bias in signal computation | HIGH | Engine enforces: strategy sees only data up to current bar. Orders fill next bar. Verify by hand for 10 trades. |
| Engine too slow for iteration | MEDIUM | Use vectorized ops (pandas/numpy), not row-by-row. Profile early. Limit universe to Nifty 50 until optimized. |
| Scope creep (add options, intraday) | HIGH | Phase 1 is daily bars + market orders ONLY. Defer everything else. |
| Off-by-one errors in date alignment | HIGH | Write explicit unit tests for signal date vs trade date alignment. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Full backtest design | 9 | Event loop, modules, invariants |
| Strategy interface | 9.4 | Strategy protocol contract |
| Portfolio accounting | 9.5 | Position, cash, PnL tracking |
| Cost engine integration | 9.6 | Fee/tax application |
| Fill engine | 9.7 | Slippage, fill model |
| Forbidden shortcuts | 9.13 | What must never be skipped |
