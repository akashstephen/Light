<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Data Layer Modules

## Table of Contents

- [DataStore (`light.data.store`)](#datastore)
- [DataIngester (`light.data.ingester`)](#dataingester)
- [BreezeHistoricalIngester (`light.data.breeze_historical`)](#breezehistoricalingester)
- [SymbolMaster (`light.data.symbol_master`)](#symbolmaster)
- [UniverseManager (`light.data.universe_manager`)](#universemanager)
- [CostEngine (`light.costs.engine`)](#costengine)

---

## Data Bootstrap Topology

The data layer is intentionally split into separate bootstrap artifacts so symbol
identity, raw downloads, cleaned OHLCV data, and point-in-time universe state can
be regenerated or audited independently.

```mermaid
flowchart LR
    ICICI["ICICI Direct<br/>SecurityMaster.zip"] --> Importer["light.data.icici_security_master"]
    Existing["Existing<br/>symbol_master.json"] --> Importer
    Importer --> Master["config/instruments/<br/>symbol_master.json"]

    NSE["NSE bhavcopy ZIPs"] --> Downloader["BhavcopyDownloader"]
    Downloader --> Bootstrap["light.data.bootstrap_ohlcv<br/>/ DataIngester"]
    Bootstrap --> Raw["data/raw/<br/>YYYY-MM-DD.csv"]
    Bootstrap --> OHLCV["data/clean/ohlcv/equity/<br/>YYYY.parquet"]

    Breeze["ICICI Breeze historical API"] --> BreezeBootstrap["light.data.bootstrap_breeze_ohlcv<br/>/ BreezeHistoricalIngester"]
    BreezeBootstrap --> BreezeRaw["data/raw/breeze/ohlcv/equity/<br/>{symbol}/{start}_{end}.json"]
    BreezeBootstrap --> OHLCV

    Universe["data/clean/universes/<br/>point-in-time parquet"] --> UniverseMgr["UniverseManager"]

    Master --> Consumers["Backtest, research,<br/>and execution modules"]
    OHLCV --> Consumers
    UniverseMgr --> Consumers
```

---

## DataStore

**Module:** `light.data.store`
**Implements:** `DataStoreProtocol`

Read-only interface to cleaned market data backed by Parquet files and DuckDB queries. Provides zero-copy analytical access to equity OHLCV, futures chains, listed options chains, and India VIX series.

### Data Layout

| Asset class | Path pattern |
|---|---|
| Equity OHLCV | `data/clean/ohlcv/equity/{YYYY}.parquet` |
| Futures | `data/clean/futures/{underlying}/{YYYY}.parquet` |
| Options | `data/clean/options/{underlying_slug}/{YYYY}/{expiry}.parquet` |
| VIX | `data/clean/vix/{YYYY}.parquet` |

### Constructor

```python
DataStore(
    data_dir: Path | str = "data/clean",
    *,
    symbol_master: SymbolMaster | None = None,
    adjustment_dir: Path | str | None = None,
)
```

| Parameter | Description |
|---|---|
| `data_dir` | Root directory containing cleaned Parquet files. |
| `symbol_master` | Optional `SymbolMaster` used to resolve ISINs and load factor-backed adjusted views. If omitted, `DataStore` tries to load the repo default master file. |
| `adjustment_dir` | Optional factor-store path. If omitted, `DataStore` auto-detects `data/clean/adjustment_factors/` and falls back to legacy `data/clean/adjustments/`. |

Internally creates a DuckDB connection (`_conn`) and maintains a set of registered views (`_registered_views`) for lazy Parquet registration.

### Public Methods

#### `get_ohlcv`

```python
def get_ohlcv(
    self,
    symbols: list[str],
    start_date: date,
    end_date: date,
    adjusted: bool = True,
) -> pd.DataFrame
```

Retrieve OHLCV price data for one or more symbols across a date range.

| Parameter | Description |
|---|---|
| `symbols` | List of NSE symbols (e.g. `["RELIANCE", "TCS"]`). |
| `start_date` | Inclusive start date. |
| `end_date` | Inclusive end date. |
| `adjusted` | If `True`, return a factor-backed adjusted view when symbol metadata and factor files are configured. |

**Returns:** DataFrame indexed by `(symbol, date)` with columns `open`, `high`, `low`, `close`, `volume`, `adjusted_close`. When factor files are available, price columns and `adjusted_close` are backward-adjusted and volume is inverse-adjusted.

**Raises:** `DataNotFoundError` if no data matches the query.

#### `available_symbols`

```python
def available_symbols(self, as_of: date | None = None) -> list[str]
```

List all NSE symbols present in the data store. When `as_of` is provided, filters to symbols that had data on or before that date.

#### `get_futures_chain`

```python
def get_futures_chain(
    self,
    underlying: str,
    start_date: date,
    end_date: date,
) -> pd.DataFrame
```

Retrieve futures contract data for an underlying across a date range.

#### `get_options_chain`

```python
def get_options_chain(
    self,
    underlying: str,
    start_date: date,
    end_date: date,
    *,
    expiry: date | None = None,
    option_type: str | None = None,
) -> pd.DataFrame
```

Retrieve canonical listed-options chain rows for an underlying across a date
range. Reads from `data/clean/options/{underlying_slug}/{YYYY}/{expiry}.parquet`
and validates duplicate contract/date rows, expiry consistency, strike
positivity, and lot-size presence before returning data. The returned frame is
directly usable as `BacktestEngine.run(...)` input for daily single-leg listed
options backtests.

#### `list_options_expiries`

```python
def list_options_expiries(
    self,
    underlying: str,
    start_date: date,
    end_date: date,
) -> list[date]
```

List distinct expiries available for an underlying within the requested date
range.

#### `get_vix`

```python
def get_vix(self, start_date: date, end_date: date) -> pd.DataFrame
```

Retrieve the India VIX daily series for the given date range.

#### `close`

```python
def close(self) -> None
```

Close the underlying DuckDB connection and release resources.

---

## DataIngester

**Module:** `light.data.ingester`
**Implements:** `DataIngesterProtocol`

Downloads NSE bhavcopies (daily settlement files), parses them into a canonical schema, and writes cleaned Parquet files. Also provides data quality checks.

### Schema

The ingester normalises raw CSV data to the `OHLCV_SCHEMA` (PyArrow):

| Column | Type | Notes |
|---|---|---|
| `symbol` | `string` | NSE trading symbol |
| `date` | `date32` | Trading date |
| `open` | `float64` | Opening price |
| `high` | `float64` | Intraday high |
| `low` | `float64` | Intraday low |
| `close` | `float64` | Closing price |
| `volume` | `int64` | Traded volume |
| `adjusted_close` | `float64` | Stored as raw close during ingestion; factor-backed adjusted views are derived at query time |

Only rows with series **EQ** or **BE** are retained (`VALID_SERIES`).

### Constructor

```python
DataIngester(
    data_dir: Path | str = "data",
    *,
    downloader: BhavcopyDownloader | None = None,
)
```

| Parameter | Description |
|---|---|
| `data_dir` | Root data directory. Raw files go to `data/raw/`, cleaned to `data/clean/ohlcv/equity/`. |
| `downloader` | Optional custom downloader; defaults to `BhavcopyDownloader`. |

Creates subdirectories: `raw_dir`, `clean_dir`, `ohlcv_dir`.

### Public Methods

#### `ingest_bhavcopy`

```python
def ingest_bhavcopy(self, target_date: date) -> IngestionResult
```

Download and process a single day's bhavcopy. Writes parsed records to the appropriate yearly Parquet file.

**Returns:** `IngestionResult` with `date`, `records_ingested`, `source`, `checksum`, and any `errors`.

#### `ingest_date_range`

```python
def ingest_date_range(self, start: date, end: date) -> list[IngestionResult]
```

Ingest all trading days in the range `[start, end]`. Iterates calendar days, skipping weekends and holidays.

#### `run_qc`

```python
def run_qc(self, dataset: str = "ohlcv_equity") -> QCReport
```

Run six data quality checks on the cleaned dataset:

1. No duplicate `(symbol, date)` pairs
2. No negative or zero prices
3. `high >= low`
4. `high >= open` and `high >= close`
5. `low <= open` and `low <= close`
6. Non-negative volume

**Returns:** `QCReport` with `checks_passed`, `checks_failed`, `warnings`, `errors`, and a `passed` property.

### Historical Bootstrap Runner

For a runnable end-to-end bootstrap over a real date range:

```bash
uv run python -m light.data.bootstrap_ohlcv \
  --start 2024-01-01 \
  --end 2024-12-31 \
  --data-dir data
```

This wraps `DataIngester.ingest_date_range()` and runs `run_qc()` by default.
Use `--skip-qc` if you want ingestion only.
The command exits non-zero when any trading day fails to ingest or when QC fails,
and prints the failed day/QC errors so automation does not silently succeed on a
bad bootstrap.

### BhavcopyDownloader

Helper class for fetching raw CSV files from NSE.

```python
class BhavcopyDownloader:
    NSE_BHAVCOPY_URL: str  # URL template

    def download(self, target_date: date) -> str
```

`download` fetches the bhavcopy CSV content for a given date. Raises `DataError` on HTTP or parsing failures.

---

## BreezeHistoricalIngester

**Module:** `light.data.breeze_historical`

Downloads Breeze daily cash-equity history, archives raw request/response payloads,
and writes the same canonical yearly equity Parquet files used by `DataStore`.
This is intended for environments where Breeze access must still egress through
a whitelisted public IP, but the downstream research workflow should stay
provider-agnostic and local-first.

For NSE/BSE cash equities, the ingester resolves Light's canonical NSE symbol to
ICICI's broker `ShortName` before making the API request, but it preserves the
canonical symbol in raw-audit paths and normalized Parquet output.

### Supported Scope

- Interval: `1day`
- Product type: `cash`
- Exchanges: `NSE`, `BSE`
- Output: `data/clean/ohlcv/equity/{YYYY}.parquet`

Intraday, futures, and options pulls are intentionally out of scope for this
bootstrap because their storage layouts differ from the current Phase 1 equity
data store.

### Credentials

The ingester loads credentials from process environment variables:

- `BREEZE_API_KEY`
- `BREEZE_API_SECRET`
- `BREEZE_SESSION_TOKEN` (preferred) or fallback `BREEZE_API_SESSION`

If `/etc/light/breeze.env` exists, it is loaded automatically before consulting
the process environment. CLI callers can also pass a custom `--env-file`.
`BREEZE_SESSION_TOKEN` should be the `Success.session_token` returned by the
`customerdetails` HTTP response and is preferred for unattended collection.
`BREEZE_API_SESSION` remains supported as a fallback login-exchange token.
For local runs over the VM static-IP tunnel, the session token is strongly
preferred once available, because it avoids repeating the more brittle auth
exchange during every local startup.

### Raw Audit Trail

Each Breeze request is archived before normalization under:

```text
data/raw/breeze/ohlcv/equity/{symbol}/{start}_{end}.json
```

The raw file stores the request payload, the broker response, and a
`requested_at` timestamp.

### Historical Bootstrap Runner

```bash
uv run --extra broker python -m light.data.bootstrap_breeze_ohlcv \
  --all-symbols \
  --master-file config/instruments/symbol_master.json \
  --start 2024-01-01 \
  --end 2024-12-31 \
  --data-dir data
```

For targeted smoke runs, pass explicit symbols instead:

```bash
uv run --extra broker python -m light.data.bootstrap_breeze_ohlcv \
  --symbols RELIANCE INFY \
  --start 2025-01-01 \
  --end 2025-03-31 \
  --data-dir data
```

The command splits long ranges into chunked Breeze requests, rewrites the yearly
Parquet files with `(symbol, date)` deduplication, runs the shared OHLCV quality
checks by default, and exits non-zero when any symbol pull fails or QC fails.

### VM Automation Wrappers

The repository includes `scripts/run_breeze_history_job.sh` and
`scripts/run_breeze_options_job.sh`. Both wrappers source `~/.config/light/breeze.env`
first, then `/etc/light/breeze.env` (or `$BREEZE_ENV_FILE` when overridden),
before executing the corresponding Breeze bootstrap module. This keeps VM
schedulers such as `systemd` or cron from needing to embed secrets directly in
command lines.

### Syncing Data Back to the Research Machine

Use `scripts/sync_gcp_data.sh <instance> <zone> [remote-root] [local-root]` on
the iMac to copy:

- `data/clean/`
- `data/raw/breeze/`
- `config/instruments/symbol_master.json`
- `config/instruments/options_master.json`

from a fallback GCP VM run into the local repo checkout. The preferred operating
model is now local compute plus VM static-IP egress, but `scripts/sync_gcp_data.sh`
still preserves the older rollback path when a VM-side run was required.
The remote `~/Light` directory can be a copied source-only checkout; Git metadata
is not required for the data sync itself.

If local broker auth succeeds but larger broker responses stall, inspect the VM
gateway for a missing host-firewall `UDP/51820` allow rule or missing TCP MSS
clamp before treating it as a data-layer credential issue.

---

## SymbolMaster

**Module:** `light.data.symbol_master`
**Implements:** `SymbolMasterProtocol`

Canonical symbol identity and corporate-action adjustment service. Uses ISIN as the stable identifier because NSE symbols change on mergers, rebrands, and demergers. Symbol metadata is stored as JSON; adjustment factors are stored as per-ISIN Parquet files.

### Data Files

| File | Format | Purpose |
|---|---|---|
| `config/instruments/symbol_master.json` | JSON | Symbol registry keyed by ISIN |
| `data/clean/adjustment_factors/{isin}.parquet` | Parquet | Canonical per-symbol adjustment factors (`date`, `factor`) |
| `data/clean/adjustments/{isin}.parquet` | Parquet | Legacy factor directory still accepted for compatibility |

### Constructor

```python
SymbolMaster(
    master_file: Path | str = "config/instruments/symbol_master.json",
)
```

Loads the master file on init, building three internal indexes:

| Index | Description |
|---|---|
| `_symbols` | `dict[str, Symbol]` keyed by ISIN |
| `_nse_to_isin` | Current NSE symbol → ISIN |
| `_historical_to_isin` | Previous/renamed NSE symbols → ISIN |

### Public Methods

#### `lookup`

```python
def lookup(self, symbol: str, as_of: date | None = None) -> Symbol
```

Resolve a current or historical NSE symbol to its canonical `Symbol` identity. Searches current symbols first, then falls back to `previous_symbols`.

**Raises:** `SymbolNotFoundError` if no match is found.

#### `get_adjusted_prices`

```python
def get_adjusted_prices(
    self,
    symbol: str,
    start: date,
    end: date,
    data_store: DataStoreProtocol | None = None,
    adjustment_dir: Path | str | None = None,
) -> pd.DataFrame
```

Return backward-adjusted OHLCV for a symbol. Loads raw data via the provided `data_store`, then multiplies price columns by cumulative adjustment factors. Automatic factor building currently supports **splits** and **bonuses**; unsupported corporate action types fail explicitly.

#### `get_adjustment_factors`

```python
def get_adjustment_factors(
    self,
    symbol: str,
    adjustment_dir: Path | str | None = None,
) -> pd.DataFrame
```

Load saved factor history for a symbol. Returns an empty DataFrame when the symbol has no factor file.

#### `all_symbols`

```python
def all_symbols(self, as_of: date | None = None) -> list[Symbol]
```

Get all registered symbols. When `as_of` is provided, filters to symbols that were listed (and not yet delisted) on that date.

#### `add_symbol`

```python
def add_symbol(self, symbol: Symbol) -> None
```

Register a new symbol programmatically. Updates all internal indexes.

#### `save`

```python
def save(self) -> None
```

Persist the in-memory symbol registry back to the JSON master file.

### Bootstrapping from ICICI SecurityMaster.zip

Light can bootstrap a **minimal** `config/instruments/symbol_master.json` from
ICICI Direct's daily security-master archive:

```bash
uv run python -m light.data.icici_security_master
```

Or from an already-downloaded archive:

```bash
uv run python -m light.data.icici_security_master \
  --archive-path /path/to/SecurityMaster.zip \
  --master-file config/instruments/symbol_master.json
```

The importer reads `NSEScripMaster.txt`, keeps NSE equity rows with series
`EQ` or `BE`, and maps:

| ICICI field | Light field |
|---|---|
| `ExchangeCode` | `nse_symbol` |
| `ISINCode` | `isin` |
| `CompanyName` | `name` |

Reruns merge on ISIN and preserve richer local metadata such as `sector`,
`previous_symbols`, older unmatched symbols, and any manually-curated listing or
delisting dates when the ICICI file leaves those fields blank.

> **Important:** This bootstrap is enough to close the immediate symbol-identity
> gap for equity backtests, but it does **not** populate sector/industry,
> corporate-action history, or point-in-time index membership.

### OptionsMaster bootstrap

Light can also bootstrap `config/instruments/options_master.json` for listed
index options:

```bash
uv run python -m light.data.icici_options_master \
  --master-file config/instruments/options_master.json \
  --underlying NIFTY
```

The importer reads `FONSEScripMaster.txt`, keeps `OPTIDX` rows, uses ICICI
`ShortName` as Light's canonical underlying, and preserves historical contracts
already present in the local master so expired options remain available for
backtests. Reruns stamp `listing_status`, `first_seen_on`, and `last_seen_on`;
contracts no longer listed by ICICI remain in the registry with
`listing_status=preserved`.

A fresh bootstrap only includes contracts that ICICI currently lists. Keeping
`config/instruments/options_master.json` under version control is therefore
important: reruns merge new live contracts into the existing file so older
expired contracts stay available for historical backtests.

Once the options master exists, Breeze-backed collection can write canonical
per-expiry chain files:

```bash
uv run --extra broker python -m light.data.bootstrap_breeze_options \
  --underlying NIFTY \
  --master-file config/instruments/options_master.json \
  --start 2026-04-01 \
  --end 2026-04-30 \
  --data-dir data
```

For the first tunnelled validation, start with a constrained smoke run against a
single live expiry:

```bash
scripts/run_breeze_options_job.sh \
  --underlying NIFTY \
  --master-file config/instruments/options_master.json \
  --expiry 2026-04-07 \
  --option-type CE \
  --strike 20200 \
  --limit 1 \
  --start 2026-04-02 \
  --end 2026-04-02 \
  --data-dir data \
  --skip-qc
```

After that works, widen the date range and remove the `--limit` cap. For smoke
verification, target a known liquid strike instead of relying on the first
listed contract.

For the larger historical backfill needed by local backtests, use the Nifty
wrapper locally while the tunnel is up instead of hand-building the lower-level
CLI each time:

```bash
scripts/run_nifty_options_backfill.sh
```

That wrapper refreshes the Nifty `options_master.json` from ICICI's daily
security-master archive, then runs the Breeze historical collector with:

- `--resume-existing` so partially completed runs continue from existing Parquet coverage,
- `--resume-overlap-days 1` so the latest stored day is refreshed on reruns,
- `--allow-empty-contracts` so deep OTM or untraded listed strikes do not abort the run,
- a default 365-day backfill window across the contracts already tracked in
  `options_master.json`, including preserved expiries, and
- `--sleep-seconds 0.75` to stay below ICICI's published `100 API calls per minute` limit.

Set `LIGHT_NIFTY_BACKFILL_DAYS`, `LIGHT_NIFTY_START`, `LIGHT_NIFTY_END`, or
`LIGHT_NIFTY_UPCOMING_EXPIRIES` in the VM environment when you need a narrower
historical slice.

For routine archive-maintenance runs, `LIGHT_NIFTY_EXPIRY_LOOKBACK_DAYS=<N>` can
keep the VM focused on recent and future expiries while the canonical
`options_master.json` still preserves older expired contracts for local
research.

#### `save_adjustment_factors`

```python
def save_adjustment_factors(
    self,
    isin: str,
    factors: pd.DataFrame,
    adjustment_dir: Path | str,
) -> Path
```

Write adjustment factors for a symbol. The DataFrame must have columns `date` and `factor`.

**Returns:** Path to the written Parquet file.

#### `build_adjustment_factors`

```python
@staticmethod
def build_adjustment_factors(
    actions: pd.DataFrame,
    trading_dates: pd.Series | list[date],
) -> pd.DataFrame
```

Build a backward-adjustment factor series from corporate action records. The input DataFrame must contain:

- `ex_date`
- `action_type`
- `pre_event_shares`
- `post_event_shares`

Supported `action_type` values are currently:

- `SPLIT`
- `BONUS`

Unsupported actions such as dividends, rights, mergers, and demergers raise an explicit error instead of silently producing bad adjusted prices.

### The `Symbol` Dataclass

```python
@dataclass(frozen=True)
class Symbol:
    nse_symbol: str
    isin: str
    name: str
    sector: str = ""
    listing_date: date | None = None
    delisting_date: date | None = None
    previous_symbols: tuple[str, ...] = ()
```

---

## UniverseManager

**Module:** `light.data.universe_manager`
**Implements:** `UniverseManagerProtocol`

Point-in-time index membership tracker. `UniverseManager` now supports two
storage formats:

- **Canonical PIT history** at `data/clean/universes/{index}_history.parquet`
  with inclusive `effective_from` / `effective_to` intervals, historical
  symbols, and optional ISINs.
- **Legacy change logs** at `data/clean/universes/{index}.parquet` with
  `ADD` / `REMOVE` events.

Historical queries prefer the canonical PIT history when it exists and fall
back to the legacy change log for backward compatibility.

### Data Format

Preferred PIT history is stored as Parquet at
`data/clean/universes/{index}_history.parquet` using the
`MEMBERSHIP_HISTORY_SCHEMA`:

| Column | Type | Values |
|---|---|---|
| `effective_from` | `date32` | First date the row is active |
| `effective_to` | `date32` | Last active date, nullable for current members |
| `symbol` | `string` | Historical NSE symbol valid for that interval |
| `isin` | `string` | Optional stable identity key |

Legacy change logs remain supported at `data/clean/universes/{index}.parquet`
using the `CHANGE_LOG_SCHEMA`:

| Column | Type | Values |
|---|---|---|
| `date` | `date32` | Date of membership change |
| `symbol` | `string` | NSE symbol |
| `isin` | `string` | Optional stable identity key |
| `action` | `string` | `"ADD"` or `"REMOVE"` |

### Constructor

```python
UniverseManager(
    data_dir: Path | str = "data/clean",
    symbol_master: SymbolMasterProtocol | None = None,
)
```

| Parameter | Description |
|---|---|
| `data_dir` | Root directory. Universe files go to `{data_dir}/universes/`. |
| `symbol_master` | Optional identity layer used to validate/fill ISINs and keep rename continuity stable. |

### Public Methods

#### `get_members`

```python
def get_members(self, index: str, as_of: date) -> list[str]
```

Get index constituents as of a specific date. Replays the change log from the earliest entry up to `as_of`, applying ADD and REMOVE operations in sequence.

**Raises:** `DataNotFoundError` if no data exists for the index.

If canonical PIT history is present, membership is resolved from interval rows
instead of replaying the legacy change log.

#### `is_member`

```python
def is_member(self, symbol: str, index: str, as_of: date) -> bool
```

Check whether a symbol was a member of the given index on a specific date.

When ISIN-backed history is available, `is_member()` also understands canonical
identity lookups, not just the literal stored historical symbol.

#### `get_member_records`

```python
def get_member_records(self, index: str, as_of: date) -> pd.DataFrame
```

Return the active PIT membership rows for `as_of`, including historical
`symbol`, optional `isin`, and interval bounds when canonical PIT history is
available.

#### `get_changes`

```python
def get_changes(
    self,
    index: str,
    start: date,
    end: date,
) -> pd.DataFrame
```

Get all membership changes for an index within a date range. Returns a
DataFrame with columns `date`, `symbol`, `isin`, `action`.

When the source is canonical PIT history, membership changes are derived from
interval boundaries. Pure symbol renames on the same ISIN do **not** emit fake
remove/add churn.

#### `available_indices`

```python
def available_indices(self) -> list[str]
```

List all indices for which universe data is available (derived from Parquet filenames).

#### `load_membership_csv`

```python
def load_membership_csv(self, index: str, csv_path: Path | str) -> int
```

Bulk-load membership changes from a CSV file. The CSV must have columns `date`, `symbol`, `action`.

**Returns:** Number of records loaded.

An optional `isin` column is accepted and validated when a `SymbolMaster` is
configured.

#### `load_snapshot_csv`

```python
def load_snapshot_csv(self, index: str, csv_path: Path | str) -> int
```

Load full constituent snapshots from a CSV with at least `date` and `symbol`
columns. Each distinct date is treated as a full universe snapshot and is
converted into canonical PIT membership history.

#### `load_membership_snapshots`

```python
def load_membership_snapshots(
    self,
    index: str,
    snapshots: pd.DataFrame,
) -> int
```

Programmatic version of `load_snapshot_csv()`. Useful when vendor or test data
already exists in a DataFrame.

#### `set_initial_members`

```python
def set_initial_members(
    self,
    index: str,
    symbols: list[str],
    as_of: date,
) -> None
```

Bootstrap an index by creating ADD entries for all provided symbols on the given date.

#### `add_change`

```python
def add_change(
    self,
    index: str,
    change_date: date,
    symbol: str,
    action: str,
) -> None
```

Record a single membership change. The `action` must be `"ADD"` or `"REMOVE"`.

---

## CostEngine

**Module:** `light.costs.engine`
**Implements:** `CostEngineProtocol`

Computes fully-loaded transaction costs for Indian market trades. Supports equity delivery, equity intraday, futures, and options. All rates are configurable via `config/default.toml` and can be scaled uniformly with `cost_multiplier` for scenario analysis.

### Constructor

```python
CostEngine(
    config: LightConfig | None = None,
    cost_multiplier: float = 1.0,
)
```

| Parameter | Description |
|---|---|
| `config` | Platform configuration containing per-instrument cost rates. Defaults are loaded if `None`. |
| `cost_multiplier` | Uniform scalar applied to all computed costs (e.g. `2.0` for stress testing). |

Internally builds `_rates`: a dict mapping `InstrumentType` → `CostRates`.

### Public Methods

#### `compute_costs`

```python
def compute_costs(self, trade: Trade) -> CostBreakdown
```

Compute itemised transaction costs for a single trade.

**Raises:** `UnsupportedInstrumentError` if no cost rates are configured for the trade's instrument type.

#### `compute_round_trip`

```python
def compute_round_trip(
    self,
    symbol: str,
    quantity: int,
    buy_price: float,
    sell_price: float,
    instrument_type: InstrumentType,
) -> CostBreakdown
```

Compute total costs for a buy + sell round trip. Creates two internal `Trade` objects (BUY and SELL) and sums the resulting `CostBreakdown` values.

### Cost Computation Logic

For a trade with turnover = `quantity × price`:

| Component | Formula |
|---|---|
| Brokerage | `turnover × brokerage_pct / 100` |
| STT | `turnover × stt_buy_pct / 100` (buy) or `turnover × stt_sell_pct / 100` (sell) |
| Exchange txn fee | `turnover × exchange_txn_pct / 100` |
| GST | `(brokerage + exchange_txn_fee) × gst_pct / 100` |
| Stamp duty | `turnover × stamp_duty_buy_pct / 100` — **buy-side only** |
| SEBI fee | `turnover × sebi_fee_pct / 100` |

All individual components are multiplied by `cost_multiplier` before being returned.

### The `CostBreakdown` Dataclass

```python
@dataclass(frozen=True)
class CostBreakdown:
    brokerage: float
    stt: float
    exchange_txn_fee: float
    gst: float
    stamp_duty: float
    sebi_fee: float

    @property
    def total(self) -> float:
        """Sum of all cost components."""
```

### Indian Market Cost Model

Default rates sourced from SEBI/NSE schedules (ICICI Direct fee structure). Configured in `config/default.toml`.

#### STT Rates (% of turnover)

| Instrument | Buy side | Sell side |
|---|---|---|
| Equity Delivery | 0.1 | 0.1 |
| Equity Intraday | 0.0 | 0.025 |
| Futures | 0.0 | 0.0125 |
| Options | 0.0 | 0.0625 (on premium) |

#### Exchange Transaction Fees (% of turnover)

| Instrument | Rate |
|---|---|
| Equity (delivery & intraday) | 0.00345 |
| Futures | 0.00173 |
| Options | 0.0468 |

#### Other Charges

| Component | Rule |
|---|---|
| **Brokerage** | 0.03% of turnover (all instruments) |
| **GST** | 18% on (brokerage + exchange txn fee) — *not* on turnover |
| **Stamp duty** | Buy-side only; varies by instrument (see table below) |
| **SEBI turnover fee** | 0.0001% of turnover (all instruments) |

#### Stamp Duty (% of turnover, buy-side only)

| Instrument | Rate |
|---|---|
| Equity Delivery | 0.015 |
| Equity Intraday | 0.003 |
| Futures | 0.002 |
| Options | 0.003 |

### `CostRates` Configuration Dataclass

```python
@dataclass
class CostRates:
    brokerage_pct: float = 0.03
    stt_buy_pct: float = 0.0
    stt_sell_pct: float = 0.0
    exchange_txn_pct: float = 0.00345
    gst_pct: float = 18.0
    stamp_duty_buy_pct: float = 0.0
    sebi_fee_pct: float = 0.0001
```

All rates can be overridden per instrument type in the TOML configuration or programmatically via `LightConfig`.
