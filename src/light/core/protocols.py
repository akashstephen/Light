# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Protocol interfaces defining module boundaries.

Every module-to-module dependency goes through a Protocol defined here.
Implementations live in their respective packages.
This enables testing with mocks and swapping implementations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

    from light.core.types import (
        BrokerOrder,
        BrokerPosition,
        CostBreakdown,
        IngestionResult,
        InstrumentType,
        OptionContract,
        Order,
        PortfolioState,
        QCReport,
        Symbol,
        Trade,
    )


# ── Data Layer Protocols ─────────────────────────────────────────────────────


@runtime_checkable
class DataStoreProtocol(Protocol):
    """Interface for market data retrieval."""

    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
        adjusted: bool = True,
    ) -> pd.DataFrame: ...

    def available_symbols(self, as_of: date | None = None) -> list[str]: ...

    def get_options_chain(
        self,
        underlying: str,
        start_date: date,
        end_date: date,
        *,
        expiry: date | None = None,
        option_type: str | None = None,
    ) -> pd.DataFrame: ...

    def list_options_expiries(
        self,
        underlying: str,
        start_date: date,
        end_date: date,
    ) -> list[date]: ...


@runtime_checkable
class DataIngesterProtocol(Protocol):
    """Interface for data ingestion."""

    def ingest_bhavcopy(self, target_date: date) -> IngestionResult: ...

    def ingest_date_range(
        self, start: date, end: date
    ) -> list[IngestionResult]: ...

    def run_qc(self, dataset: str) -> QCReport: ...


@runtime_checkable
class SymbolMasterProtocol(Protocol):
    """Interface for symbol lookup and corporate actions."""

    def lookup(self, symbol: str, as_of: date | None = None) -> Symbol: ...

    def get_adjusted_prices(
        self, symbol: str, start: date, end: date
    ) -> pd.DataFrame: ...

    def all_symbols(self, as_of: date | None = None) -> list[Symbol]: ...


@runtime_checkable
class UniverseManagerProtocol(Protocol):
    """Interface for point-in-time index membership."""

    def get_members(self, index: str, as_of: date) -> list[str]: ...

    def is_member(self, symbol: str, index: str, as_of: date) -> bool: ...

    def get_member_records(
        self, index: str, as_of: date
    ) -> pd.DataFrame: ...


# ── Cost Layer Protocol ──────────────────────────────────────────────────────


@runtime_checkable
class CostEngineProtocol(Protocol):
    """Interface for transaction cost computation."""

    def compute_costs(self, trade: Trade) -> CostBreakdown: ...

    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: InstrumentType,
    ) -> CostBreakdown: ...


# ── Strategy Protocol ────────────────────────────────────────────────────────


@runtime_checkable
class StrategyProtocol(Protocol):
    """Interface that all strategies must implement.

    The strategy receives data up to the current bar and returns
    a list of orders to execute. It does NOT know whether it's running
    in backtest, paper, or live mode — only infrastructure changes.
    """

    @property
    def strategy_id(self) -> str: ...

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]: ...


@runtime_checkable
class TrainableStrategyProtocol(StrategyProtocol, Protocol):
    """Walk-forward-safe strategy with an explicit fit/evaluate contract."""

    def fit(
        self,
        data: pd.DataFrame,
        train_start: date,
        train_end: date,
    ) -> None: ...


# ── Broker Protocol ──────────────────────────────────────────────────────────


@runtime_checkable
class BrokerInterfaceProtocol(Protocol):
    """Interface for broker communication.

    Breeze is the first implementation; the protocol allows future
    broker adapters (Kite, Dhan) without changing downstream code.
    """

    def connect(self, credentials: dict[str, str]) -> bool: ...

    def supports_position_groups(self) -> bool: ...

    def place_order(self, order: BrokerOrder) -> BrokerOrder: ...

    def cancel_order(self, broker_order_id: str) -> BrokerOrder: ...

    def get_positions(self) -> list[BrokerPosition]: ...

    def get_order_status(self, broker_order_id: str) -> BrokerOrder: ...

    def get_quote(
        self,
        symbol: str,
        exchange: str,
        option_contract: OptionContract | None = None,
    ) -> dict[str, Any]: ...

    def subscribe_quotes(
        self,
        symbols: list[str],
        callback: Any,
    ) -> None: ...

    def disconnect(self) -> None: ...
