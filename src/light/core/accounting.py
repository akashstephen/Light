"""Shared portfolio accounting kernel used across modes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from light.core.errors import AccountingError
from light.core.types import PortfolioState, Position, Side

if TYPE_CHECKING:
    from datetime import date


@dataclass
class _LedgerPositionState:
    """Mutable internal position state for portfolio accounting."""

    symbol: str
    quantity: int
    avg_price: float
    current_price: float
    strategy_id: str = ""


class PortfolioLedger:
    """Shared mark-to-market ledger for cash, positions, and PnL.

    The ledger treats transaction costs as immediately realized PnL. Position
    cost basis remains the pure fill-price average, so:

    ``net_pnl = realized_pnl + unrealized_pnl``

    remains consistent with:

    ``total_equity = cash + market_value``
    """

    def __init__(self, initial_cash: float = 0.0) -> None:
        if initial_cash < 0:
            msg = f"initial_cash must be non-negative, got {initial_cash}"
            raise AccountingError(msg)
        self._cash = initial_cash
        self._realized_pnl = 0.0
        self._positions: dict[str, _LedgerPositionState] = {}

    @property
    def cash(self) -> float:
        return self._cash

    @property
    def realized_pnl(self) -> float:
        return self._realized_pnl

    @property
    def position_value(self) -> float:
        return sum(position.market_value for position in self.get_all_positions())

    @property
    def unrealized_pnl(self) -> float:
        return sum(
            position.unrealized_pnl for position in self.get_all_positions()
        )

    @property
    def total_equity(self) -> float:
        return self._cash + self.position_value

    def get_position(self, symbol: str) -> Position | None:
        """Return the current position for ``symbol`` if one exists."""
        state = self._positions.get(symbol)
        if state is None:
            return None
        return self._to_position(state)

    def get_all_positions(self) -> list[Position]:
        """Return all open positions as immutable snapshots."""
        return [
            self._to_position(state)
            for state in sorted(
                self._positions.values(), key=lambda item: item.symbol
            )
        ]

    def apply_fill(
        self,
        symbol: str,
        side: Side,
        quantity: int,
        price: float,
        *,
        strategy_id: str = "",
        cost: float = 0.0,
    ) -> Position:
        """Apply a filled trade to cash, positions, and realized PnL."""
        if quantity <= 0:
            msg = f"Fill quantity must be positive, got {quantity}"
            raise AccountingError(msg)
        if price < 0:
            msg = f"Fill price must be non-negative, got {price}"
            raise AccountingError(msg)
        if cost < 0:
            msg = f"Fill cost must be non-negative, got {cost}"
            raise AccountingError(msg)

        gross_value = quantity * price
        state = self._positions.get(symbol)

        if side is Side.BUY:
            self._cash -= gross_value + cost
            self._realized_pnl -= cost
            if state is None:
                state = _LedgerPositionState(
                    symbol=symbol,
                    quantity=quantity,
                    avg_price=price,
                    current_price=price,
                    strategy_id=strategy_id,
                )
                self._positions[symbol] = state
            else:
                total_cost = state.quantity * state.avg_price + gross_value
                state.quantity += quantity
                state.avg_price = total_cost / state.quantity
                state.current_price = price
                if state.strategy_id == "" and strategy_id != "":
                    state.strategy_id = strategy_id
            return self._to_position(self._positions[symbol])

        if state is None or quantity > state.quantity:
            held = 0 if state is None else state.quantity
            msg = f"Cannot sell {quantity} of {symbol}: only {held} held"
            raise AccountingError(msg)

        self._cash += gross_value - cost
        self._realized_pnl += quantity * (price - state.avg_price) - cost
        state.quantity -= quantity
        if state.quantity == 0:
            closed_strategy = strategy_id or state.strategy_id
            del self._positions[symbol]
            return Position(
                symbol=symbol,
                quantity=0,
                avg_price=0.0,
                current_price=price,
                strategy_id=closed_strategy,
            )

        state.current_price = price
        return self._to_position(state)

    def mark_prices(self, prices: dict[str, float]) -> None:
        """Mark open positions to supplied prices."""
        for symbol, price in prices.items():
            if price < 0:
                msg = f"Mark price must be non-negative for {symbol}: {price}"
                raise AccountingError(msg)
            state = self._positions.get(symbol)
            if state is not None:
                state.current_price = price

    def snapshot(self, at_date: date | None = None) -> PortfolioState:
        """Return an immutable portfolio snapshot."""
        return PortfolioState(
            cash=self._cash,
            positions=tuple(self.get_all_positions()),
            date=at_date,
            realized_pnl=self._realized_pnl,
        )

    @staticmethod
    def _to_position(state: _LedgerPositionState) -> Position:
        return Position(
            symbol=state.symbol,
            quantity=state.quantity,
            avg_price=state.avg_price,
            current_price=state.current_price,
            strategy_id=state.strategy_id,
        )
