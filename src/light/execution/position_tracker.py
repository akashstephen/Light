"""Position Tracker — maintains internal position state with reconciliation.

Tracks positions via the shared accounting ledger, supports EOD reconciliation
against broker-reported positions, and provides portfolio queries.
"""

from __future__ import annotations

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError, ExecutionError
from light.core.types import BrokerPosition, OptionContract, Order, OrderType, Position, Side


class PositionTracker:
    """Tracks positions using the shared portfolio ledger."""

    def __init__(self) -> None:
        self._ledger = PortfolioLedger()

    # ── Fill Processing ─────────────────────────────────────────────────

    def apply_fill(
        self,
        symbol: str,
        side: Side,
        quantity: int,
        price: float,
        strategy_id: str = "",
        cost: float = 0.0,
        option_contract: OptionContract | None = None,
        position_group_id: str = "",
    ) -> Position:
        """Update position on a fill event.

        Uses weighted-average cost for buys. Sells reduce quantity at the
        existing average price while the shared ledger tracks realized PnL.

        Raises:
            ExecutionError: on invalid quantity/price/cost or overselling.
        """
        try:
            return self._ledger.apply_fill(
                symbol,
                side,
                quantity,
                price,
                strategy_id=strategy_id,
                cost=cost,
                option_contract=option_contract,
                position_group_id=position_group_id,
            )
        except AccountingError as exc:
            raise ExecutionError(str(exc)) from exc

    # ── Queries ─────────────────────────────────────────────────────────

    def get_position(
        self,
        symbol: str,
        option_contract: OptionContract | None = None,
        position_group_id: str = "",
    ) -> Position | None:
        """Return the current position for *symbol*, or ``None``."""
        return self._ledger.get_position(
            symbol,
            option_contract,
            position_group_id,
        )

    def get_all_positions(
        self, prices: dict[str, float] | None = None
    ) -> list[Position]:
        """Return a list of all open positions.

        If *prices* is provided, ``current_price`` is replaced from it without
        mutating the tracker state.
        """
        positions = self._ledger.get_all_positions()
        if prices is None:
            return positions
        return [
            Position(
                symbol=position.symbol,
                quantity=position.quantity,
                avg_price=position.avg_price,
                current_price=prices.get(position.instrument_key, 0.0),
                strategy_id=position.strategy_id,
                option_contract=position.option_contract,
                position_group_id=position.position_group_id,
            )
            for position in positions
        ]

    def get_portfolio_value(self, prices: dict[str, float]) -> float:
        """Compute total portfolio market value using supplied prices.

        Raises:
            ExecutionError: if a held symbol is missing from *prices*.
        """
        total = 0.0
        for position in self._ledger.get_all_positions():
            if position.instrument_key not in prices:
                raise ExecutionError(
                    f"No price provided for held instrument {position.instrument_key}"
                )
            total += position.quantity * prices[position.instrument_key]
        return total

    # ── Reconciliation ──────────────────────────────────────────────────

    def reconcile(self, broker_positions: list[BrokerPosition]) -> list[str]:
        """Compare internal state against broker-reported positions.

        Returns a list of human-readable discrepancy messages. An empty list
        means positions are in sync.
        """
        discrepancies: list[str] = []
        broker_map: dict[str, BrokerPosition] = {
            bp.instrument_key: bp for bp in broker_positions
        }
        internal_map = {
            position.instrument_key: position
            for position in self._ledger.get_all_positions()
        }

        all_symbols = set(internal_map) | set(broker_map)

        for symbol in sorted(all_symbols):
            internal = internal_map.get(symbol)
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

    def reset(self) -> None:
        """Clear all in-memory position state before recovery replay."""
        self._ledger = PortfolioLedger()

    # ── Flatten ─────────────────────────────────────────────────────────

    def flatten_all(self) -> list[Order]:
        """Generate MARKET SELL orders to close every open position."""
        return [
            Order(
                symbol=position.symbol,
                side=Side.SELL if position.quantity > 0 else Side.BUY,
                quantity=abs(position.quantity),
                order_type=OrderType.MARKET,
                reason="flatten_all",
                strategy_id=position.strategy_id,
                option_contract=position.option_contract,
                position_group_id=position.position_group_id,
            )
            for position in self._ledger.get_all_positions()
        ]
