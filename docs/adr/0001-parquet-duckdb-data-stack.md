<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# ADR 0001: Parquet + DuckDB Zero-Ops Data Stack

## Status

Accepted

## Context

Light needs a data storage layer that:
1. Handles daily-frequency OHLCV data for ~2000 NSE symbols plus options chains
2. Supports fast analytical queries (filtering, aggregation, time-series ops)
3. Requires zero operational overhead (no database server to manage)
4. Is cost-effective for a solo developer
5. Preserves data type fidelity (dates, decimals, categoricals)

Options considered:
- **PostgreSQL** — Full-featured, but requires server management, backups, schema migrations
- **SQLite** — Zero-ops, but poor analytical performance on large time-series
- **Pandas HDF5** — Fast reads, but brittle, not queryable, poor cross-language support
- **Apache Parquet + DuckDB** — Columnar storage, analytical query engine, zero server

## Decision

Use **Apache Parquet files for storage** and **DuckDB for in-process analytical queries**.

## Consequences

### Positive
- No database server to manage, backup, or tune
- Parquet compression reduces storage vs raw CSV by ~80%
- DuckDB provides SQL interface over Parquet without loading into memory
- Schema evolution handled naturally (new columns in new files)
- Easy to archive, version, and share data

### Negative
- No concurrent writers (single-process writes only)
- No built-in replication or high availability
- DuckDB in-process means queries compete for Python process memory
- Less mature ecosystem than PostgreSQL for some operations

## Implementation

```
data/
  clean/
    ohlcv/equity/{YYYY}.parquet
    ohlcv/futures/{YYYY}.parquet
    options/{underlying}/{YYYY}/{expiry}.parquet
    universes/{name}.parquet
  raw/
    nse/bhavcopy/{YYYY-MM-DD}.csv
    breeze/ohlcv/equity/{symbol}/{start}_{end}.json
```

DuckDB is used for:
- Point-in-time universe membership queries
- Multi-symbol history joins
- Aggregate statistics across symbols

## References

- `light.data.store.DataStore` — read-only DuckDB-backed interface
- `light.data.ingester` — Parquet write paths
- `docs/modules/data-layer.md`
