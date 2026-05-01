# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""All shared types used across Light modules.

Every dataclass that crosses a module boundary lives here.
All value types are frozen (immutable) to prevent accidental mutation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum, auto

# ── Enums ────────────────────────────────────────────────────────────────────


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"
    SL_M = "SL_M"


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


class InstrumentType(Enum):
    EQUITY_DELIVERY = "EQUITY_DELIVERY"
    EQUITY_INTRADAY = "EQUITY_INTRADAY"
    FUTURES = "FUTURES"
    OPTIONS = "OPTIONS"


class ProductType(Enum):
    CNC = "CNC"  # Cash and carry (delivery)
    MIS = "MIS"  # Margin intraday square-off
    NRML = "NRML"  # Normal (carry forward for F&O)


class OptionType(Enum):
    CE = "CE"  # Call European
    PE = "PE"  # Put European


class Exchange(Enum):
    NSE = "NSE"
    BSE = "BSE"
    NFO = "NFO"  # NSE F&O
    BFO = "BFO"  # BSE F&O


class HypothesisStatus(Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    PRE_REGISTERED = "pre_registered"
    TESTING = "testing"
    TEST_COMPLETE = "test_complete"
    PROMOTED_TO_PAPER = "promoted_to_paper"
    PROMOTED_TO_LIVE = "promoted_to_live"
    CEMETERY = "cemetery"


class StrategyLifecycle(Enum):
    RESEARCH = "research"
    PAPER = "paper"
    LIVE = "live"
    SCALING = "scaling"
    DEGRADING = "degrading"
    RETIRED = "retired"


class ExecutionMode(Enum):
    BACKTEST = "backtest"
    PAPER = "paper"
    LIVE = "live"
    SHADOW = "shadow"
    DRY_RUN = "dry_run"


class AlertLevel(Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


# ── Data Types ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Symbol:
    """Canonical symbol identity."""

    nse_symbol: str
    isin: str
    name: str
    sector: str = ""
    listing_date: date | None = None
    delisting_date: date | None = None
    previous_symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class OHLCV:
    """Single bar of price data."""

    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    adjusted_close: float | None = None


def _format_option_strike(strike: float) -> str:
    formatted = f"{strike:.4f}".rstrip("0").rstrip(".")
    return formatted or "0"


def coerce_option_type(value: OptionType | str | None) -> OptionType | None:
    """Normalize optional option-type values from broker/data payloads."""
    if value is None:
        return None
    if isinstance(value, OptionType):
        return value
    normalized = str(value).strip().upper()
    if normalized in {"", "NONE", "NULL", "OTHERS", "OTHER", "XX"}:
        return None
    if normalized in {"CE", "CALL"}:
        return OptionType.CE
    if normalized in {"PE", "PUT"}:
        return OptionType.PE
    raise ValueError(f"Unsupported option type: {value!r}")


def coerce_exchange(value: Exchange | str | None) -> Exchange | None:
    """Normalize optional exchange values from broker/data payloads."""
    if value is None:
        return None
    if isinstance(value, Exchange):
        return value
    normalized = str(value).strip().upper()
    if not normalized:
        return None
    return Exchange[normalized]


def coerce_date(value: date | datetime | str | None) -> date | None:
    """Normalize optional date-like values from payloads."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value).strip()
    if not text:
        return None

    formats = (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%d-%m-%Y",
        "%d/%m/%Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise ValueError(f"Unsupported date value: {value!r}") from exc


@dataclass(frozen=True)
class OptionContract:
    """Canonical identity for a listed option contract."""

    underlying: str
    expiry: date
    strike: float
    option_type: OptionType
    exchange: Exchange = Exchange.NFO
    lot_size: int = 1

    def __post_init__(self) -> None:
        if not self.underlying.strip():
            raise ValueError("OptionContract underlying must be non-empty")
        if self.strike <= 0:
            raise ValueError(f"OptionContract strike must be positive, got {self.strike}")
        if self.lot_size <= 0:
            raise ValueError(f"OptionContract lot_size must be positive, got {self.lot_size}")

    @property
    def contract_key(self) -> str:
        return (
            f"{self.exchange.value}:{self.underlying.upper()}:"
            f"{self.expiry.isoformat()}:{_format_option_strike(self.strike)}:"
            f"{self.option_type.value}"
        )


@dataclass(frozen=True)
class OptionGreeksSnapshot:
    """Per-unit Greeks snapshot for a listed option contract."""

    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


def make_instrument_key(
    symbol: str,
    option_contract: OptionContract | None = None,
) -> str:
    """Return the canonical identity key for an order/position/trade."""
    if option_contract is not None:
        return option_contract.contract_key
    return symbol


def make_position_key(
    symbol: str,
    option_contract: OptionContract | None = None,
    position_group_id: str = "",
) -> str:
    """Return the canonical ledger key for a tracked position."""
    instrument_key = make_instrument_key(symbol, option_contract)
    if not position_group_id:
        return instrument_key
    return f"{instrument_key}::{position_group_id}"


# ── Cost Types ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Trade:
    """A completed or proposed trade for cost calculation."""

    symbol: str
    side: Side
    quantity: int
    price: float
    instrument_type: InstrumentType
    exchange: Exchange = Exchange.NSE
    option_contract: OptionContract | None = None
    is_exercise: bool = False
    position_group_id: str = ""

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


@dataclass(frozen=True)
class CostBreakdown:
    """Itemized transaction costs for an Indian market trade."""

    brokerage: float
    stt: float
    exchange_txn_fee: float
    gst: float
    stamp_duty: float
    sebi_fee: float

    @property
    def total(self) -> float:
        return (
            self.brokerage
            + self.stt
            + self.exchange_txn_fee
            + self.gst
            + self.stamp_duty
            + self.sebi_fee
        )


# ── Order Types ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Order:
    """An order generated by a strategy during backtest or live trading."""

    symbol: str
    side: Side
    quantity: int
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    reason: str = ""
    strategy_id: str = ""
    option_contract: OptionContract | None = None
    position_group_id: str = ""

    def __post_init__(self) -> None:
        if (
            self.option_contract is not None
            and self.quantity % self.option_contract.lot_size != 0
        ):
            raise ValueError(
                "Option order quantity must be a whole multiple of the contract lot size"
            )

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


@dataclass
class BrokerOrder:
    """An order tracked through its full lifecycle with the broker."""

    order_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    broker_order_id: str | None = None
    symbol: str = ""
    exchange: Exchange = Exchange.NSE
    side: Side = Side.BUY
    order_type: OrderType = OrderType.MARKET
    product_type: ProductType = ProductType.CNC
    quantity: int = 0
    limit_price: float | None = None
    trigger_price: float | None = None
    status: OrderStatus = OrderStatus.CREATED
    filled_quantity: int = 0
    avg_fill_price: float = 0.0
    idempotency_key: str = ""
    strategy_id: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    position_group_id: str = ""
    # F&O fields
    expiry: date | None = None
    strike: float | None = None
    option_type: OptionType | None = None
    lot_size: int = 1
    # Timestamps
    created_at: datetime | None = None
    submitted_at: datetime | None = None
    filled_at: datetime | None = None

    @property
    def option_contract(self) -> OptionContract | None:
        option_type = coerce_option_type(self.option_type)
        if option_type is None or self.expiry is None or self.strike is None:
            return None
        return OptionContract(
            underlying=self.symbol,
            expiry=self.expiry,
            strike=self.strike,
            option_type=option_type,
            exchange=self.exchange,
            lot_size=self.lot_size,
        )

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


@dataclass(frozen=True)
class BrokerPosition:
    """A position as reported by the broker."""

    symbol: str
    exchange: Exchange
    product_type: ProductType
    quantity: int
    avg_price: float
    last_price: float
    pnl: float
    expiry: date | None = None
    strike: float | None = None
    option_type: OptionType | None = None
    lot_size: int = 1
    position_group_id: str = ""

    @property
    def option_contract(self) -> OptionContract | None:
        option_type = coerce_option_type(self.option_type)
        if option_type is None or self.expiry is None or self.strike is None:
            return None
        return OptionContract(
            underlying=self.symbol,
            expiry=self.expiry,
            strike=self.strike,
            option_type=option_type,
            exchange=self.exchange,
            lot_size=self.lot_size,
        )

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


# ── Portfolio Types ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Position:
    """An internal position tracked by the system."""

    symbol: str
    quantity: int
    avg_price: float
    current_price: float
    strategy_id: str = ""
    option_contract: OptionContract | None = None
    position_group_id: str = ""

    @property
    def market_value(self) -> float:
        return self.quantity * self.current_price

    @property
    def unrealized_pnl(self) -> float:
        return self.quantity * (self.current_price - self.avg_price)

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


@dataclass(frozen=True)
class PortfolioState:
    """Snapshot of portfolio at a point in time."""

    cash: float
    positions: tuple[Position, ...]
    date: date | None = None
    realized_pnl: float = 0.0

    @property
    def position_value(self) -> float:
        return sum(p.market_value for p in self.positions)

    @property
    def unrealized_pnl(self) -> float:
        return sum(p.unrealized_pnl for p in self.positions)

    @property
    def total_equity(self) -> float:
        return self.cash + self.position_value

    @property
    def net_pnl(self) -> float:
        return self.realized_pnl + self.unrealized_pnl


# ── Backtest Types ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BacktestConfig:
    """Configuration for a backtest run."""

    start_date: date
    end_date: date
    initial_capital: float = 5_000_000.0  # ₹50L default
    universe: str = "nifty_200"
    slippage_bps: float = 5.0
    cost_multiplier: float = 1.0
    fill_model: str = "next_bar_open"


@dataclass(frozen=True)
class TradeRecord:
    """A single executed trade in a backtest."""

    trade_date: date
    symbol: str
    side: Side
    quantity: int
    price: float
    cost: CostBreakdown
    signal_date: date
    strategy_id: str = ""
    reason: str = ""
    option_contract: OptionContract | None = None
    position_group_id: str = ""

    @property
    def gross_value(self) -> float:
        return self.quantity * self.price

    @property
    def net_value(self) -> float:
        if self.side == Side.BUY:
            return self.gross_value + self.cost.total
        return self.gross_value - self.cost.total

    @property
    def instrument_key(self) -> str:
        return make_instrument_key(self.symbol, self.option_contract)

    @property
    def position_key(self) -> str:
        return make_position_key(
            self.symbol,
            self.option_contract,
            self.position_group_id,
        )


@dataclass(frozen=True)
class BacktestMetrics:
    """Performance metrics from a backtest."""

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


@dataclass
class BacktestResult:
    """Complete output of a backtest run."""

    config: BacktestConfig
    metrics: BacktestMetrics
    equity_curve: list[tuple[date, float]]
    trades: list[TradeRecord]
    monthly_returns: dict[str, float]  # "YYYY-MM" → return
    daily_returns: list[tuple[date, float]]


# ── Walk-Forward Types ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class WalkForwardConfig:
    """Configuration for walk-forward validation."""

    train_window_years: int = 7
    test_window_years: int = 1
    step_months: int = 6
    min_trades_per_window: int = 20
    bootstrap_samples: int = 1000
    cost_multipliers: tuple[float, ...] = (1.0, 1.5, 2.0)


@dataclass(frozen=True)
class WindowResult:
    """Result from a single walk-forward window."""

    train_start: date
    train_end: date
    test_start: date
    test_end: date
    in_sample_metrics: BacktestMetrics
    out_of_sample_metrics: BacktestMetrics


@dataclass
class WalkForwardResult:
    """Complete walk-forward validation output."""

    config: WalkForwardConfig
    window_results: list[WindowResult]
    oos_aggregate_sharpe: float
    oos_aggregate_cagr: float
    bootstrap_sharpe_ci_95: tuple[float, float]
    passes_gate: bool
    gate_reasons: list[str]


# ── Data Pipeline Types ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class IngestionResult:
    """Result of a data ingestion operation."""

    date: date
    records_ingested: int
    source: str
    checksum: str
    errors: tuple[str, ...] = ()

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


@dataclass(frozen=True)
class QCReport:
    """Data quality check report."""

    dataset: str
    checks_passed: int
    checks_failed: int
    warnings: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return self.checks_failed == 0
