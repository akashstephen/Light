"""Position Tracker — maintains internal position state with reconciliation.

Tracks positions using weighted-average cost, supports EOD reconciliation
against broker-reported positions, and provides portfolio queries.
"""

from __future__ import annotations

from dataclasses import dataclass

from light.core.errors import ExecutionError
from light.core.types import BrokerPosition, Order, OrderType, Position, Side

# ── Internal State ──────────────────────────────────────────────────────────


@dataclass
class _PositionState:
    """Mutable internal position state (not exposed outside this module)."""

    symbol: str
    quantity: int
    avg_price: float
    strategy_id: str


# ── Position Tracker ────────────────────────────────────────────────────────


class PositionTracker:
    """Tracks positions using weighted-average cost method."""

    def __init__(self) -> None:
        self._positions: dict[str, _PositionState] = {}

    # ── Fill Processing ─────────────────────────────────────────────────

    def apply_fill(
        self,
        symbol: str,
        side: Side,
        quantity: int,
        price: float,
        strategy_id: str = "",
    ) -> Position:
        """Update position on a fill event.

        Uses weighted-average cost for buys.  Sells reduce quantity at
        the existing average price.

        Raises:
            ExecutionError: on invalid quantity/price or overselling.
        """
        if quantity <= 0:
            raise ExecutionError(f"Fill quantity must be positive, got {quantity}")
        if price < 0:
            raise ExecutionError(f"Fill price must be non-negative, got {price}")

        state = self._positions.get(symbol)

        if side is Side.BUY:
            if state is None:
                state = _PositionState(
                    symbol=symbol,
                    quantity=quantity,
                    avg_price=price,
                    strategy_id=strategy_id,
                )
                self._positions[symbol] = state
            else:
                total_cost = state.quantity * state.avg_price + quantity * price
                state.quantity += quantity
                state.avg_price = total_cost / state.quantity
        else:
            if state is None or quantity > state.quantity:
                held = 0 if state is None else state.quantity
                raise ExecutionError(
                    f"Cannot sell {quantity} of {symbol}: only {held} held"
                )
            state.quantity -= quantity
            if state.quantity == 0:
                del self._positions[symbol]
                return Position(
                    symbol=symbol,
                    quantity=0,
                    avg_price=0.0,
                    current_price=price,
                    strategy_id=strategy_id,
                )

        return self._to_position(self._positions[symbol])

    # ── Queries ─────────────────────────────────────────────────────────

    def get_position(self, symbol: str) -> Position | None:
        """Return the current position for *symbol*, or ``None``."""
        state = self._positions.get(symbol)
        if state is None:
            return None
        return self._to_position(state)

    def get_all_positions(self, prices: dict[str, float] | None = None) -> list[Position]:
        """Return a list of all open positions.

        If *prices* is provided, current_price is set from it.
        """
        return [self._to_position(s, prices) for s in self._positions.values()]

    def get_portfolio_value(self, prices: dict[str, float]) -> float:
        """Compute total portfolio market value using supplied prices.

        Raises:
            ExecutionError: if a held symbol is missing from *prices*.
        """
        total = 0.0
        for symbol, state in self._positions.items():
            if symbol not in prices:
                raise ExecutionError(
                    f"No price provided for held symbol {symbol}"
                )
            total += state.quantity * prices[symbol]
        return total

    # ── Reconciliation ──────────────────────────────────────────────────

    def reconcile(self, broker_positions: list[BrokerPosition]) -> list[str]:
        """Compare internal state against broker-reported positions.

        Returns a list of human-readable discrepancy messages.
        An empty list means positions are in sync.
        """
        discrepancies: list[str] = []
        broker_map: dict[str, BrokerPosition] = {
            bp.symbol: bp for bp in broker_positions
        }

        all_symbols = set(self._positions.keys()) | set(broker_map.keys())

        for symbol in sorted(all_symbols):
            internal = self._positions.get(symbol)
            broker = broker_map.get(symbol)

            if internal is not None and broker is None:
                discrepancies.append(
                    f"{symbol}: internal has {internal.quantity} shares, "
                    f"broker has no position"
                )
            elif internal is None and broker is not None:
                discrepancies.append(
                    f"{symbol}: internal has no position, "
                    f"broker has {broker.quantity} shares"
                )
            elif internal is not None and broker is not None:
                if internal.quantity != broker.quantity:
                    discrepancies.append(
                        f"{symbol}: quantity mismatch — "
                        f"internal={internal.quantity}, broker={broker.quantity}"
                    )
                if abs(internal.avg_price - broker.avg_price) > 0.01:
                    discrepancies.append(
                        f"{symbol}: avg_price mismatch — "
                        f"internal={internal.avg_price:.2f}, "
                        f"broker={broker.avg_price:.2f}"
                    )

        return discrepancies

    # ── Flatten ─────────────────────────────────────────────────────────

    def flatten_all(self) -> list[Order]:
        """Generate MARKET SELL orders to close every open position."""
        orders: list[Order] = []
        for state in self._positions.values():
            orders.append(
                Order(
                    symbol=state.symbol,
                    side=Side.SELL,
                    quantity=state.quantity,
                    order_type=OrderType.MARKET,
                    reason="flatten_all",
                    strategy_id=state.strategy_id,
                )
            )
        return orders

    # ── Internals ───────────────────────────────────────────────────────

    @staticmethod
    def _to_position(
        state: _PositionState,
        prices: dict[str, float] | None = None,
    ) -> Position:
        price = prices.get(state.symbol, 0.0) if prices else 0.0
        return Position(
            symbol=state.symbol,
            quantity=state.quantity,
            avg_price=state.avg_price,
            current_price=price,
            strategy_id=state.strategy_id,
        )
