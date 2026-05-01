<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Point-in-Time Universe Manager

| Field | Value |
|-------|-------|
| **ID** | M-03 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 7.2 — Canonical Universe Layer |
| **Status** | `[~]` In Progress |

## Purpose

Maintain point-in-time index membership for Nifty 50/200/500. Prevents survivorship bias by tracking which stocks were in each index on each historical date. Without this, backtests test on today's winners — the most insidious form of lookahead bias.

## Scope

### In Scope
- Point-in-time Nifty 50, Nifty 200, Nifty 500 membership history (10+ years)
- Membership change tracking (additions, removals, dates)
- Query interface: "which stocks were in Nifty 200 on 2019-03-15?"
- Delisted stocks included in historical membership
- Canonical PIT membership history derived from dated constituent snapshots
- Legacy change-log compatibility for existing universe files
- Storage as Parquet with historical symbols and optional ISIN identity

### Out of Scope (Deferred)
- Sector/industry index membership (Nifty IT, Nifty Bank, etc.)
- BSE index membership
- Real-time membership update ingestion

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-02: Symbol Master | Symbol identity (ISIN) for membership mapping | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-05: Backtest Engine | Tradeable universe for each historical date | Hard |

### Can Build In Parallel With
- M-04: Cost Engine, M-07: Hypothesis Registry, M-08: Dashboard, M-09: Breeze Adapter

## Interface

### Public API

```python
class UniverseManager:
    def get_members(self, index: str, as_of: date) -> list[str]:
        """Return historical symbols of index members on a given date."""

    def is_member(self, symbol: str, index: str, as_of: date) -> bool:
        """Check if a symbol was in an index on a given date."""

    def get_member_records(self, index: str, as_of: date) -> pd.DataFrame:
        """Return active membership rows with symbol and ISIN identity."""

    def get_changes(self, index: str, start: date, end: date) -> pd.DataFrame:
        """Return additions/removals in a date range."""

    def load_snapshot_csv(self, index: str, csv_path: Path | str) -> int:
        """Load dated full-member snapshots and derive PIT history."""
```

## Key Design Decisions

1. **Point-in-time is mandatory** — never apply today's index list to historical data.
2. **Prefer snapshot-derived PIT history** — real vendors often supply dated full
   constituent snapshots, so the canonical path is snapshot ingestion followed
   by interval history derivation.
3. **Source**: NSE index historical data, periodic announcements, or paid vendor. Supplement with Wayback Machine if needed.
4. **ISIN-backed where possible** — keep historical symbols for tradeability,
   but preserve ISIN identity (from M-02) to prevent rename leakage.

## Acceptance Criteria

- [ ] Point-in-time membership for Nifty 50 for 10+ years
- [ ] Spot-check 5 random historical dates against NSE records
- [ ] Delisted stocks appear in historical membership (not removed retroactively)
- [ ] Current membership matches NSE website exactly
- [ ] Membership changes log shows correct addition/removal dates

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Historical membership data hard to obtain | HIGH | NSE publishes periodic lists. Supplement with Wayback Machine or paid vendor. Use conservative approach: only include confirmed members. |
| Membership changes not precisely dated | MEDIUM | Use effective date from NSE announcement. If unknown, use announcement date + 1 week as approximation. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Universe construction | 7.2 | Canonical universe layer |
| Survivorship bias | 7.1 | Data integrity defenses |
| Phase 1 scope | 17.2.1 | Point-in-time requirement |
