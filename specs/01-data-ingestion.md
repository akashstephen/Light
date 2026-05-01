<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Data Ingestion Layer

| Field | Value |
|-------|-------|
| **ID** | M-01 |
| **Phase** | 1 |
| **Priority** | P1 Critical Path |
| **Effort** | 2-3 weeks |
| **Architecture Refs** | Section 7 — Data Architecture |
| **Status** | `[ ]` Not Started |

## Purpose

Ingest, store, and serve raw and cleaned market data for all downstream modules. This is the foundation — every backtest, signal, and live decision depends on data correctness. The #1 source of false confidence in quant systems is bad data.

## Scope

### In Scope
- EOD OHLCV ingestion for NSE equities (Nifty 200+ universe, historical 10+ years)
- India VIX daily history
- Nifty/BankNifty futures daily chain data
- Options chain daily close prices (Nifty weeklies/monthlies)
- Raw immutable storage layer (never modify raw data)
- Cleaned/adjusted storage layer (separate from raw)
- Data versioning with hash manifests
- Data QC framework: completeness checks, outlier detection, gap detection
- Parquet file storage with DuckDB query layer
- Data catalog (JSON manifest of available datasets)

### Out of Scope (Deferred)
- Intraday bars (Phase 5, M-26)
- Tick data / Level 2 order book
- Real-time streaming data feeds
- Alternative data (sentiment, satellite, etc.)
- Options Greeks/IV computation (Phase 5, M-27/M-28)
- Feature computation (Phase 4, M-23)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | This is a root module | — |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-02: Symbol Master | Raw price data to validate adjustments | Hard |
| M-05: Backtest Engine | Cleaned OHLCV data | Hard |
| M-23: Feature Store | Base data for feature computation | Hard |
| M-26: Intraday Pipeline | Data pipeline patterns to extend | Soft |

### Can Build In Parallel With
- M-04: Cost Engine
- M-07: Hypothesis Registry
- M-08: Dashboard Research
- M-09: Breeze Adapter (Phase 2)

## Interface

### Inputs
- Raw CSV/ZIP files from NSE bhavcopy or data vendor API
- Configuration: data source URLs, date ranges, instrument lists

### Outputs
- `data/raw/{source}/{date}/` — immutable raw files, never modified
- `data/clean/ohlcv/{instrument_type}/` — Parquet files partitioned by year
- `data/clean/futures/` — Daily futures chain data
- `data/clean/options/` — Daily options chain data
- `data/clean/vix/` — India VIX daily
- `data/catalog.json` — manifest of all available datasets with date ranges and checksums

### Public API

```python
class DataStore:
    """Read-only interface to cleaned data."""

    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        """Returns OHLCV DataFrame with DatetimeIndex, columns per field."""

    def get_futures_chain(
        self,
        underlying: str,  # e.g., "NIFTY", "BANKNIFTY"
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """Returns futures data with expiry, OHLCV, OI."""

    def get_options_chain(
        self,
        underlying: str,
        expiry_date: date,
        option_type: str,  # "CE" or "PE"
    ) -> pd.DataFrame:
        """Returns options chain for a specific expiry."""

    def get_vix(self, start_date: date, end_date: date) -> pd.Series:
        """Returns India VIX daily series."""

    def available_symbols(self, as_of: date | None = None) -> list[str]:
        """List of symbols available on a given date."""
```

```python
class DataIngester:
    """Write interface for data pipeline."""

    def ingest_bhavcopy(self, date: date) -> IngestionResult:
        """Download and store a single day's bhavcopy."""

    def ingest_date_range(self, start: date, end: date) -> list[IngestionResult]:
        """Batch ingest a date range."""

    def run_qc(self, dataset: str) -> QCReport:
        """Run quality checks on a dataset, return pass/fail with details."""
```

## Key Design Decisions

1. **Immutable raw layer**: Raw data is stored exactly as received, never modified. All cleaning produces new files in the clean layer. (architecture.md, Section 7.1)

2. **Parquet + DuckDB**: Zero-ops storage. Parquet for columnar storage, DuckDB for SQL queries over Parquet files. No database server to manage. (architecture.md, Section 21.1.4)

3. **Partitioning**: OHLCV data partitioned by year (`ohlcv/equity/2024.parquet`). Futures/options by underlying + year. (architecture.md, Section 7.2)

4. **No in-place adjustment**: Adjusted prices are stored separately from unadjusted. The adjustment factors come from M-02 (Symbol Master). If adjustment logic changes, re-derive clean data from raw — never patch. (architecture.md, Section 7.3)

5. **Data versioning**: Each clean dataset has a hash manifest. If you re-run the pipeline, compare hashes. Any change is logged and investigated.

## Acceptance Criteria

- [ ] 10+ years of daily OHLCV for Nifty 200 constituents (current + historical) downloaded and stored
- [ ] Raw data stored immutably in `data/raw/`
- [ ] Cleaned data in Parquet format in `data/clean/`
- [ ] DuckDB queries return correct results for spot-checked dates
- [ ] Data QC passes: no missing trading days, no negative prices, no zero-volume for liquid names
- [ ] Futures chain data for Nifty/BankNifty (current + near month) available
- [ ] Options chain daily close prices available for Nifty
- [ ] India VIX daily series available
- [ ] Data catalog (`catalog.json`) lists all datasets with date ranges
- [ ] Pipeline is reproducible: running ingestion again produces identical clean data (hash match)
- [ ] Cross-validation: Nifty 50 equal-weight portfolio from your data roughly tracks the Nifty 50 index (within 3-5% annually)

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Free data sources are incomplete or unreliable | HIGH | Time-box to 3 weeks. If quality unachievable, buy paid vendor (INR 5-15K/mo). Budget for this. |
| NSE symbol naming changes break ingestion | MEDIUM | Build symbol mapping table. Handle ISIN as stable identifier. |
| Corporate actions data is incomplete | HIGH | Cross-validate against 2+ sources. Spot-check 10 random stocks. See M-02. |
| Data volume exceeds local storage | LOW | 10 years of daily data for 500 stocks is ~500MB in Parquet. Not an issue. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Full data architecture | 7 — Data Architecture | Storage layers, schema, QC |
| Data sources and cleaning | 7.1-7.3 | Ingestion, validation, canonical layer |
| Storage technology | 21.1.4 | Parquet + DuckDB decision |
| Data as #1 risk | 21.5.1 | Bad data creating fake alpha |
| Phase 1 data scope | 17.2.1 | Exact build list |
