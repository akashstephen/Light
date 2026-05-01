<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Backtest & Research Modules

Module reference for the Light platform's backtesting, walk-forward validation,
research registries, feature store, and dashboard layers.

---

## Table of Contents

- [BacktestEngine](#backtestengine) — event-driven simulation with next-bar execution
- [WalkForwardValidator](#walkforwardvalidator) — explicit fit/evaluate windows with conservative OOS gates
- [HypothesisRegistry](#hypothesisregistry) — pre-registration lifecycle management
- [StrategyRegistry](#strategyregistry) — strategy lifecycle from research to production
- [FeatureStore](#featurestore) — versioned Parquet feature caching
- [PostmortemRegistry](#postmortemregistry) — structured post-trade analysis
- [ResearchDashboard](#researchdashboard) — rolling Sharpe, equity curves, and report data

---

## BacktestEngine

`light.backtest.engine`

### Purpose

Main orchestrator for daily **event-driven** backtesting. The engine enforces
three core invariants:

1. **Next-bar execution (no lookahead)** — the strategy receives data up to bar
   *T* and portfolio state at close of *T*. Orders placed on bar *T* fill at
   *T + 1* open, eliminating lookahead bias.
2. **Portfolio accounting identity** — `cash + Σ(position market values) = equity`
   is asserted every bar after mark-to-market. Any violation raises
   `BacktestError`.
3. **Full cost model** — every trade passes through a `CostEngine` that
   calculates brokerage, exchange fees, and taxes. Costs reduce cash on buys and
   reduce proceeds on sells.

Additionally, fill prices include asymmetric slippage (BUY slips up, SELL slips
down), the engine keeps state through the shared `PortfolioLedger`, and the
strategy only ever sees immutable `PortfolioState` snapshots.

### Constructor

```python
BacktestEngine(
    config: BacktestConfig,
    cost_engine: CostEngineProtocol,
) -> None
```

| Parameter     | Description |
|---------------|-------------|
| `config`      | `BacktestConfig` — start/end dates, initial capital, `slippage_bps`, `cost_multiplier`, `fill_model`, universe. |
| `cost_engine` | Protocol implementing `compute_costs(trade: Trade) → CostBreakdown`. |

### Public Methods

#### `run(strategy, data) → BacktestResult`

```python
run(
    strategy: StrategyProtocol,
    data: pd.DataFrame,
) -> BacktestResult
```

Executes the full backtest. The **event loop per bar** proceeds as:

1. **Fill pending orders** at today's open ± slippage (queued on bar *T − 1*).
2. **Mark positions to market** at today's close.
3. **Record equity curve** and compute daily return.
4. **Assert accounting identity** (`cash + positions = equity`).
5. **Create immutable snapshot** of current portfolio state.
6. **Call `strategy.on_data()`** with data up to today and read-only portfolio.
7. **Queue new orders** for next bar's fill.

**Returns** a `BacktestResult` containing:

| Field              | Type                           | Description |
|--------------------|--------------------------------|-------------|
| `equity_curve`     | `list[tuple[date, float]]`     | Daily (date, equity) pairs. |
| `trades`           | `list[TradeRecord]`            | Fill details with cost breakdowns. |
| `daily_returns`    | `list[tuple[date, float]]`     | Daily (date, return%) pairs. |
| `monthly_returns`  | `dict[str, float]`             | `"YYYY-MM" → return%` map. |
| `metrics`          | `BacktestMetrics`              | Aggregate performance metrics. |

**Raises** `BacktestError` when:

- Data has fewer than 2 trading days or is missing required columns.
- Accounting identity fails or equity goes negative.
- An equity sell quantity exceeds the held position.

For listed options, daily bars can additionally include canonical contract
metadata (`expiry`, `strike`, `option_type`, `exchange`, `lot_size`, or a
prebuilt `contract_key`). This lets strategies submit `Order(...,
option_contract=OptionContract(...))` and have fills plus daily mark-to-market
resolved against the correct single-leg contract inside a full options chain.
Related option legs can also share a `position_group_id`, which keeps spread
legs separate inside the ledger even when they trade the same underlying or
contract.
Supported NFO Nifty index options are also auto-settled on expiry: the engine
uses `settle_price` when provided, otherwise derives intrinsic value from
`underlying_close` or a same-day underlying bar, and only falls back to the
option's own expiry close when no settlement inputs are present. Short option
legs must still be closed before expiry; assignment/short-expiry settlement is
not modeled yet. Grouped short option legs are supported in the paper execution
path when submitted with an explicit `position_group_id`, and the execution
stack now preserves those groups through risk checks, paper fills, audit
recovery, and exact paper-broker reconciliation. Live/Breeze reconciliation
still aggregates by contract because the broker does not expose spread-group
identity.

For synced real Nifty options data, the repository also includes a local
validation runner:

```bash
scripts/run_nifty_options_validation.sh
```

It loads the nearest locally available Nifty expiry, selects a liquid CE call
spread, and runs a deterministic infrastructure backtest so the
Parquet -> `DataStore` -> `BacktestEngine` path can be validated on real Breeze
data before strategy research starts.

### Key Internal Behaviors

| Method | Behavior |
|--------|----------|
| `_compute_equity()` | Returns `cash + Σ(qty × current_price)` from the shared ledger. |
| `_snapshot(current_date)` | Returns an immutable `PortfolioState(cash, positions, date, realized_pnl)`. |
| `_assert_accounting_identity(current_date)` | Raises `BacktestError` on NaN, ±∞, or negative equity. |
| `_fill_pending_orders(current_date, today_bars)` | Iterates queued orders; applies slippage and costs; validates sufficient cash for buys. |
| `_execute_fill(fill_date, signal_date, order, fill_price, cost)` | Delegates fill accounting to the shared ledger, then records `TradeRecord`. |
| `_apply_slippage(price, side)` | BUY: `price × (1 + bps/10 000)`. SELL: `price × (1 − bps/10 000)`. Rounded to 2 decimals. |
| `_mark_to_market(today_bars)` | Updates all held positions' `current_price` to today's close. |
| `_validate_data(data)` | Requires columns `{symbol, date, open, high, low, close, volume}`. |
| `_reset(initial_capital)` | Clears cash, positions, trades, and equity curve. |

### Performance Metrics (`BacktestMetrics`)

Computed by `_compute_metrics()`:

| Metric              | Formula / Description |
|----------------------|-----------------------|
| `total_return`       | `(final_equity / initial_equity) − 1` |
| `cagr`               | `(final / initial)^(1/years) − 1` |
| `sharpe_ratio`       | `mean(daily_ret) / std(daily_ret) × √252` (zero risk-free rate) |
| `max_drawdown`       | Min of `(equity − peak) / peak` running series |
| `profit_factor`      | `gross_profit / |gross_loss|` |
| `win_rate`           | Fraction of profitable FIFO-matched round trips |
| `total_trades`       | Count of all fills |
| `avg_trade_pnl`      | Mean PnL per round trip |
| `avg_holding_days`   | Mean days from buy to sell (FIFO matched) |
| `total_costs`        | `Σ trade.cost.total` |

Round-trip PnL is matched FIFO per symbol:
`net_pnl = (sell_price − buy_price) × quantity − (buy_cost + sell_cost)`.

---

## WalkForwardValidator

`light.backtest.walk_forward`

### Purpose

Orchestrates **walk-forward out-of-sample (OOS) validation** using anchored
expanding windows with an explicit training phase. Promotion statistics are now
computed from a conservative non-overlapping OOS subset rather than from every
possibly dependent window.

### Constructor

```python
WalkForwardAnalyzer(
    config: WalkForwardConfig | None = None,
) -> None
```

Uses default `WalkForwardConfig` when `None`.

#### `WalkForwardConfig` Defaults

```python
min_train_days:    int   = 504     # ~2 years
test_days:         int   = 126     # ~6 months
step_days:         int   = 126     # default non-overlapping OOS windows
embargo_days:      int   = 5
min_oos_sharpe:    float = 0.3
max_oos_drawdown:  float = -0.25   # −25%
min_profitable_pct: float = 0.5    # 50% of windows
bootstrap_samples: int   = 1000
confidence_level:  float = 0.95
bootstrap_block_size: int = 5
min_independent_windows: int = 3
n_strategies_tested: int = 1
min_deflated_sharpe: float = 0.95
risk_free_rate:     float = 0.06
```

### Public Methods

#### `generate_windows(trading_dates) → list[WalkForwardWindow]`

```python
generate_windows(
    trading_dates: list[date],
) -> list[WalkForwardWindow]
```

Creates anchored expanding train/test splits:

- Training always starts at `trading_dates[0]` and grows.
- Test window is a fixed-length slice after a configurable embargo.
- Window slides forward by `step_days` after each iteration.
- Stops when insufficient dates remain.

**Raises** `BacktestError` if fewer than
`min_train_days + embargo_days + test_days` trading days are available.

#### `run(engine, strategy_factory, data, base_config) → WalkForwardResult`

```python
run(
    engine: BacktestEngine,
    strategy_factory: StrategyFactory,
    data: pd.DataFrame,
    base_config: BacktestConfig,
) -> WalkForwardResult
```

Executes the walk-forward analysis. For each window:

1. Creates a fresh strategy via `strategy_factory`.
2. Requires the strategy to implement `fit(data, train_start, train_end)` and
   fits it using train-window data only.
3. Runs the backtest on the OOS test period while still allowing historical
   lookback through the backtest engine's point-in-time data slicing.
4. Records OOS return, raw Sharpe, risk-free-adjusted Sharpe, drawdown, trade
   count, and observation count.

Returns a `WalkForwardResult` with aggregate statistics and gate evaluation.

### Gate Evaluation

`_evaluate(...)` first selects a non-overlapping OOS subset for inference, then
computes conservative pass/fail gates:

| Statistic                 | Gate Rule |
|---------------------------|-----------|
| `mean_oos_return`         | Informational. |
| `mean_oos_sharpe`         | Mean risk-free-adjusted Sharpe across the independent OOS subset. |
| `aggregate_oos_sharpe`    | Fails if `< min_oos_sharpe`. |
| `worst_oos_drawdown`      | Fails if `< max_oos_drawdown`. |
| `pct_profitable_windows`  | Fails if `< min_profitable_pct`. |
| `effective_window_count`  | Fails if `< min_independent_windows`. |
| `sharpe_ci_lower/upper`   | Fails if the 95 % block-bootstrap Sharpe CI includes zero. |
| `deflated_sharpe`         | Fails if `< min_deflated_sharpe`. |

#### Bootstrap Confidence Intervals

`_block_bootstrap_sharpe_ci(...)` resamples short contiguous blocks of pooled OOS
daily returns to preserve serial dependence within each test window. The older
`_bootstrap_ci(...)` helper remains only for direct math tests.

### Data Classes

**`WalkForwardWindow`**

| Field              | Type    | Description |
|--------------------|---------|-------------|
| `window_id`        | `int`   | Sequential identifier. |
| `train_start`      | `date`  | Anchor date (always the first trading date). |
| `train_end`        | `date`  | End of expanding training set. |
| `test_start`       | `date`  | First OOS date. |
| `test_end`         | `date`  | Last OOS date. |
| `trained`          | `bool`  | Whether the explicit `fit(...)` phase completed. |
| `oos_return`       | `float` | OOS total return (default `0.0`). |
| `oos_sharpe`       | `float` | OOS annualized Sharpe (default `0.0`). |
| `oos_risk_free_sharpe` | `float` | OOS annualized Sharpe using `risk_free_rate`. |
| `oos_max_drawdown` | `float` | OOS peak-to-trough (default `0.0`). |
| `oos_trades`       | `int`   | Number of OOS trades (default `0`). |
| `oos_observations` | `int`   | Number of OOS daily-return observations. |

**`WalkForwardResult`**

| Field                     | Type                           | Description |
|---------------------------|--------------------------------|-------------|
| `windows`                 | `tuple[WalkForwardWindow, ...]`| All completed windows. |
| `evaluation_window_ids`   | `tuple[int, ...]`              | Non-overlapping OOS subset used for inference. |
| `effective_window_count`  | `int`                          | Count of independent OOS windows used for gating. |
| `mean_oos_return`         | `float`                        | Mean OOS return. |
| `mean_oos_sharpe`         | `float`                        | Mean risk-free-adjusted OOS Sharpe. |
| `aggregate_oos_sharpe`    | `float`                        | Pooled OOS Sharpe from independent daily returns. |
| `worst_oos_drawdown`      | `float`                        | Worst OOS drawdown. |
| `pct_profitable_windows`  | `float`                        | Fraction with return > 0. |
| `sharpe_ci_lower`         | `float`                        | 95 % CI lower bound. |
| `sharpe_ci_upper`         | `float`                        | 95 % CI upper bound. |
| `deflated_sharpe`         | `float`                        | Multiple-testing-aware DSR for the pooled OOS Sharpe. |
| `passes_gate`             | `bool`                         | Overall pass/fail. |
| `gate_reasons`            | `tuple[str, ...]`              | Failure messages (empty if passes). |

### Type Alias

```python
StrategyFactory = type["StrategyProtocol"] | type
```

---

## HypothesisRegistry

`light.research.registry`

### Purpose

Manages the full hypothesis lifecycle with **pre-registration** and enforced
status transitions. Hypotheses are persisted as JSON files with immutable
SHA-256 content hashes for integrity verification.

### Lifecycle State Machine

```
DRAFT → SUBMITTED → PRE_REGISTERED → TESTING → TEST_COMPLETE
    → PROMOTED_TO_PAPER → PROMOTED_TO_LIVE
Any state → CEMETERY
```

`PROMOTED_TO_LIVE` and `CEMETERY` are terminal states.

### Constructor

```python
HypothesisRegistry(
    registry_dir: Path,
) -> None
```

Creates subdirectories:

- `registry_dir/hypotheses/` — `HYP-*.json` files
- `registry_dir/experiments/` — `EXP-*.json` files
- `registry_dir/pre_registrations/` — `PRE-*.json` files

### Required Hypothesis Fields

```
hypothesis_statement, mechanism, null_hypothesis, signal_definition,
instrument_universe, entry_rule, exit_rule, test_plan, kill_criteria,
author, tags
```

### Public Methods

#### `create_hypothesis(hypothesis) → str`

```python
create_hypothesis(
    hypothesis: dict[str, Any],
) -> str
```

Creates a new hypothesis in `DRAFT` status. Auto-assigns `hypothesis_id`
(`"HYP-000001"`), `created_at`, and `updated_at` (ISO-8601 UTC).

**Raises** `ValueError` if any required field is missing.

#### `get_hypothesis(hypothesis_id) → dict`

```python
get_hypothesis(hypothesis_id: str) -> dict[str, Any]
```

**Raises** `FileNotFoundError` if not found.

#### `list_hypotheses(status=None) → list[dict]`

```python
list_hypotheses(
    status: HypothesisStatus | None = None,
) -> list[dict[str, Any]]
```

Returns all hypotheses, optionally filtered by status.

#### `transition_status(hypothesis_id, new_status) → dict`

```python
transition_status(
    hypothesis_id: str,
    new_status: HypothesisStatus,
) -> dict[str, Any]
```

Moves a hypothesis to `new_status` if the transition is valid per the state
graph. Any status may transition to `CEMETERY`. Updates `status` and
`updated_at`, then persists to disk.

**Raises** `ValueError` if the transition is not allowed.

#### `create_experiment(hypothesis_id, backtest_config, walk_forward_config) → str`

```python
create_experiment(
    hypothesis_id: str,
    backtest_config: dict[str, Any],
    walk_forward_config: dict[str, Any],
) -> str
```

Creates an experiment configuration linked to the given hypothesis. Returns
`"EXP-000001"` style IDs.

**Raises** `FileNotFoundError` if hypothesis does not exist.

#### `get_experiment(experiment_id) → dict`

```python
get_experiment(experiment_id: str) -> dict[str, Any]
```

**Raises** `FileNotFoundError` if not found.

#### `pre_register(hypothesis_id) → str`

```python
pre_register(hypothesis_id: str) -> str
```

Locks the hypothesis and creates a pre-registration record:

1. Validates the hypothesis is in `SUBMITTED` status.
2. Transitions to `PRE_REGISTERED`.
3. Computes SHA-256 hash of hypothesis JSON for integrity.
4. Creates `PRE-*.json` with `hypothesis_id`, `locked_at`, `content_hash`.

**Returns** `"PRE-000001"` style ID.

**Raises** `ValueError` if hypothesis is not in `SUBMITTED` status.

#### `compute_file_hash(path) → str`

```python
compute_file_hash(path: Path) -> str
```

SHA-256 hash of file contents — used to verify hypothesis integrity after
pre-registration.

---

## ExperimentTrialLedger

`light.research.trial_ledger`

### Purpose

Persists every governed research trial and every promotion decision that crosses
from research into paper/live strategy lifecycle states. This is the durable
evidence spine for discovery promotion.

### Directory Layout

```
registry_dir/trial_ledger/
├── trials/
│   └── TRL-*.json
└── promotions/
    └── PEV-*.json
```

Trial records include:

- global and per-candidate trial counts
- serialized metric snapshots
- gate reports and failure reasons
- optional experiment fingerprints / metadata

Promotion evidence records include:

- linked trial ID
- target stage (`paper` or `live`)
- hypothesis ID
- copied metric + gate summary
- eligibility / block reason

### Public Methods

#### `record_trial(...) → str`

Persists one evaluated candidate trial and returns a durable `TRL-*` ID.

#### `record_promotion_evidence(...) → str`

Persists a promotion decision tied to a prior trial and returns a durable
`PEV-*` ID.

Genome-search evidence is written as **blocked/quarantined** by default so it
cannot satisfy production promotion validation directly.

#### `validate_promotion_evidence(evidence_id, *, target_stage, hypothesis_id) → dict`

Validates that a durable evidence record:

- targets the requested promotion stage
- is linked to the same hypothesis ID
- remains eligible (not blocked or quarantined)

---

## StrategyRegistry

`light.research.strategy_registry`

### Purpose

Tracks strategies from initial research through deployment to retirement. Each
strategy links to a promoted hypothesis and carries capital allocation metadata.

### Lifecycle State Machine

```
RESEARCH → PAPER → LIVE ⇄ SCALING
                    ↑       ↓
                  DEGRADING → RETIRED
```

`DEGRADING` can recover back to `LIVE`. `RETIRED` is terminal.

### Constructor

```python
StrategyRegistry(
    registry_dir: Path | str = "registry",
) -> None
```

Creates or opens `registry_dir/strategies/` and the shared
`registry_dir/trial_ledger/` used to validate promotion evidence.

### Public Methods

#### `create_strategy(hypothesis_id, strategy_class, config, ...) → str`

```python
create_strategy(
    hypothesis_id: str,
    strategy_class: str,
    config: dict[str, Any],
    author: str = "system",
    capital_allocation: float = 0.0,
) -> str
```

Creates a new strategy in `RESEARCH` phase. Returns `"STR-000001"` style IDs.

| Parameter            | Description |
|----------------------|-------------|
| `hypothesis_id`     | Must start with `"HYP-"`. |
| `strategy_class`    | Python class path (e.g., `"my_module.MyStrategy"`). |
| `config`            | Strategy-specific parameter dict. |
| `author`            | Creator name. |
| `capital_allocation`| Initial capital in INR. |

Auto-generated fields: `lifecycle` (RESEARCH), `promotion_evidence`
(`{"paper": None, "live": None}`), `deployment_date` (None), `created_at`,
`updated_at`, `notes`.

**Raises** `ValueError` if `hypothesis_id` does not start with `"HYP-"`.

#### `get_strategy(strategy_id) → dict`

```python
get_strategy(strategy_id: str) -> dict[str, Any]
```

**Raises** `FileNotFoundError` if not found.

#### `list_strategies(lifecycle=None) → list[dict]`

```python
list_strategies(
    lifecycle: StrategyLifecycle | None = None,
) -> list[dict[str, Any]]
```

Returns all strategies, optionally filtered by lifecycle stage.

#### `transition_lifecycle(strategy_id, new_stage) → dict`

```python
transition_lifecycle(
    strategy_id: str,
    new_stage: StrategyLifecycle,
    *,
    promotion_evidence_id: str | None = None,
) -> dict[str, Any]
```

Moves strategy to `new_stage` if valid. When transitioning to `LIVE`, sets
`deployment_date` to the current UTC timestamp.

Transitions to `PAPER` and `LIVE` also require a stage-matched durable
promotion evidence record validated through `ExperimentTrialLedger`.

**Raises** `ValueError` if the transition is not allowed or evidence is
missing/invalid.

#### `update_capital(strategy_id, new_allocation) → dict`

```python
update_capital(
    strategy_id: str,
    new_allocation: float,
) -> dict[str, Any]
```

Updates `capital_allocation` and `updated_at`; persists to disk.

---

## FeatureStore

`light.research.feature_store`

### Purpose

Pre-computed feature library with **versioned Parquet caching**. Features are
computed once and cached; cache validity is determined by a composite key of
`code_hash` (SHA-256 of the function source) and `data_hash` (SHA-256 of the
full input fingerprint: columns, dtypes, and per-row hashes from
`pandas.util.hash_pandas_object`). This guarantees reproducibility — if either
the code or any row in the data changes, the cache is invalidated and the
feature is recomputed.

### Directory Layout

```
data/features/
├── catalog.json
└── {feature_name}/
    └── data.parquet
```

### Constructor

```python
FeatureStore(
    data_dir: Path | str = "data/features",
) -> None
```

Creates `data_dir` if it does not exist; initialises an empty registry.

### Public Methods

#### `register_feature(name, func, description, dependencies) → None`

```python
register_feature(
    name: str,
    func: FeatureFunc,
    description: str = "",
    dependencies: list[str] | None = None,
) -> None
```

Registers a feature computation function. Computes `code_hash` via SHA-256 of
the function's source code.

**`FeatureFunc` signature:**

```python
def feature_func(ohlcv: pd.DataFrame) -> pd.DataFrame:
    # Input:  symbol, date, open, high, low, close, volume
    # Output: symbol, date, {feature_name}
    ...
```

#### `compute_feature(name, ohlcv, *, as_of=None, window_end=None, force=False) → DataFrame`

```python
compute_feature(
    name: str,
    ohlcv: pd.DataFrame,
    *,
    as_of: date | None = None,
    window_end: date | None = None,
    force: bool = False,
) -> pd.DataFrame
```

Computes (or retrieves from cache) a registered feature.

Feature computation now requires an explicit right-edge temporal boundary:

- `as_of` lets `FeatureStore` take a larger frame and filter it down to rows
  with `date <= as_of` before the feature function runs.
- `window_end` asserts that the caller has already provided a bounded input
  window and asks `FeatureStore` to reject any future rows beyond that date.

Passing neither boundary, or both at once, raises `DataError`.

**Cache logic:**

1. If `force=False`, check cache using `(code_hash, data_hash)`.
2. Cache hit with matching hashes → return cached DataFrame.
3. Otherwise → recompute, validate output, cache as Parquet, update catalog.

The `data_hash` is computed on the normalized, boundary-respecting input frame
rather than the raw caller frame, so rows beyond `as_of` do not affect cache
identity or feature values.

Output must include `symbol` and `date` columns; rows beyond the chosen
boundary are rejected with `DataError`.

**Raises** `DataNotFoundError` if the feature is not registered.

#### `compute_feature_as_of(name, ohlcv, as_of, *, force=False) → DataFrame`

```python
compute_feature_as_of(
    name: str,
    ohlcv: pd.DataFrame,
    as_of: date,
    *,
    force: bool = False,
) -> pd.DataFrame
```

Convenience wrapper for point-in-time-safe feature computation from a larger
historical frame.

#### `compute_feature_window(name, ohlcv, *, window_end, force=False) → DataFrame`

```python
compute_feature_window(
    name: str,
    ohlcv: pd.DataFrame,
    *,
    window_end: date,
    force: bool = False,
) -> pd.DataFrame
```

Convenience wrapper for caller-sliced, already-windowed input.

#### `get_feature(name, symbols, start_date, end_date) → DataFrame`

```python
get_feature(
    name: str,
    symbols: list[str],
    start_date: date,
    end_date: date,
) -> pd.DataFrame
```

Retrieves a pre-computed feature filtered by symbol list and date range.
Loads all `.parquet` files from the feature directory, concatenates, filters,
and sorts by `(symbol, date)`.

**Raises** `DataNotFoundError` if the feature directory or matching data is not
found.

#### `list_features() → list[dict]`

```python
list_features() -> list[dict[str, Any]]
```

Returns catalog metadata for every registered feature: `name`, `description`,
`code_hash`, `data_hash`, `row_count`, `dependencies`, `computed_through`, and
`updated_at`.

#### `invalidate(name) → bool`

```python
invalidate(name: str) -> bool
```

Removes cached Parquet files and the catalog entry for the named feature.
Returns `True` if invalidated, `False` if the feature was not found.

### Built-in Features

#### `momentum_returns(ohlcv, period=252, skip=21) → DataFrame`

Momentum skipping the most recent month (avoids short-term reversal).

**Formula:** `close[t − skip] / close[t − period] − 1`

Output columns: `[symbol, date, momentum]`.

#### `realized_volatility(ohlcv, window=20) → DataFrame`

Annualized volatility of log returns.

**Formula:** `std(log_returns) × √252`

Output columns: `[symbol, date, volatility]`.

### Supporting Types

**`FeatureDefinition`** — metadata holder (`__slots__`):

| Attribute      | Type           |
|----------------|----------------|
| `name`         | `str`          |
| `func`         | `FeatureFunc`  |
| `description`  | `str`          |
| `code_hash`    | `str`          |
| `dependencies` | `list[str]`    |

**Type alias:**

```python
FeatureFunc = Callable[[pd.DataFrame], pd.DataFrame]
```

---

## PostmortemRegistry

`light.research.postmortem`

### Purpose

Stores **structured post-trade analysis documents** for learning from trade
sequences. Each postmortem captures what happened, why, and what to do
differently. Files are persisted as JSON in `registry/postmortems/`.

### Constructor

```python
PostmortemRegistry(
    registry_dir: Path | str = "registry",
) -> None
```

Creates or opens `registry_dir/postmortems/`.

### Public Methods

#### `create_postmortem(...) → str`

```python
create_postmortem(
    strategy_id: str,
    title: str,
    summary: str,
    trades: list[dict[str, Any]],
    lessons_learned: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
    tags: list[str] | None = None,
) -> str
```

Creates a new postmortem. Returns `"PM-000001"` style IDs.

| Parameter         | Description |
|-------------------|-------------|
| `strategy_id`     | Must start with `"STR-"`. |
| `title`           | Short descriptive title. |
| `summary`         | Narrative of what happened. |
| `trades`          | List of trade records (`symbol`, `side`, `pnl`, …). |
| `lessons_learned` | Takeaway strings (default `[]`). |
| `metrics`         | Quantitative metrics dict (default `{}`). |
| `tags`            | Free-form categorisation tags (default `[]`). |

**Raises** `ValueError` if `strategy_id` does not start with `"STR-"`.

#### `get_postmortem(postmortem_id) → dict`

```python
get_postmortem(postmortem_id: str) -> dict[str, Any]
```

**Raises** `DataNotFoundError` if not found.

#### `list_postmortems(strategy_id=None) → list[dict]`

```python
list_postmortems(
    strategy_id: str | None = None,
) -> list[dict[str, Any]]
```

Returns all postmortems, optionally filtered by strategy.

#### `add_lesson(postmortem_id, lesson) → dict`

```python
add_lesson(
    postmortem_id: str,
    lesson: str,
) -> dict[str, Any]
```

Appends a lesson to the `lessons_learned` list and persists to disk.

**Raises** `DataNotFoundError` if not found.

#### `search(query) → list[dict]`

```python
search(query: str) -> list[dict[str, Any]]
```

Case-insensitive text search across `title` and `summary` fields.

---

## ResearchDashboard

`light.dashboard.research`

### Purpose

Pure-function layer for generating structured report data consumable by any
frontend (Streamlit, web dashboard, notebooks). All methods are `@staticmethod`;
the class holds no state.

### Static Methods

#### `equity_curve_data(result) → list[dict]`

```python
@staticmethod
equity_curve_data(
    result: BacktestResult,
) -> list[dict[str, object]]
```

Converts an equity curve to plottable format with running drawdown.

```python
[{"date": date, "equity": float, "drawdown": float}, ...]
```

`drawdown` is `(equity − peak) / peak`, maintaining a running high-water mark.

#### `monthly_returns_grid(result) → dict`

```python
@staticmethod
monthly_returns_grid(
    result: BacktestResult,
) -> dict[int, dict[int, float]]
```

Builds a year → month → return matrix from `result.monthly_returns`.

```python
{2023: {1: 0.05, 2: -0.02, ...}, 2024: {...}}
```

#### `trade_summary(result) → dict`

```python
@staticmethod
trade_summary(
    result: BacktestResult,
) -> dict[str, object]
```

Summary statistics from trade records:

| Key            | Type    | Description |
|----------------|---------|-------------|
| `total_trades` | `int`   | Number of trades. |
| `win_rate`     | `float` | Fraction with positive PnL. |
| `avg_pnl`      | `float` | Mean gross value. |
| `best_trade`   | `float` | Maximum gross value. |
| `worst_trade`  | `float` | Minimum gross value. |

Returns zeros when there are no trades.

#### `drawdown_series(result) → list[dict]`

```python
@staticmethod
drawdown_series(
    result: BacktestResult,
) -> list[dict[str, object]]
```

Extracts the drawdown time-series from the equity curve.

```python
[{"date": date, "drawdown": float}, ...]
```

#### `rolling_sharpe(daily_returns, window=252) → list[dict]`

```python
@staticmethod
rolling_sharpe(
    daily_returns: list[tuple[date, float]],
    window: int = 252,
) -> list[dict[str, object]]
```

Rolling annualized Sharpe ratio over a sliding window.

**Formula:** `(mean_return / std_return) × √252`

Default window is 252 trading days (≈ 1 year). Returns an empty list when
fewer than `window` data points are available.

```python
[{"date": date, "sharpe": float}, ...]
```
