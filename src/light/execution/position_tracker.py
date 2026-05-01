# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Position Tracker — maintains internal position state with reconciliation.

Tracks positions via the shared accounting ledger, supports EOD reconciliation
against broker-reported positions, and provides portfolio queries.
"""

from __future__ import annotations

from dataclasses import dataclass

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError, ExecutionError
from light.core.types import BrokerPosition, OptionContract, Order, OrderType, Position, Side


class PositionTracker:
    """Tracks positions using the shared portfolio ledger."""

    def __init__(self) -> None:
        self._ledger = PortfolioLedger(allow_short_positions=True)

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
            self._validate_supported_short(
                symbol=symbol,
                side=side,
                quantity=quantity,
                option_contract=option_contract,
                position_group_id=position_group_id,
            )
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
        broker_map = {
            broker_position.position_key: _ReconciliationSnapshot(
                quantity=broker_position.quantity,
                avg_price=broker_position.avg_price,
            )
            for broker_position in broker_positions
        }
        internal_map = {
            position.position_key: _ReconciliationSnapshot(
                quantity=position.quantity,
                avg_price=position.avg_price,
            )
            for position in self._ledger.get_all_positions()
        }
        return _compare_reconciliation_maps(internal_map, broker_map)

    def reconcile_aggregated_by_instrument(
        self,
        broker_positions: list[BrokerPosition],
    ) -> list[str]:
        """Reconcile against brokers that collapse grouped positions by instrument."""
        internal_map = _aggregate_internal_positions(self._ledger.get_all_positions())
        broker_map = _aggregate_broker_positions(broker_positions)
        return _compare_reconciliation_maps(internal_map, broker_map)

    def reset(self) -> None:
        """Clear all in-memory position state before recovery replay."""
        self._ledger = PortfolioLedger(allow_short_positions=True)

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

    def _validate_supported_short(
        self,
        *,
        symbol: str,
        side: Side,
        quantity: int,
        option_contract: OptionContract | None,
        position_group_id: str,
    ) -> None:
        if side is not Side.SELL:
            return

        current = self._ledger.get_position(symbol, option_contract, position_group_id)
        held_quantity = 0 if current is None else max(current.quantity, 0)
        if quantity <= held_quantity:
            return

        if option_contract is None:
            msg = f"Cannot sell {quantity} of {symbol}: only {held_quantity} held"
            raise AccountingError(msg)
        if not position_group_id:
            msg = "Opening short option positions requires position_group_id"
            raise AccountingError(msg)


@dataclass(frozen=True)
class _ReconciliationSnapshot:
    quantity: int
    avg_price: float | None


@dataclass
class _AggregateAccumulator:
    quantity: int = 0
    signed_notional: float = 0.0
    saw_long: bool = False
    saw_short: bool = False

    def add(self, *, quantity: int, avg_price: float) -> None:
        self.quantity += quantity
        self.signed_notional += quantity * avg_price
        self.saw_long = self.saw_long or quantity > 0
        self.saw_short = self.saw_short or quantity < 0

    def snapshot(self) -> _ReconciliationSnapshot | None:
        if self.quantity == 0:
            return None

        if self.saw_long and self.saw_short:
            return _ReconciliationSnapshot(quantity=self.quantity, avg_price=None)
        return _ReconciliationSnapshot(
            quantity=self.quantity,
            avg_price=self.signed_notional / self.quantity,
        )


def _compare_reconciliation_maps(
    internal_map: dict[str, _ReconciliationSnapshot],
    broker_map: dict[str, _ReconciliationSnapshot],
) -> list[str]:
    discrepancies: list[str] = []
    all_keys = set(internal_map) | set(broker_map)

    for key in sorted(all_keys):
        internal = internal_map.get(key)
        broker = broker_map.get(key)

        if internal is not None and broker is None:
            discrepancies.append(
                f"{key}: internal has {internal.quantity} shares, "
                f"broker has no position"
            )
            continue
        if internal is None and broker is not None:
            discrepancies.append(
                f"{key}: internal has no position, "
                f"broker has {broker.quantity} shares"
            )
            continue
        if internal is None or broker is None:
            continue

        if internal.quantity != broker.quantity:
            discrepancies.append(
                f"{key}: quantity mismatch — "
                f"internal={internal.quantity}, broker={broker.quantity}"
            )
        if (
            internal.avg_price is not None
            and broker.avg_price is not None
            and abs(internal.avg_price - broker.avg_price) > 0.01
        ):
            discrepancies.append(
                f"{key}: avg_price mismatch — "
                f"internal={internal.avg_price:.2f}, "
                f"broker={broker.avg_price:.2f}"
            )

    return discrepancies


def _aggregate_internal_positions(
    positions: list[Position],
) -> dict[str, _ReconciliationSnapshot]:
    aggregates: dict[str, _AggregateAccumulator] = {}
    for position in positions:
        accumulator = aggregates.setdefault(position.instrument_key, _AggregateAccumulator())
        accumulator.add(quantity=position.quantity, avg_price=position.avg_price)

    snapshots: dict[str, _ReconciliationSnapshot] = {}
    for key, accumulator in aggregates.items():
        snapshot = accumulator.snapshot()
        if snapshot is not None:
            snapshots[key] = snapshot
    return snapshots


def _aggregate_broker_positions(
    broker_positions: list[BrokerPosition],
) -> dict[str, _ReconciliationSnapshot]:
    aggregates: dict[str, _AggregateAccumulator] = {}
    for broker_position in broker_positions:
        accumulator = aggregates.setdefault(
            broker_position.instrument_key,
            _AggregateAccumulator(),
        )
        accumulator.add(
            quantity=broker_position.quantity,
            avg_price=broker_position.avg_price,
        )

    snapshots: dict[str, _ReconciliationSnapshot] = {}
    for key, accumulator in aggregates.items():
        snapshot = accumulator.snapshot()
        if snapshot is not None:
            snapshots[key] = snapshot
    return snapshots
