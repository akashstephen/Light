<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Cost Engine

| Field | Value |
|-------|-------|
| **ID** | M-04 |
| **Phase** | 1 |
| **Priority** | P2 Parallel (independent) |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 3.2 — Indian Market Cost Stack; Section 9.6 — Cost Engine |
| **Status** | `[ ]` Not Started |

## Purpose

Compute exact all-in transaction costs for any Indian market trade. Covers STT, brokerage, GST, stamp duty, exchange fees, and SEBI turnover fee. The #2 engineering priority — a wrong cost model gives false confidence, which is worse than no cost model.

## Scope

### In Scope
- Full Indian cost stack for: equity delivery, equity intraday, futures, options
- Configurable per broker via TOML (ICICI Direct hardcoded first)
- Cost multiplier for sensitivity analysis (1x, 1.5x, 2x)
- Validation against actual ICICI contract notes

### Out of Scope (Deferred)
- Dynamic spread/slippage modeling (M-33 handles this in Phase 6)
- Margin interest costs
- Short-selling borrow costs

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | Independent module | — |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-05: Backtest Engine | Cost per trade | Hard |
| M-13: Risk Gateway | Pre-trade cost estimate | Soft |
| M-33: Online Cost Calibration | Base model to calibrate | Hard |

### Can Build In Parallel With
- Everything (zero dependencies)

## Interface

### Public API

```python
@dataclass(frozen=True)
class Trade:
    symbol: str
    side: str            # "BUY" or "SELL"
    quantity: int
    price: float
    instrument_type: str # "equity_delivery", "equity_intraday", "futures", "options"
    broker: str          # "icici" (default)

@dataclass(frozen=True)
class CostBreakdown:
    brokerage: float
    stt: float
    gst: float
    stamp_duty: float
    exchange_txn_fee: float
    sebi_fee: float
    total: float

class CostEngine:
    def compute_costs(self, trade: Trade) -> CostBreakdown:
        """Compute all-in costs for a single trade."""

    def compute_round_trip(self, symbol: str, quantity: int, buy_price: float,
                           sell_price: float, instrument_type: str) -> CostBreakdown:
        """Compute costs for a complete round trip."""
```

### Current ICICI Direct Rates

```
STT:
  equity_delivery:  0.1% on both buy and sell
  equity_intraday:  0.025% on sell side only
  futures:          0.0125% on sell side only
  options:          0.0625% of premium on sell side only

Brokerage (ICICI):  0.05% or INR 20/order (whichever applicable)
GST:                18% on (brokerage + exchange transaction charges)
Stamp Duty:         ~0.015% on buy side (varies by state)
Exchange Txn Fee:   ~0.00345% (NSE)
SEBI Turnover Fee:  0.0001%
```

## Key Design Decisions

1. **All rates externalized in TOML config** — never hardcoded in computation logic. Config file at `config/costs/icici_equity.toml`, `icici_futures.toml`, `icici_options.toml`.
2. **Cost multiplier parameter** — for sensitivity analysis. Run backtests at 1x, 1.5x, 2x costs to see how sensitive edge is to cost assumptions.
3. **Validate against actual contract notes** — compute costs for 5 real trades, compare against ICICI contract note line items. Must match within 0.1%.
4. **STT rates differ by instrument type AND side** — this is a common source of error. Options STT is only on sell-side and on premium, not notional.

## Acceptance Criteria

- [ ] Cost computation matches manual calculation within 0.1% for 5 sample trades
- [ ] All instrument types covered: equity delivery, equity intraday, futures, options
- [ ] STT correctly applied per side (buy/sell) per instrument type
- [ ] GST computed on (brokerage + exchange fees), not on trade value
- [ ] Config file supports switching between ICICI and generic rates
- [ ] Cost multiplier parameter works (1x, 1.5x, 2x)
- [ ] Round-trip cost computation correct

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Fee rates change without notice | MEDIUM | Externalize all rates in TOML. Validate quarterly against broker tariff page. |
| STT computation for options is tricky | MEDIUM | STT on options sell = 0.0625% of premium (not notional). Test explicitly. |
| State-specific stamp duty varies | LOW | Use 0.015% as conservative default. Update per actual state if known. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Indian cost stack detail | 3.2 | Full breakdown with examples |
| Cost engine implementation | 9.6 | Engine design, formulas |
| Cost as #2 priority | 21.3 | Engineering priorities |
| Cost sensitivity analysis | 11 | Statistical validation requirement |
