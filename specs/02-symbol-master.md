<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Symbol Master & Corporate Actions

| Field | Value |
|-------|-------|
| **ID** | M-02 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 7.3 — Schemas; Section 3 — Indian Market Reality |
| **Status** | `[ ]` Not Started |

## Purpose

Maintain a canonical symbol identity system and corporate actions database for NSE/BSE equities. Handles symbol name changes, ISIN mapping, and price adjustments for splits, bonuses, and dividends. Without this, adjusted prices are wrong and every backtest is fiction.

## Scope

### In Scope
- Symbol master table: NSE symbol, ISIN, company name, listing date, delisting date, sector, industry
- Historical symbol name changes (e.g., HDFC → HDFCBANK post-merger)
- Corporate actions database: splits, bonuses, rights, dividends, mergers, demergers
- Adjustment factor computation for each corporate action
- Adjusted price generation (backward-adjusted from raw prices)
- Validation: cross-check adjustments against known events

### Out of Scope (Deferred)
- BSE-specific symbol handling (use NSE as primary)
- Real-time corporate action ingestion
- Automated corporate action scraping (manual + semi-automated is fine for Phase 1)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-01: Data Ingestion | Raw unadjusted OHLCV data | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-03: Universe Manager | Symbol identity for membership mapping | Hard |
| M-05: Backtest Engine | Adjusted prices, symbol identity | Hard |

## Interface

### Inputs
- Raw corporate actions data (NSE website, manual entry, vendor CSV)
- Raw symbol change history

### Outputs
- `config/instruments/symbol_master.json` — canonical symbol table
- `data/clean/corporate_actions/` — corporate actions by symbol
- `data/clean/adjustment_factors/` — multipliers per symbol per date
- Adjusted OHLCV written back to M-01's clean layer

### Public API

```python
@dataclass(frozen=True)
class Symbol:
    nse_symbol: str
    isin: str
    name: str
    sector: str
    listing_date: date
    delisting_date: date | None
    previous_symbols: tuple[str, ...]

class SymbolMaster:
    def lookup(self, symbol: str, as_of: date | None = None) -> Symbol:
        """Resolve a symbol (possibly historical) to canonical identity."""

    def get_adjustment_factors(self, symbol: str) -> pd.DataFrame:
        """Return date-indexed adjustment factors for a symbol."""

    def get_adjusted_prices(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        """Return backward-adjusted OHLCV."""

    def all_symbols(self, as_of: date | None = None) -> list[Symbol]:
        """All symbols active on a given date."""
```

## Key Design Decisions

1. **ISIN as stable identifier**: NSE symbols change (mergers, name changes). ISIN is the only stable identifier. All internal references use ISIN; NSE symbol is for display only.

2. **Backward adjustment**: Adjust historical prices backward from the most recent price. This means current prices are "real" (match what you see on screen) and historical prices are adjusted. Re-derive when new corporate actions are added.

3. **Separate adjustment factors**: Store adjustment multipliers as their own dataset. Apply them at query time or pre-compute adjusted series. Either way, raw data is never modified.

4. **Manual + semi-automated**: For Phase 1, corporate actions can be manually entered from NSE announcements. Build automation later. Accuracy > automation speed.

## Acceptance Criteria

- [ ] Symbol master covers all current + historical Nifty 200 constituents
- [ ] ISIN-based lookup resolves correctly for 10 randomly tested symbols
- [ ] Corporate actions for 5+ years captured for Nifty 50 stocks
- [ ] Adjustment factors correctly handle: 1 split, 1 bonus, 1 dividend (spot-checked)
- [ ] Adjusted prices match a trusted external source (Yahoo Finance, Google) within 1% for 10 random stocks
- [ ] Historical symbol name changes resolve correctly (e.g., HDFC → HDFCBANK)

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Corporate actions data is incomplete | HIGH | Cross-validate against 2+ sources. Spot-check 10 random stocks over 5 years. |
| Adjustment factor computation is wrong | MEDIUM | Compare adjusted prices against Yahoo Finance. Flag any single-day return > 20% as potential missed corp action. |
| Symbol name changes create identity gaps | MEDIUM | Use ISIN as primary key. Build explicit name change mapping table. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Symbol master design | 7.3 | Schema and identity handling |
| Corporate actions | 7.1-7.2 | Cleaning logic, adjustment |
| Indian market realities | 3 | Cost stack, corp action complexity |
| Data integrity as #1 priority | 21.3 | Engineering priority #1 |
