<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Portfolio, Safety & Observability Modules

---

## Table of Contents

- [MultiStrategyPortfolio](#multistrategyportfolio) — `light.portfolio.multi_strategy`
- [HealthScorer](#healthscorer) — `light.portfolio.health_scoring`
- [ExposureMonitor](#exposuremonitor) — `light.portfolio.exposure_monitor`
- [VolatilityTargeter](#volatilitytargeter) — `light.portfolio.volatility_targeting`
- [KillSwitch](#killswitch) — `light.safety.kill_switch`
- [CircuitBreaker](#circuitbreaker) — `light.safety.circuit_breaker`
- [TelegramClient & AlertDispatcher](#telegramclient--alertdispatcher) — `light.alerts.telegram`
- [ExecutionDashboard](#executiondashboard) — `light.dashboard.execution`
- [MetricsCollector, StructuredLogger, HealthChecker](#metricscollector-structuredlogger-healthchecker) — `light.observability.metrics`

---

## MultiStrategyPortfolio

**Module:** `light.portfolio.multi_strategy`

Manages multiple strategies running in parallel with independent capital
allocation, per-strategy **NAV-based** accounting, grouped option-leg research
sleeves, and high-water-mark drawdown tracking. In research/backtest mode the
portfolio can also aggregate signed option Greeks from supplied per-contract
snapshots.

### Supporting Types

#### `PortfolioError`

Exception class for portfolio management errors. Extends `LightError`.

#### `StrategyAllocation` (dataclass)

Tracks capital allocation and performance for a single strategy.

| Attribute | Type | Description |
|---|---|---|
| `strategy_id` | `str` | Unique strategy identifier |
| `allocation_pct` | `float` | Fraction of total capital (0, 1] |
| `max_drawdown` | `float` | Maximum allowed drawdown as fraction (0, 1] |
| `capital_base` | `float` | Capital baseline used for PnL comparisons |
| `current_equity` | `float` | Current equity value |
| `peak_equity` | `float` | Peak equity reached (high-water mark) |
| `trades` | `list[TradeRecord]` | Trade history (default: empty) |

### Constructor

```python
MultiStrategyPortfolio(total_capital: float) -> None
```

| Parameter | Type | Description |
|---|---|---|
| `total_capital` | `float` | Total portfolio capital (must be positive) |

Raises `PortfolioError` if `total_capital ≤ 0`.

### Properties

| Property | Type | Description |
|---|---|---|
| `total_capital` | `float` | Total portfolio capital (read-only) |

### Public Methods

#### `add_strategy`

```python
add_strategy(strategy_id: str, allocation_pct: float, max_drawdown: float) -> None
```

Register a strategy with a capital allocation percentage. Validates that total
allocation does not exceed 100 %. Initialises a dedicated shared ledger and the
strategy sleeve NAV at the allocated amount. Raises `PortfolioError` for
invalid parameters or duplicate strategy IDs.

#### `get_allocation`

```python
get_allocation(strategy_id: str) -> StrategyAllocation
```

Return allocation details for a strategy. Raises `PortfolioError` if the strategy is not found.

#### `record_trade`

```python
record_trade(strategy_id: str, trade: TradeRecord) -> None
```

Record a trade and update strategy sleeve NAV through the shared ledger. BUY
does **not** treat inventory as a drawdown: equity remains `cash + market
value`, so opening a position at its fill price only reduces NAV by explicit
costs. `position_group_id` on the incoming `TradeRecord` is preserved so
multi-leg spreads can stay grouped inside the sleeve ledger. Peak equity
tracking updates automatically.

#### `mark_to_market`

```python
mark_to_market(strategy_id: str, prices: dict[str, float]) -> None
```

Mark a strategy sleeve to market using supplied prices and refresh sleeve NAV
and drawdown state.

#### `get_strategy_pnl`

```python
get_strategy_pnl(strategy_id: str) -> float
```

Return net PnL for the strategy (`current_equity - capital_base`).

#### `get_portfolio_summary`

```python
get_portfolio_summary() -> dict[str, object]
```

Return a portfolio-wide summary including `total_capital`, `total_equity`,
`total_pnl`, and a per-strategy breakdown containing `allocation_pct`,
`capital_base`, `current_equity`, `cash`, `position_value`, `realized_pnl`,
`unrealized_pnl`, `pnl`, `num_trades`, `open_positions`, `position_groups`, and
`drawdown_breached`.

#### `get_strategy_option_greeks`

```python
get_strategy_option_greeks(
    strategy_id: str,
    greeks_by_instrument: dict[str, OptionGreeksSnapshot],
) -> PortfolioGreeks
```

Aggregate signed option Greeks for one strategy sleeve from externally supplied
per-contract snapshots keyed by `instrument_key`. Missing snapshots fail
explicitly with `PortfolioError`.

#### `rebalance_allocations`

```python
rebalance_allocations(new_allocations: dict[str, float]) -> None
```

Update allocation percentages for existing strategies. All keys must refer to
registered strategies and the new total must not exceed 1.0. Flat strategies
with no trade history are reseeded to the new allocation cash; strategies with
existing trade history keep their current NAV and only update target-allocation
metadata.

#### `check_strategy_drawdown`

```python
check_strategy_drawdown(strategy_id: str) -> bool
```

Returns `True` if the strategy has exceeded its configured `max_drawdown`. Drawdown is computed as `(peak_equity − current_equity) / peak_equity`. Returns `False` if `peak_equity ≤ 0`.

### Design Notes

- Each strategy is tracked independently with a dedicated shared ledger.
- Research/backtest sleeves opt into signed positions so credit spreads and
  grouped short option legs can be represented safely away from live execution.
- Allocation summation uses a tolerance of `1e-9` for floating-point comparisons.
- Drawdown is measured on sleeve NAV, not cash-after-trade flows.

---

## HealthScorer

**Module:** `light.portfolio.health_scoring`

Computes a composite 0–100 health score for a strategy across four weighted dimensions: **Performance**, **Risk**, **Stability**, and **Execution**.

### Supporting Types

#### `HealthDimension` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `name` | `str` | Dimension name (e.g. `"performance"`) |
| `score` | `float` | 0–100 score |
| `weight` | `float` | Weight in composite calculation |
| `details` | `str` | Human-readable explanation |

#### `HealthReport` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `strategy_id` | `str` | Strategy identifier |
| `composite_score` | `float` | 0–100 overall score |
| `status` | `str` | `"HEALTHY"`, `"WARNING"`, or `"CRITICAL"` |
| `dimensions` | `tuple[HealthDimension, ...]` | Individual dimension scores |

#### `HealthConfig` (frozen dataclass)

| Attribute | Default | Description |
|---|---|---|
| `performance_weight` | `0.30` | Weight for performance dimension |
| `risk_weight` | `0.25` | Weight for risk dimension |
| `stability_weight` | `0.25` | Weight for stability dimension |
| `execution_weight` | `0.20` | Weight for execution dimension |
| `healthy_threshold` | `70.0` | Score ≥ this → `HEALTHY` |
| `warning_threshold` | `40.0` | Score ≥ this → `WARNING` |
| `target_sharpe` | `1.0` | Sharpe ratio target |
| `max_sharpe_score` | `3.0` | Sharpe value that maps to 100 |
| `max_acceptable_drawdown` | `0.20` | Drawdown threshold for scoring |
| `max_acceptable_volatility` | `0.25` | Volatility threshold for scoring |
| `min_positive_months_pct` | `0.55` | Min fraction of profitable months |
| `max_acceptable_slippage_bps` | `20.0` | Max acceptable slippage in bps |

### Constructor

```python
HealthScorer(config: HealthConfig | None = None) -> None
```

Uses a default `HealthConfig` when `config` is `None`.

### Public Methods

#### `score`

```python
score(
    strategy_id: str,
    daily_returns: list[float],
    monthly_returns: dict[str, float] | None = None,
    max_drawdown: float = 0.0,
    avg_slippage_bps: float = 0.0,
    fill_rate: float = 1.0,
) -> HealthReport
```

Compute the composite health score.

| Dimension | Inputs | Scoring Logic |
|---|---|---|
| **Performance** | `daily_returns` | Annualised Sharpe ratio. Returns 50.0 if fewer than 5 data points. Maps Sharpe 0 → 25, target → 75, max → 100. |
| **Risk** | `daily_returns`, `max_drawdown` | 50/50 blend of drawdown and volatility scores. Each maps 0 → 100, max → 50, 2× max → 0. |
| **Stability** | `daily_returns`, `monthly_returns` | Percentage of profitable months (prefers monthly data; falls back to daily consistency). |
| **Execution** | `avg_slippage_bps`, `fill_rate` | Slippage and fill-rate sub-scores averaged. |

### Design Notes

- Frozen dataclasses guarantee report immutability.
- Insufficient data returns a neutral score of 50.0 instead of failing.
- Weights sum to 1.0 for a normalised composite.

---

## ExposureMonitor

**Module:** `light.portfolio.exposure_monitor`

Tracks gross, net, per-sector, and per-stock exposure as a percentage of equity and detects limit breaches.

### Supporting Types

#### `ExposureBreach` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `breach_type` | `str` | `"gross_exposure"`, `"net_exposure"`, `"single_stock"`, or `"sector_exposure"` |
| `limit` | `float` | Configured limit |
| `actual` | `float` | Actual value that breached the limit |
| `details` | `str` | Human-readable description |

#### `ExposureReport` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `gross_exposure` | `float` | Sum of absolute position values |
| `net_exposure` | `float` | Sum of signed position values |
| `gross_pct` | `float` | Gross exposure as % of equity |
| `net_pct` | `float` | Net exposure as % of equity |
| `sector_exposures` | `dict[str, float]` | Per-sector exposure % |
| `breaches` | `tuple[ExposureBreach, ...]` | All detected breaches |

### Constructor

`ExposureMonitor` is a dataclass with the following configurable limits:

| Attribute | Default | Description |
|---|---|---|
| `max_gross_pct` | `1.5` | Max gross exposure (150 % of equity) |
| `max_net_pct` | `0.5` | Max absolute net exposure (50 % of equity) |
| `max_single_stock_pct` | `0.10` | Max single-stock exposure (10 % of equity) |
| `max_sector_pct` | `None` | Optional per-sector cap |

### Public Methods

#### `set_sector_map`

```python
set_sector_map(mapping: dict[str, str]) -> None
```

Set the symbol → sector mapping used for sector exposure calculations.

#### `check_exposure`

```python
check_exposure(positions: list[Position], total_equity: float) -> ExposureReport
```

Compute all exposure metrics and detect limit breaches. Returns an `ExposureReport` containing gross/net values, percentages, sector breakdowns, and any detected breaches.

#### `get_sector_exposure`

```python
get_sector_exposure(positions: list[Position], total_equity: float) -> dict[str, float]
```

Compute per-sector exposure as a fraction of total equity. Symbols without a sector mapping are grouped under `"Unknown"`.

### Design Notes

- Per-sector mapping is optional and can be set dynamically at runtime.
- Division-by-zero is handled gracefully (returns 0.0 exposure).
- All breaches are collected and returned together; the method does not short-circuit.

---

## VolatilityTargeter

**Module:** `light.portfolio.volatility_targeting`

Scales position sizes so that realised portfolio volatility tracks a target annualised level.

### Constructor

```python
VolatilityTargeter(
    target_vol: float = 0.12,
    lookback: int = 20,
    max_leverage: float = 2.0,
) -> None
```

| Parameter | Default | Description |
|---|---|---|
| `target_vol` | `0.12` | Annualised volatility target (e.g. 12 %) |
| `lookback` | `20` | Number of daily returns for the volatility estimate |
| `max_leverage` | `2.0` | Upper bound on the position scalar |

Raises `ValueError` for invalid parameters.

### Properties

| Property | Type | Description |
|---|---|---|
| `target_vol` | `float` | Annualised volatility target (read-only) |
| `lookback` | `int` | Estimation window size (read-only) |
| `max_leverage` | `float` | Maximum allowed scalar (read-only) |

### Public Methods

#### `realized_volatility`

```python
realized_volatility(returns: list[float], annualize: bool = True) -> float
```

Compute close-to-close realised volatility over the lookback window using sample standard deviation (`ddof=1`). Annualises by multiplying by `√252` when `annualize=True`.

#### `compute_position_scalar`

```python
compute_position_scalar(returns: list[float]) -> float
```

Derive the scalar that maps a base position size to a vol-targeted size.

| Condition | Return Value |
|---|---|
| Fewer than `lookback` returns | `1.0` (insufficient data) |
| Realised volatility ≤ 0 | `max_leverage` |
| Otherwise | `min(target_vol / realized_vol, max_leverage)` |

#### `scale_quantity`

```python
scale_quantity(base_quantity: int, returns: list[float]) -> int
```

Apply the vol-targeting scalar to a base position size. The result is clamped to `≥ 0` and truncated to an integer.

### Design Notes

- Annualisation assumes 252 trading days per year.
- Returns `1.0` when data is insufficient for a graceful degradation path.
- `max_leverage` acts as a safety ceiling to prevent extreme scaling.

---

## KillSwitch

**Module:** `light.safety.kill_switch`

Emergency mechanism that flattens all positions within 30 seconds using market orders, with persistent on-disk state that survives process restarts.

### Supporting Types

#### `KillSwitchResult` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `status` | `str` | `"ACTIVATED"` or `"FAILED"` |
| `timestamp` | `datetime` | Activation time |
| `reason` | `str` | Activation reason |
| `initiated_by` | `str` | User or `"system"` |
| `orders_cancelled` | `int` | Open orders cancelled |
| `positions_closed` | `int` | Positions closed |
| `errors` | `list[str]` | Errors encountered during activation |

### Constructor

```python
KillSwitch(
    broker: BrokerInterfaceProtocol,
    state_dir: Path | None = None,
    override_secret: str | None = None,
    order_manager: Any | None = None,
    audit_log: DurableAuditLog | None = None,
) -> None
```

| Parameter | Default | Description |
|---|---|---|
| `broker` | — | Broker for order placement and cancellation |
| `state_dir` | `Path("data")` | Directory for state persistence |
| `override_secret` | `None` | Explicit secret used for override code generation; constructor fails closed if omitted |
| `order_manager` | `None` | Optional order tracker used to cancel locally tracked active orders first |
| `audit_log` | `None` | Optional durable audit sink for trigger/deactivate events |

### Public Methods

#### `trigger`

```python
trigger(reason: str, initiated_by: str = "system") -> KillSwitchResult
```

Activate the kill switch. Execution sequence:

1. Check if already active (raises `ExecutionError` if so).
2. Cancel all tracked open orders.
3. Retrieve all positions from the broker.
4. Place MARKET close orders (opposite side) for every position.
5. Persist state to disk.
6. Append a durable kill-switch activation event if configured.
7. Log the full activation record.

Returns a `KillSwitchResult` summarising the outcome.

#### `is_active`

```python
is_active() -> bool
```

Check whether the kill switch is currently active (reads from disk).

#### `deactivate`

```python
deactivate(override_code: str) -> None
```

Deactivate the kill switch. The override code is `sha256(override_secret + YYYY-MM-DD).hexdigest()[:16]` and rotates daily. Raises `ValueError` if the code is incorrect.

#### `generate_override_code`

```python
generate_override_code() -> str
```

Generate today's valid 16-character hex override code.

#### `get_state`

```python
get_state() -> dict[str, Any]
```

Return the current persisted state dictionary.

### Design Notes

- State persists to disk so the kill switch survives process restarts.
- Trigger and deactivation can also be written to the shared durable audit log for postmortem reconstruction.
- Trading is blocked once active until explicitly deactivated.
- Daily override code rotation provides security without complex distribution.
- Errors are collected and returned rather than aborting the process mid-execution.

---

## CircuitBreaker

**Module:** `light.safety.circuit_breaker`

Monitors portfolio drawdown from peak equity and triggers protective actions across three escalating levels.

### Supporting Types

#### `CircuitBreakerLevel` (str enum)

| Level | Trigger | Action |
|---|---|---|
| `NORMAL` | Drawdown below Level 1 threshold | No restrictions |
| `LEVEL_1` | `drawdown_level1_pct` exceeded | Reduce position sizes by 50 % |
| `LEVEL_2` | `drawdown_level2_pct` exceeded | Stop all new entries |
| `KILL` | `drawdown_kill_switch_pct` exceeded | Full position close |

#### `CircuitBreakerState` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `level` | `CircuitBreakerLevel` | Current level |
| `drawdown_pct` | `float` | Drawdown percentage from peak |
| `peak_equity` | `float` | High-water mark |
| `current_equity` | `float` | Current equity |
| `triggered_at` | `datetime \| None` | Time first triggered (`None` if `NORMAL`) |

### Constructor

```python
CircuitBreaker(risk_config: RiskConfig) -> None
```

Accepts a `RiskConfig` object containing the drawdown thresholds for each level.

### Public Methods

#### `update`

```python
update(current_equity: float) -> CircuitBreakerState
```

Feed the latest equity value. Internally tracks the high-water mark, computes drawdown percentage, and transitions between levels. Returns a `CircuitBreakerState` snapshot.

#### `reset`

```python
reset(new_peak: float | None = None) -> None
```

Reset the circuit breaker to `NORMAL`. Optionally set a new peak equity. Clears `triggered_at`.

#### `can_open_new_position`

```python
can_open_new_position() -> bool
```

Returns `True` at `NORMAL` or `LEVEL_1`; `False` at `LEVEL_2` or `KILL`.

#### `position_size_multiplier`

```python
position_size_multiplier() -> float
```

| Level | Multiplier |
|---|---|
| `NORMAL` | `1.0` |
| `LEVEL_1` | `0.5` |
| `LEVEL_2` / `KILL` | `0.0` |

#### `get_state`

```python
get_state() -> CircuitBreakerState
```

Return the current circuit breaker state snapshot.

### Design Notes

- Level determination checks the most severe threshold first (`KILL → LEVEL_2 → LEVEL_1 → NORMAL`).
- `triggered_at` is recorded on the first transition away from `NORMAL` and cleared on recovery.
- Drawdown formula: `(peak − current) / peak × 100`.

---

## TelegramClient & AlertDispatcher

**Module:** `light.alerts.telegram`

Sends trading alerts via the Telegram Bot API with rate limiting, batching of low-priority messages, and semantic dispatch methods.

### Supporting Types

#### `Alert` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `level` | `AlertLevel` | `CRITICAL`, `WARNING`, or `INFO` |
| `category` | `str` | Alert category (e.g. `"KILL_SWITCH"`, `"TRADE"`) |
| `message` | `str` | Alert message |
| `context` | `dict[str, Any]` | Additional context data (default: empty) |
| `timestamp` | `datetime` | Alert time (default: UTC now) |

### TelegramClient

#### Constructor

```python
TelegramClient(
    bot_token: str,
    chat_id: str,
    *,
    rate_limit_per_sec: int = 30,
    batch_interval_sec: int = 3600,
    http_sender: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
) -> None
```

| Parameter | Default | Description |
|---|---|---|
| `bot_token` | — | Telegram bot token |
| `chat_id` | — | Target chat ID |
| `rate_limit_per_sec` | `30` | Sliding-window API rate limit |
| `batch_interval_sec` | `3600` | Auto-flush interval for INFO alerts (seconds) |
| `http_sender` | `None` | Custom HTTP sender for testing/injection |

#### Public Methods

##### `send_alert`

```python
send_alert(alert: Alert) -> bool
```

Send an alert. **CRITICAL** and **WARNING** alerts are delivered immediately with emoji and Markdown formatting. **INFO** alerts are queued and auto-flushed after `batch_interval_sec`. Returns `True` on success.

##### `flush_batch`

```python
flush_batch() -> bool
```

Force-send all queued INFO alerts as a single summary message. Clears the queue and resets the batch timer.

##### `send_raw`

```python
send_raw(text: str) -> bool
```

Send a raw text message (useful for command responses or status checks).

#### Properties

| Property | Type | Description |
|---|---|---|
| `pending_batch_count` | `int` | Number of INFO alerts waiting to be flushed |

#### Design Notes

- Sliding-window rate limiter (1-second window) respects Telegram API limits.
- INFO batching reduces message volume; CRITICAL/WARNING bypass the queue for rapid response.
- Custom `http_sender` enables dependency injection in tests.

### AlertDispatcher

Routes system events to appropriately-levelled Telegram alerts through semantic convenience methods.

#### Constructor

```python
AlertDispatcher(client: TelegramClient) -> None
```

#### Public Methods

| Method | Level | Description |
|---|---|---|
| `on_kill_switch(reason, positions_closed)` | CRITICAL | Kill switch activated |
| `on_broker_outage(error)` | CRITICAL | Broker connection lost |
| `on_order_rejected(order_id, reason)` | WARNING | Order rejected |
| `on_risk_limit_breached(rule, current, limit)` | WARNING | Risk limit breached (includes current and limit in context) |
| `on_reconciliation_mismatch(expected, actual)` | WARNING | Position reconciliation mismatch |
| `on_daily_pnl(pnl, return_pct)` | INFO | Daily PnL summary |
| `on_trade_executed(symbol, side, qty, price)` | INFO | Trade execution notification |

All methods return `bool` indicating delivery success.

---

## ExecutionDashboard

**Module:** `light.dashboard.execution`

Pure-function utility class that generates execution and portfolio monitoring data (positions, PnL, risk summary) consumable by any frontend. All outputs are JSON-serialisable dicts and lists.

### Public Static Methods

#### `position_summary`

```python
position_summary(
    positions: list[Position],
    prices: dict[str, float],
) -> list[dict[str, object]]
```

Summarise each position against live prices. Falls back to `position.current_price` when a symbol is absent from `prices`.

**Returned fields per position:**

| Field | Description |
|---|---|
| `symbol` | Position symbol |
| `quantity` | Position quantity |
| `avg_price` | Average entry price |
| `current_price` | Live price |
| `market_value` | `quantity × current_price` |
| `unrealized_pnl` | `quantity × (current_price − avg_price)` |
| `pnl_pct` | `unrealized_pnl / cost_basis × 100` |

#### `order_history`

```python
order_history(trades: list[TradeRecord]) -> list[dict[str, object]]
```

Flatten trade records into a tabular format with fields: `trade_date`, `symbol`, `side`, `quantity`, `price`, `gross_value`, `net_value`, `total_cost`, `signal_date`, `strategy_id`, `reason`.

#### `daily_pnl`

```python
daily_pnl(equity_curve: list[tuple[date, float]]) -> list[dict[str, object]]
```

Compute daily and cumulative PnL from an equity curve. Returns dicts with `date`, `pnl` (daily change; 0 for the first day), and `cumulative_pnl`.

#### `risk_summary`

```python
risk_summary(
    positions: list[Position],
    total_equity: float,
) -> dict[str, object]
```

Compute portfolio-level risk metrics:

| Field | Description |
|---|---|
| `gross_exposure` | Sum of absolute position values |
| `net_exposure` | Sum of signed position values |
| `concentration_pct` | Largest position as % of gross exposure |
| `number_of_positions` | Total position count |

#### `cost_breakdown`

```python
cost_breakdown(trades: list[TradeRecord]) -> dict[str, object]
```

Aggregate transaction costs across all trades. Returns: `brokerage`, `stt`, `exchange_txn_fee`, `gst`, `stamp_duty`, `sebi_fee`, `total`. Supports India-specific transaction taxes (STT, GST, SEBI fee, stamp duty).

### Design Notes

- Pure functions with no side effects enable easy testing and composition.
- Price lookup with fallback to last known price gracefully handles missing market data.

---

## MetricsCollector, StructuredLogger, HealthChecker

**Module:** `light.observability.metrics`

Metrics collection, structured logging, and health aggregation for Grafana / TimescaleDB / Loki integration.

### Supporting Types

#### `MetricType` (enum)

| Value | Description |
|---|---|
| `COUNTER` | Monotonically increasing value |
| `GAUGE` | Arbitrary point-in-time value |
| `HISTOGRAM` | Distribution of values |

#### `SystemStatus` (enum)

| Value | Description |
|---|---|
| `HEALTHY` | All systems nominal |
| `DEGRADED` | Partial issues detected |
| `CRITICAL` | Severe issues requiring attention |

#### `MetricPoint` (frozen dataclass)

| Attribute | Type | Description |
|---|---|---|
| `name` | `str` | Metric name |
| `value` | `float` | Metric value |
| `metric_type` | `MetricType` | Classification |
| `labels` | `dict[str, str]` | Dimensional labels (default: empty) |
| `timestamp` | `datetime` | Observation time (default: UTC now) |

#### `StrategyMetricsSnapshot` (frozen dataclass)

Fields: `strategy_id`, `pnl`, `return_pct`, `sharpe`, `max_drawdown`, `win_rate`, `trade_count`, `timestamp`.

#### `ExecutionMetricsSnapshot` (frozen dataclass)

Fields: `orders_submitted`, `orders_filled`, `orders_rejected`, `avg_fill_latency_ms`, `avg_slippage_bps`, `broker_errors`, `fill_rate_pct`, `timestamp`.

#### `SystemHealthSnapshot` (frozen dataclass)

Fields: `status`, `uptime_seconds`, `active_strategies`, `open_positions`, `pending_orders`, `broker_connected`, `kill_switch_active`, `last_reconciliation_clean`, `timestamp`.

### MetricsCollector

Collects and aggregates counter, gauge, and histogram metrics.

#### Constructor

```python
MetricsCollector() -> None
```

#### Counter Methods

```python
increment(name: str, value: float = 1.0, **labels: str) -> None
get_counter(name: str, **labels: str) -> float
```

Increment or retrieve a counter metric. Labels are included in the key for multi-dimensional tracking.

#### Gauge Methods

```python
set_gauge(name: str, value: float, **labels: str) -> None
get_gauge(name: str, **labels: str) -> float | None
```

Set or retrieve a gauge value.

#### Histogram Methods

```python
observe(name: str, value: float, **labels: str) -> None
get_histogram_stats(name: str, **labels: str) -> dict[str, float]
```

Record an observation or retrieve summary statistics (`count`, `sum`, `min`, `max`, `avg`). Returns zeros when no observations exist.

#### Export Methods

```python
export_json() -> list[dict[str, Any]]
flush_to_file(path: Path) -> int
reset() -> None
```

| Method | Description |
|---|---|
| `export_json` | Export all collected points as JSON-serialisable dicts (includes `name`, `value`, `type`, `labels`, `timestamp`). |
| `flush_to_file` | Write metrics to a JSONL file and clear the buffer. Returns the number of points written. |
| `reset` | Clear all collected metrics. |

#### Properties

| Property | Type | Description |
|---|---|---|
| `uptime_seconds` | `float` | Time since collector creation |
| `point_count` | `int` | Number of collected points |

### StructuredLogger

Emits structured JSON log lines suitable for Loki ingestion, with optional file flushing.

#### Constructor

```python
StructuredLogger(module: str, log_dir: Path | None = None) -> None
```

| Parameter | Default | Description |
|---|---|---|
| `module` | — | Module identifier |
| `log_dir` | `None` | Optional directory for file flushing |

#### Public Methods

```python
log(level: str, message: str, **context: Any) -> dict[str, Any]
info(message: str, **context: Any) -> dict[str, Any]
warning(message: str, **context: Any) -> dict[str, Any]
error(message: str, **context: Any) -> dict[str, Any]
critical(message: str, **context: Any) -> dict[str, Any]
```

Each method emits a structured log entry (also routed to the standard Python logger) and returns the entry dict containing `timestamp`, `level`, `module`, `message`, and any additional `context`.

```python
flush_to_file() -> Path | None
clear() -> None
```

| Method | Description |
|---|---|
| `flush_to_file` | Write entries to a daily JSONL file (`{module}-YYYY-MM-DD.jsonl`). Creates `log_dir` if needed. Returns the file path, or `None` if `log_dir` is not configured. |
| `clear` | Clear all buffered entries. |

#### Properties

| Property | Type | Description |
|---|---|---|
| `entries` | `list[dict[str, Any]]` | Copy of all buffered log entries |

### HealthChecker

Aggregates component health into a system-wide status using worst-case semantics.

#### Constructor

```python
HealthChecker() -> None
```

#### Public Methods

```python
register(name: str, status: SystemStatus) -> None
unregister(name: str) -> None
is_healthy() -> bool
summary() -> dict[str, str]
```

| Method | Description |
|---|---|
| `register` | Register or update a component's health status. |
| `unregister` | Remove a component from tracking. |
| `is_healthy` | Returns `True` only when `overall_status` is `HEALTHY`. |
| `summary` | Human-readable dict with an `"overall"` key plus one entry per component. |

#### Properties

| Property | Type | Description |
|---|---|---|
| `overall_status` | `SystemStatus` | Worst-case across all components (`CRITICAL > DEGRADED > HEALTHY`) |
| `components` | `dict[str, SystemStatus]` | Copy of all registered component statuses |

### Design Notes

- Labels are sorted before key generation to ensure consistent metric keys regardless of insertion order.
- Immutable snapshot dataclasses prevent accidental modification of reported metrics.
- JSONL export format is directly compatible with Grafana Loki ingestion pipelines.
- Daily log file rotation prevents unbounded growth.
- Health aggregation uses worst-case semantics: a single `CRITICAL` component makes the entire system `CRITICAL`.
