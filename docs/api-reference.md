<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# API Reference

Core shared types, protocols, configuration, errors, and constants used across all Light modules. These definitions live in `src/light/core/` and form the contract between every layer of the platform — data ingestion, backtesting, cost computation, strategy execution, and live trading.

---

## Table of Contents

- [types.py — Enums](#enums)
  - [Side](#side) · [OrderType](#ordertype) · [OrderStatus](#orderstatus) · [InstrumentType](#instrumenttype) · [ProductType](#producttype) · [OptionType](#optiontype) · [Exchange](#exchange) · [HypothesisStatus](#hypothesisstatus) · [StrategyLifecycle](#strategylifecycle) · [ExecutionMode](#executionmode) · [AlertLevel](#alertlevel)
- [types.py — Data Types](#data-types)
  - [Symbol](#symbol) · [OHLCV](#ohlcv)
- [types.py — Cost Types](#cost-types)
  - [Trade](#trade) · [CostBreakdown](#costbreakdown)
- [types.py — Order Types](#order-types)
  - [Order](#order) · [BrokerOrder](#brokerorder) · [BrokerPosition](#brokerposition)
- [types.py — Portfolio Types](#portfolio-types)
  - [Position](#position) · [PortfolioState](#portfoliostate)
- [types.py — Backtest Types](#backtest-types)
  - [BacktestConfig](#backtestconfig) · [TradeRecord](#traderecord) · [BacktestMetrics](#backtestmetrics) · [BacktestResult](#backtestresult)
- [types.py — Walk-Forward Types](#walk-forward-types)
  - [WalkForwardConfig](#walkforwardconfig) · [WindowResult](#windowresult) · [WalkForwardResult](#walkforwardresult)
- [types.py — Data Pipeline Types](#data-pipeline-types)
  - [IngestionResult](#ingestionresult) · [QCReport](#qcreport)
- [protocols.py — Protocols](#protocolspy--protocols)
  - [DataStoreProtocol](#datastoreprotocol) · [DataIngesterProtocol](#dataingesterprotocol) · [SymbolMasterProtocol](#symbolmasterprotocol) · [UniverseManagerProtocol](#universemanagerprotocol) · [CostEngineProtocol](#costengineprotocol) · [StrategyProtocol](#strategyprotocol) · [BrokerInterfaceProtocol](#brokerinterfaceprotocol)
- [config.py — Configuration](#configpy--configuration)
  - [CostRates](#costrates) · [RiskConfig](#riskconfig) · [BrokerConfig](#brokerconfig) · [BacktestDefaults](#backtestdefaults) · [LightConfig](#lightconfig) · [load_config()](#load_config) · [_apply_section()](#_apply_section)
- [errors.py — Exceptions](#errorspy--exceptions)
  - [Exception Hierarchy](#exception-hierarchy) · [Data Layer](#data-layer-exceptions) · [Cost Layer](#cost-layer-exceptions) · [Backtest Layer](#backtest-layer-exceptions) · [Execution Layer](#execution-layer-exceptions) · [Configuration](#configuration-exceptions)
- [constants.py — Constants & Utilities](#constantspy--constants--utilities)
  - [Market Time Constants](#market-time-constants) · [NSE_HOLIDAYS](#nse_holidays) · [is_trading_day()](#is_trading_day)
- [Summary](#summary)

---

## types.py

### Enums

#### `Side`

Trading side indicator.

```python
class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"
```

#### `OrderType`

Order execution types.

```python
class OrderType(Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"          # Stop-loss
    SL_M = "SL_M"      # Stop-loss market
```

#### `OrderStatus`

Order lifecycle states. Transitions flow left-to-right; terminal states are `FILLED`, `CANCELLED`, `REJECTED`, `EXPIRED`, and `ERROR`.

```python
class OrderStatus(Enum):
    CREATED = auto()
    SUBMITTED = auto()
    PLACED = auto()
    PARTIALLY_FILLED = auto()
    FILLED = auto()
    CANCELLED = auto()
    REJECTED = auto()
    EXPIRED = auto()
    ERROR = auto()
```

#### `InstrumentType`

Financial instrument classifications.

```python
class InstrumentType(Enum):
    EQUITY_DELIVERY = "EQUITY_DELIVERY"
    EQUITY_INTRADAY = "EQUITY_INTRADAY"
    FUTURES = "FUTURES"
    OPTIONS = "OPTIONS"
```

#### `ProductType`

Trading product types for Indian markets.

```python
class ProductType(Enum):
    CNC = "CNC"     # Cash and carry (delivery)
    MIS = "MIS"     # Margin intraday square-off
    NRML = "NRML"   # Normal (carry forward for F&O)
```

#### `OptionType`

Option contract types.

```python
class OptionType(Enum):
    CE = "CE"   # Call European
    PE = "PE"   # Put European
```

#### `Exchange`

Supported market exchanges.

```python
class Exchange(Enum):
    NSE = "NSE"   # National Stock Exchange
    BSE = "BSE"   # Bombay Stock Exchange
    NFO = "NFO"   # NSE F&O
    BFO = "BFO"   # BSE F&O
```

#### `HypothesisStatus`

Hypothesis testing workflow states, from initial draft through promotion or retirement.

```python
class HypothesisStatus(Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    PRE_REGISTERED = "pre_registered"
    TESTING = "testing"
    TEST_COMPLETE = "test_complete"
    PROMOTED_TO_PAPER = "promoted_to_paper"
    PROMOTED_TO_LIVE = "promoted_to_live"
    CEMETERY = "cemetery"
```

#### `StrategyLifecycle`

Strategy deployment lifecycle phases.

```python
class StrategyLifecycle(Enum):
    RESEARCH = "research"
    PAPER = "paper"
    LIVE = "live"
    SCALING = "scaling"
    DEGRADING = "degrading"
    RETIRED = "retired"
```

#### `ExecutionMode`

Strategy execution environments.

```python
class ExecutionMode(Enum):
    BACKTEST = "backtest"
    PAPER = "paper"
    LIVE = "live"
    DRY_RUN = "dry_run"
```

#### `AlertLevel`

Alert severity levels.

```python
class AlertLevel(Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"
```

---

### Data Types

#### `Symbol`

Canonical symbol identity and corporate action tracking.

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

| Field | Type | Description |
|-------|------|-------------|
| `nse_symbol` | `str` | NSE trading symbol (required) |
| `isin` | `str` | ISIN identifier (required) |
| `name` | `str` | Company / security name (required) |
| `sector` | `str` | Industry sector classification |
| `listing_date` | `date \| None` | Date the instrument was listed |
| `delisting_date` | `date \| None` | Date the instrument was delisted |
| `previous_symbols` | `tuple[str, ...]` | Historical symbol names (for tracking renames) |

#### `OHLCV`

Single bar of candlestick price and volume data.

```python
@dataclass(frozen=True)
class OHLCV:
    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    adjusted_close: float | None = None
```

| Field | Type | Description |
|-------|------|-------------|
| `symbol` | `str` | Trading symbol |
| `date` | `date` | Bar date |
| `open` | `float` | Opening price |
| `high` | `float` | High price |
| `low` | `float` | Low price |
| `close` | `float` | Closing price |
| `volume` | `int` | Volume traded |
| `adjusted_close` | `float \| None` | Price adjusted for corporate actions |

---

### Cost Types

#### `Trade`

A completed or proposed trade for cost calculation.

```python
@dataclass(frozen=True)
class Trade:
    symbol: str
    side: Side
    quantity: int
    price: float
    instrument_type: InstrumentType
    exchange: Exchange = Exchange.NSE
```

| Field | Type | Description |
|-------|------|-------------|
| `symbol` | `str` | Trading symbol |
| `side` | `Side` | `BUY` or `SELL` |
| `quantity` | `int` | Number of units |
| `price` | `float` | Transaction price |
| `instrument_type` | `InstrumentType` | Equity delivery, intraday, futures, or options |
| `exchange` | `Exchange` | Target exchange (default: `NSE`) |

#### `CostBreakdown`

Itemized transaction costs for Indian market trades.

```python
@dataclass(frozen=True)
class CostBreakdown:
    brokerage: float
    stt: float
    exchange_txn_fee: float
    gst: float
    stamp_duty: float
    sebi_fee: float
```

| Field | Type | Description |
|-------|------|-------------|
| `brokerage` | `float` | Broker commission |
| `stt` | `float` | Securities transaction tax |
| `exchange_txn_fee` | `float` | Exchange transaction fees |
| `gst` | `float` | Goods and services tax |
| `stamp_duty` | `float` | Government stamp duty |
| `sebi_fee` | `float` | SEBI regulatory fee |

**Properties:**

```python
@property
def total(self) -> float:
    """Sum of all cost components."""
```

---

### Order Types

#### `Order`

An order generated by a strategy during backtest or live trading.

```python
@dataclass(frozen=True)
class Order:
    symbol: str
    side: Side
    quantity: int
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    reason: str = ""
    strategy_id: str = ""
```

| Field | Type | Description |
|-------|------|-------------|
| `symbol` | `str` | Trading symbol (required) |
| `side` | `Side` | `BUY` or `SELL` (required) |
| `quantity` | `int` | Number of units (required) |
| `order_type` | `OrderType` | Execution type (default: `MARKET`) |
| `limit_price` | `float \| None` | Price limit for `LIMIT` orders |
| `reason` | `str` | Trade signal description |
| `strategy_id` | `str` | Strategy identifier |

#### `BrokerOrder`

An order tracked through its full lifecycle with the broker. This is a **mutable** dataclass — fields are updated as the order progresses through states.

```python
@dataclass
class BrokerOrder:
    order_id: str                          # Auto-generated UUID
    broker_order_id: str | None = None     # External broker order ID
    symbol: str = ""
    exchange: Exchange = Exchange.NSE
    side: Side = Side.BUY
    order_type: OrderType = OrderType.MARKET
    product_type: ProductType = ProductType.CNC
    quantity: int = 0
    limit_price: float | None = None
    trigger_price: float | None = None     # For SL orders
    status: OrderStatus = OrderStatus.CREATED
    filled_quantity: int = 0               # Partial fill tracking
    avg_fill_price: float = 0.0            # Volume-weighted average
    idempotency_key: str = ""              # Duplicate prevention
    strategy_id: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    # F&O fields
    expiry: date | None = None
    strike: float | None = None
    option_type: OptionType | None = None
    # Timestamps
    created_at: datetime | None = None
    submitted_at: datetime | None = None
    filled_at: datetime | None = None
```

> **Usage note:** The `idempotency_key` field prevents duplicate order submission. If a `DuplicateOrderError` is raised, the key already exists in the system.

#### `BrokerPosition`

A position as reported by the broker.

```python
@dataclass(frozen=True)
class BrokerPosition:
    symbol: str
    exchange: Exchange
    product_type: ProductType
    quantity: int
    avg_price: float
    last_price: float
    pnl: float
```

| Field | Type | Description |
|-------|------|-------------|
| `symbol` | `str` | Trading symbol |
| `exchange` | `Exchange` | Exchange where held |
| `product_type` | `ProductType` | CNC / MIS / NRML |
| `quantity` | `int` | Current holding quantity |
| `avg_price` | `float` | Average acquisition price |
| `last_price` | `float` | Last traded price |
| `pnl` | `float` | Unrealized profit/loss |

---

### Portfolio Types

#### `Position`

An internal position tracked by the system.

```python
@dataclass(frozen=True)
class Position:
    symbol: str
    quantity: int
    avg_price: float
    current_price: float
    strategy_id: str = ""
```

**Properties:**

```python
@property
def market_value(self) -> float:
    """quantity × current_price"""

@property
def unrealized_pnl(self) -> float:
    """quantity × (current_price - avg_price)"""
```

#### `PortfolioState`

Snapshot of portfolio at a point in time.

```python
@dataclass(frozen=True)
class PortfolioState:
    cash: float
    positions: tuple[Position, ...]
    date: date | None = None
```

| Field | Type | Description |
|-------|------|-------------|
| `cash` | `float` | Available cash |
| `positions` | `tuple[Position, ...]` | Current holdings |
| `date` | `date \| None` | Snapshot date |

**Properties:**

```python
@property
def position_value(self) -> float:
    """Sum of all position market values."""

@property
def total_equity(self) -> float:
    """cash + position_value"""
```

---

### Backtest Types

#### `BacktestConfig`

Configuration for a backtest run.

```python
@dataclass(frozen=True)
class BacktestConfig:
    start_date: date
    end_date: date
    initial_capital: float = 5_000_000.0
    universe: str = "nifty_200"
    slippage_bps: float = 5.0
    cost_multiplier: float = 1.0
    fill_model: str = "next_bar_open"
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `start_date` | `date` | — | Backtest period start |
| `end_date` | `date` | — | Backtest period end |
| `initial_capital` | `float` | `5_000_000.0` | Starting cash (₹50L) |
| `universe` | `str` | `"nifty_200"` | Index / universe identifier |
| `slippage_bps` | `float` | `5.0` | Slippage in basis points |
| `cost_multiplier` | `float` | `1.0` | Cost adjustment factor |
| `fill_model` | `str` | `"next_bar_open"` | Price fill assumption |

#### `TradeRecord`

A single executed trade in a backtest.

```python
@dataclass(frozen=True)
class TradeRecord:
    trade_date: date
    symbol: str
    side: Side
    quantity: int
    price: float
    cost: CostBreakdown
    signal_date: date
    strategy_id: str = ""
    reason: str = ""
```

**Properties:**

```python
@property
def gross_value(self) -> float:
    """quantity × price (before costs)"""

@property
def net_value(self) -> float:
    """gross_value adjusted for costs (add on BUY, subtract on SELL)"""
```

#### `BacktestMetrics`

Performance metrics from a backtest.

```python
@dataclass(frozen=True)
class BacktestMetrics:
    total_return: float
    cagr: float
    sharpe_ratio: float
    max_drawdown: float
    profit_factor: float
    win_rate: float
    total_trades: int
    avg_trade_pnl: float
    avg_holding_days: float
    total_costs: float
```

| Field | Type | Description |
|-------|------|-------------|
| `total_return` | `float` | Percent return over the period |
| `cagr` | `float` | Compound annual growth rate |
| `sharpe_ratio` | `float` | Risk-adjusted return |
| `max_drawdown` | `float` | Maximum peak-to-trough decline |
| `profit_factor` | `float` | Gross profit ÷ gross loss |
| `win_rate` | `float` | Percent of profitable trades |
| `total_trades` | `int` | Number of trades executed |
| `avg_trade_pnl` | `float` | Average P&L per trade |
| `avg_holding_days` | `float` | Average holding period |
| `total_costs` | `float` | Sum of all transaction costs |

#### `BacktestResult`

Complete output of a backtest run.

```python
@dataclass
class BacktestResult:
    config: BacktestConfig
    metrics: BacktestMetrics
    equity_curve: list[tuple[date, float]]
    trades: list[TradeRecord]
    monthly_returns: dict[str, float]      # "YYYY-MM" → return %
    daily_returns: list[tuple[date, float]]
```

---

### Walk-Forward Types

#### `WalkForwardConfig`

Configuration for walk-forward validation (out-of-sample testing).

```python
@dataclass(frozen=True)
class WalkForwardConfig:
    train_window_years: int = 7
    test_window_years: int = 1
    step_months: int = 6
    min_trades_per_window: int = 20
    bootstrap_samples: int = 1000
    cost_multipliers: tuple[float, ...] = (1.0, 1.5, 2.0)
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `train_window_years` | `int` | `7` | In-sample training window length |
| `test_window_years` | `int` | `1` | Out-of-sample test window length |
| `step_months` | `int` | `6` | Roll window forward every N months |
| `min_trades_per_window` | `int` | `20` | Minimum trades required per window |
| `bootstrap_samples` | `int` | `1000` | Samples for confidence interval computation |
| `cost_multipliers` | `tuple[float, ...]` | `(1.0, 1.5, 2.0)` | Cost sensitivity factors |

#### `WindowResult`

Result from a single walk-forward window.

```python
@dataclass(frozen=True)
class WindowResult:
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    in_sample_metrics: BacktestMetrics
    out_of_sample_metrics: BacktestMetrics
```

#### `WalkForwardResult`

Complete walk-forward validation output.

```python
@dataclass
class WalkForwardResult:
    config: WalkForwardConfig
    window_results: list[WindowResult]
    oos_aggregate_sharpe: float
    oos_aggregate_cagr: float
    bootstrap_sharpe_ci_95: tuple[float, float]
    passes_gate: bool
    gate_reasons: list[str]
```

| Field | Type | Description |
|-------|------|-------------|
| `config` | `WalkForwardConfig` | Configuration used for this run |
| `window_results` | `list[WindowResult]` | Per-window results |
| `oos_aggregate_sharpe` | `float` | Aggregated out-of-sample Sharpe ratio |
| `oos_aggregate_cagr` | `float` | Aggregated out-of-sample CAGR |
| `bootstrap_sharpe_ci_95` | `tuple[float, float]` | 95% confidence interval for Sharpe |
| `passes_gate` | `bool` | Whether the strategy passed all gates |
| `gate_reasons` | `list[str]` | Reasons for passing or failing |

---

### Data Pipeline Types

#### `IngestionResult`

Result of a data ingestion operation.

```python
@dataclass(frozen=True)
class IngestionResult:
    date: date
    records_ingested: int
    source: str
    checksum: str
    errors: tuple[str, ...] = ()
```

| Field | Type | Description |
|-------|------|-------------|
| `date` | `date` | Data date ingested |
| `records_ingested` | `int` | Number of records written |
| `source` | `str` | Data source identifier |
| `checksum` | `str` | Integrity hash (MD5/SHA) |
| `errors` | `tuple[str, ...]` | Errors encountered during ingestion |

**Properties:**

```python
@property
def success(self) -> bool:
    """Returns True if no errors occurred."""
```

#### `QCReport`

Data quality check report.

```python
@dataclass(frozen=True)
class QCReport:
    dataset: str
    checks_passed: int
    checks_failed: int
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
```

**Properties:**

```python
@property
def passed(self) -> bool:
    """Returns True if all checks passed (checks_failed == 0)."""
```

---

## protocols.py — Protocols

All protocols are decorated with `@runtime_checkable` and use structural subtyping. Implement the required methods on any class to satisfy a protocol — no explicit inheritance needed.

### Data Layer Protocols

#### `DataStoreProtocol`

Interface for market data retrieval (e.g., OHLCV bars).

```python
class DataStoreProtocol(Protocol):
    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
        adjusted: bool = True,
    ) -> pd.DataFrame: ...

    def available_symbols(self, as_of: date | None = None) -> list[str]: ...
```

| Method | Returns | Description |
|--------|---------|-------------|
| `get_ohlcv(symbols, start_date, end_date, adjusted)` | `pd.DataFrame` | Retrieve price data with symbol/date index |
| `available_symbols(as_of)` | `list[str]` | Get list of tradable symbols |

#### `DataIngesterProtocol`

Interface for data ingestion from external sources.

```python
class DataIngesterProtocol(Protocol):
    def ingest_bhavcopy(self, target_date: date) -> IngestionResult: ...
    def ingest_date_range(self, start: date, end: date) -> list[IngestionResult]: ...
    def run_qc(self, dataset: str) -> QCReport: ...
```

| Method | Returns | Description |
|--------|---------|-------------|
| `ingest_bhavcopy(target_date)` | `IngestionResult` | Ingest NSE bhavcopy (daily settlement) for a single date |
| `ingest_date_range(start, end)` | `list[IngestionResult]` | Ingest data for a date range |
| `run_qc(dataset)` | `QCReport` | Run data quality checks on a dataset |

#### `SymbolMasterProtocol`

Interface for symbol lookup and corporate action adjustments.

```python
class SymbolMasterProtocol(Protocol):
    def lookup(self, symbol: str, as_of: date | None = None) -> Symbol: ...
    def get_adjusted_prices(self, symbol: str, start: date, end: date) -> pd.DataFrame: ...
    def all_symbols(self, as_of: date | None = None) -> list[Symbol]: ...
```

| Method | Returns | Raises | Description |
|--------|---------|--------|-------------|
| `lookup(symbol, as_of)` | `Symbol` | `SymbolNotFoundError` | Look up symbol metadata |
| `get_adjusted_prices(symbol, start, end)` | `pd.DataFrame` | — | Get prices adjusted for splits/dividends |
| `all_symbols(as_of)` | `list[Symbol]` | — | Get all available symbols (point-in-time) |

#### `UniverseManagerProtocol`

Interface for point-in-time index membership tracking.

```python
class UniverseManagerProtocol(Protocol):
    def get_members(self, index: str, as_of: date) -> list[str]: ...
    def is_member(self, symbol: str, index: str, as_of: date) -> bool: ...
```

| Method | Returns | Description |
|--------|---------|-------------|
| `get_members(index, as_of)` | `list[str]` | Get index members on a specific date |
| `is_member(symbol, index, as_of)` | `bool` | Check if symbol was an index member on a date |

---

### Cost Layer Protocol

#### `CostEngineProtocol`

Interface for transaction cost computation.

```python
class CostEngineProtocol(Protocol):
    def compute_costs(self, trade: Trade) -> CostBreakdown: ...
    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: str,
    ) -> CostBreakdown: ...
```

| Method | Returns | Description |
|--------|---------|-------------|
| `compute_costs(trade)` | `CostBreakdown` | Compute itemized costs for a single trade |
| `compute_round_trip(symbol, quantity, buy_price, sell_price, instrument_type)` | `CostBreakdown` | Compute combined costs for a buy + sell round trip |

---

### Strategy Protocol

#### `StrategyProtocol`

Interface that all strategies must implement. Strategies are agnostic to execution mode — they receive data and return orders without knowing whether they are running in backtest, paper, or live.

```python
class StrategyProtocol(Protocol):
    @property
    def strategy_id(self) -> str: ...

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]: ...
```

| Method | Returns | Description |
|--------|---------|-------------|
| `strategy_id` | `str` | Unique strategy identifier (property) |
| `on_data(current_date, data, portfolio)` | `list[Order]` | Generate orders from current market data and portfolio state |

> **Usage notes:**
> - The strategy receives data **up to and including** the current bar — no future data is visible.
> - Returns a list of `Order` objects to execute.
> - The strategy does **not** know its execution mode. Only the infrastructure differs between backtest, paper, and live.

---

### Broker Protocol

#### `BrokerInterfaceProtocol`

Interface for broker communication. Breeze is the first implementation; the protocol allows future adapters (Kite, Dhan, etc.) to be swapped without changing downstream code.

```python
class BrokerInterfaceProtocol(Protocol):
    def connect(self, credentials: dict[str, str]) -> bool: ...
    def place_order(self, order: BrokerOrder) -> BrokerOrder: ...
    def cancel_order(self, broker_order_id: str) -> BrokerOrder: ...
    def get_positions(self) -> list[BrokerPosition]: ...
    def get_order_status(self, broker_order_id: str) -> BrokerOrder: ...
    def get_quote(self, symbol: str, exchange: str) -> dict[str, Any]: ...
    def subscribe_quotes(self, symbols: list[str], callback: Any) -> None: ...
    def disconnect(self) -> None: ...
```

| Method | Returns | Raises | Description |
|--------|---------|--------|-------------|
| `connect(credentials)` | `bool` | `BrokerConnectionError` | Establish broker connection |
| `place_order(order)` | `BrokerOrder` | `OrderRejectedError`, `BrokerError` | Place an order; returns updated order with `broker_order_id` |
| `cancel_order(broker_order_id)` | `BrokerOrder` | `BrokerError` | Cancel an existing order |
| `get_positions()` | `list[BrokerPosition]` | `BrokerError` | Get current broker positions |
| `get_order_status(broker_order_id)` | `BrokerOrder` | `BrokerError` | Fetch latest order status |
| `get_quote(symbol, exchange)` | `dict[str, Any]` | `BrokerError` | Get current quote (`ltp`, `bid`, `ask`, `volume`) |
| `subscribe_quotes(symbols, callback)` | `None` | `BrokerError` | Subscribe to real-time quote updates |
| `disconnect()` | `None` | — | Close broker connection |

---

## config.py — Configuration

### `CostRates`

Transaction cost rates for a specific instrument type.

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

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `brokerage_pct` | `float` | `0.03` | Percentage of trade value |
| `stt_buy_pct` | `float` | `0.0` | Securities transaction tax on BUY side |
| `stt_sell_pct` | `float` | `0.0` | Securities transaction tax on SELL side |
| `exchange_txn_pct` | `float` | `0.00345` | Exchange transaction charge |
| `gst_pct` | `float` | `18.0` | GST applied to brokerage + fees |
| `stamp_duty_buy_pct` | `float` | `0.0` | Government stamp duty on BUY side |
| `sebi_fee_pct` | `float` | `0.0001` | SEBI regulatory fee |

### `RiskConfig`

Risk management limits applied during live trading.

```python
@dataclass
class RiskConfig:
    max_gross_exposure_pct: float = 200.0
    max_single_position_pct: float = 20.0
    max_sector_exposure_pct: float = 30.0
    drawdown_level1_pct: float = 10.0
    drawdown_level2_pct: float = 15.0
    drawdown_kill_switch_pct: float = 25.0
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `max_gross_exposure_pct` | `float` | `200.0` | Maximum leverage as % of capital |
| `max_single_position_pct` | `float` | `20.0` | Max % of capital in a single symbol |
| `max_sector_exposure_pct` | `float` | `30.0` | Max % of capital in a single sector |
| `drawdown_level1_pct` | `float` | `10.0` | Warning threshold |
| `drawdown_level2_pct` | `float` | `15.0` | Stop trading threshold |
| `drawdown_kill_switch_pct` | `float` | `25.0` | Force liquidation threshold |

### `BrokerConfig`

Broker connection settings.

```python
@dataclass
class BrokerConfig:
    name: str = "breeze"
    rate_limit_per_second: int = 5
    ws_heartbeat_timeout_s: int = 30
    ws_reconnect_max_retries: int = 10
```

### `BacktestDefaults`

Default backtest configuration values.

```python
@dataclass
class BacktestDefaults:
    initial_capital: float = 5_000_000.0
    frequency: str = "daily"
    fill_model: str = "next_bar_open"
    slippage_model: str = "fixed_bps"
    default_slippage_bps: float = 5.0
```

### `LightConfig`

Root configuration object for the Light platform. Aggregates all subsections.

```python
@dataclass
class LightConfig:
    mode: str = "backtest"
    timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    data_path: str = "data"
    database_path: str = "data/light.duckdb"

    backtest: BacktestDefaults = field(default_factory=BacktestDefaults)
    risk: RiskConfig = field(default_factory=RiskConfig)
    broker: BrokerConfig = field(default_factory=BrokerConfig)

    costs_equity_delivery: CostRates = ...   # See defaults below
    costs_equity_intraday: CostRates = ...
    costs_futures: CostRates = ...
    costs_options: CostRates = ...
```

**Default cost rates by instrument:**

| Instrument | `brokerage` | `stt_buy` | `stt_sell` | `stamp_duty_buy` |
|------------|-------------|-----------|------------|-------------------|
| Equity Delivery | 0.03% | 0.1% | 0.1% | 0.015% |
| Equity Intraday | 0.03% | — | 0.025% | 0.003% |
| Futures | 0.03% | — | 0.0125% | 0.002% |
| Options | 0.03% | — | 0.0625% | 0.003% |

---

### Configuration Functions

#### `load_config`

```python
def load_config(path: str | Path = "config/default.toml") -> LightConfig
```

Load configuration from a TOML file, merge it over the built-in defaults, and
validate the merged config before returning it.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `path` | `str \| Path` | `"config/default.toml"` | Path to TOML config file |

**Returns:** Validated `LightConfig` with values from file merged over defaults.

**Raises:** `ConfigError` if TOML parsing or config validation fails.

> **Notes:**
> - Returns the default config if the file doesn't exist.
> - Supports nested sections: `[costs.equity_delivery]`, `[risk]`, `[broker]`, etc.
> - Top-level `[platform]` section for `mode`, `timezone`, `log_level`.
> - `[data]` section for `data_path` and `database_path`.
> - Normalizes `platform.mode` to lowercase and `platform.log_level` to uppercase.
> - Validates non-empty string paths/timezone, positive broker integers, percentage
>   ranges, and drawdown ordering (`level1 < level2 < kill_switch`).

#### `_apply_section`

```python
def _apply_section(target: object, data: dict[str, object]) -> None
```

Internal helper — applies a dictionary of values to a dataclass instance. Only updates fields that already exist on the target.

---

## errors.py — Exceptions

### Exception Hierarchy

All exceptions inherit from `LightError`. Catch at module boundaries for clean error propagation.

```
LightError
├── DataError
│   ├── DataNotFoundError
│   ├── DataQualityError
│   └── SymbolNotFoundError
├── CostError
│   └── UnsupportedInstrumentError
├── BacktestError
│   ├── LookaheadBiasError
│   └── InvariantViolationError
├── ExecutionError
│   ├── BrokerError
│   │   └── BrokerConnectionError
│   ├── OrderRejectedError
│   ├── RiskLimitBreachedError
│   ├── DuplicateOrderError
│   └── InvalidStateTransitionError
└── ConfigError
```

---

### Base Exception

#### `LightError`

```python
class LightError(Exception):
    """Base exception for all Light errors."""
```

---

### Data Layer Exceptions

#### `DataError`

Error in data ingestion, cleaning, or retrieval.

#### `DataNotFoundError`

Requested data does not exist. Inherits from `DataError`.

#### `DataQualityError`

Data failed quality checks. Inherits from `DataError`.

#### `SymbolNotFoundError`

Symbol not found in the symbol master. Inherits from `DataError`.

---

### Cost Layer Exceptions

#### `CostError`

Error computing transaction costs.

#### `UnsupportedInstrumentError`

Instrument type not supported by the cost engine. Inherits from `CostError`.

---

### Backtest Layer Exceptions

#### `BacktestError`

Error during backtesting.

#### `LookaheadBiasError`

Detected lookahead bias in signal/trade timing — the strategy is using future data. Inherits from `BacktestError`.

#### `InvariantViolationError`

Portfolio accounting invariant violated (e.g., negative cash without margin). Inherits from `BacktestError`.

---

### Execution Layer Exceptions

#### `ExecutionError`

Error in the order execution pipeline.

#### `BrokerError`

Error communicating with the broker. Inherits from `ExecutionError`.

#### `BrokerConnectionError`

Failed to connect or maintain a broker session. Inherits from `BrokerError`.

#### `OrderRejectedError`

Order was rejected by the risk gateway or broker. Inherits from `ExecutionError`.

```python
class OrderRejectedError(ExecutionError):
    def __init__(self, reason: str, order_id: str = "") -> None: ...
```

| Attribute | Type | Description |
|-----------|------|-------------|
| `reason` | `str` | Human-readable rejection reason |
| `order_id` | `str` | Order identifier |

Message format: `"Order {order_id} rejected: {reason}"`

#### `RiskLimitBreachedError`

Pre-trade risk check failed. Inherits from `ExecutionError`.

```python
class RiskLimitBreachedError(ExecutionError):
    def __init__(self, rule: str, current_value: float, limit: float) -> None: ...
```

| Attribute | Type | Description |
|-----------|------|-------------|
| `rule` | `str` | Risk rule name (e.g., `"max_gross_exposure"`) |
| `current_value` | `float` | Current value breaching the limit |
| `limit` | `float` | Limit threshold |

Message format: `"Risk limit breached: {rule} ({current_value:.2f} > {limit:.2f})"`

#### `DuplicateOrderError`

Duplicate order detected via idempotency key. Inherits from `ExecutionError`.

#### `InvalidStateTransitionError`

Invalid order state transition attempted. Inherits from `ExecutionError`.

---

### Configuration Exceptions

#### `ConfigError`

Error loading or validating configuration. Inherits from `LightError`.

---

## constants.py — Constants & Utilities

### Market Time Constants

All times are in IST (`Asia/Kolkata`).

```python
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

MARKET_OPEN    = datetime.time(9, 15, tzinfo=IST)   # 09:15 AM
MARKET_CLOSE   = datetime.time(15, 30, tzinfo=IST)  # 03:30 PM
PRE_OPEN_START = datetime.time(9, 0, tzinfo=IST)    # 09:00 AM
PRE_OPEN_END   = datetime.time(9, 8, tzinfo=IST)    # 09:08 AM
```

### `NSE_HOLIDAYS`

```python
NSE_HOLIDAYS: frozenset[datetime.date]
```

NSE trading holidays for 2026. Includes Republic Day, Maha Shivaratri, Eid, Ram Navami, Good Friday, Dr. Ambedkar Jayanti, Maharashtra Day, Bakri Id, Muharram, Independence Day, Parsi New Year, Gandhi Jayanti, Diwali, Guru Nanak Jayanti, and Christmas.

> **Important:** This set must be updated annually. Source: [NSE Holiday Calendar](https://www.nseindia.com/resources/exchange-communication-holidays)

### `is_trading_day`

```python
def is_trading_day(d: datetime.date) -> bool
```

Check if a date is a trading day.

**Returns** `True` if the date is **not** a weekend (Saturday/Sunday) **and** **not** in `NSE_HOLIDAYS`.

---

## Summary

| File | Category | Count | Items |
|------|----------|-------|-------|
| **types.py** | Enums | 11 | Side, OrderType, OrderStatus, InstrumentType, ProductType, OptionType, Exchange, HypothesisStatus, StrategyLifecycle, ExecutionMode, AlertLevel |
| | Dataclasses | 18 | Symbol, OHLCV, Trade, CostBreakdown, Order, BrokerOrder, BrokerPosition, Position, PortfolioState, BacktestConfig, TradeRecord, BacktestMetrics, BacktestResult, WalkForwardConfig, WindowResult, WalkForwardResult, IngestionResult, QCReport |
| **protocols.py** | Protocols | 7 | DataStoreProtocol, DataIngesterProtocol, SymbolMasterProtocol, UniverseManagerProtocol, CostEngineProtocol, StrategyProtocol, BrokerInterfaceProtocol |
| **config.py** | Dataclasses | 5 | CostRates, RiskConfig, BrokerConfig, BacktestDefaults, LightConfig |
| | Functions | 2 | load_config, _apply_section |
| **errors.py** | Exceptions | 17 | LightError, DataError, DataNotFoundError, DataQualityError, SymbolNotFoundError, CostError, UnsupportedInstrumentError, BacktestError, LookaheadBiasError, InvariantViolationError, ExecutionError, BrokerError, BrokerConnectionError, OrderRejectedError, RiskLimitBreachedError, DuplicateOrderError, InvalidStateTransitionError, ConfigError |
| **constants.py** | Constants | 5 | IST, MARKET_OPEN, MARKET_CLOSE, PRE_OPEN_START, PRE_OPEN_END |
| | Data | 1 | NSE_HOLIDAYS |
| | Functions | 1 | is_trading_day |
