# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Multi-strategy portfolio with per-strategy capital allocation and accounting."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError, LightError
from light.options.greeks import PortfolioGreeks


class PortfolioError(LightError):
    """Error in portfolio management."""


if TYPE_CHECKING:
    from light.core.types import OptionGreeksSnapshot, Position, TradeRecord


@dataclass
class StrategyAllocation:
    """Tracks capital allocation and performance for a single strategy."""

    strategy_id: str
    allocation_pct: float
    max_drawdown: float
    capital_base: float
    current_equity: float
    peak_equity: float
    trades: list[TradeRecord] = field(default_factory=list)


class MultiStrategyPortfolio:
    """Manages multiple strategies running in parallel.

    Each strategy receives a fraction of total capital and is tracked
    independently via its own mark-to-market ledger.
    """

    def __init__(self, total_capital: float) -> None:
        if total_capital <= 0:
            raise PortfolioError("total_capital must be positive")
        self._total_capital = total_capital
        self._strategies: dict[str, StrategyAllocation] = {}
        self._ledgers: dict[str, PortfolioLedger] = {}

    @property
    def total_capital(self) -> float:
        return self._total_capital

    # ── Strategy management ──────────────────────────────────────────────

    def add_strategy(
        self,
        strategy_id: str,
        allocation_pct: float,
        max_drawdown: float,
    ) -> None:
        """Register a strategy with a capital allocation percentage."""
        if strategy_id in self._strategies:
            raise PortfolioError(f"Strategy '{strategy_id}' already exists")
        if not 0 < allocation_pct <= 1.0:
            raise PortfolioError("allocation_pct must be in (0, 1]")
        if not 0 < max_drawdown <= 1.0:
            raise PortfolioError("max_drawdown must be in (0, 1]")

        used = sum(s.allocation_pct for s in self._strategies.values())
        if used + allocation_pct > 1.0 + 1e-9:
            raise PortfolioError(
                f"Total allocation would exceed 100%: "
                f"existing {used:.2%} + new {allocation_pct:.2%}"
            )

        initial_equity = self._total_capital * allocation_pct
        self._ledgers[strategy_id] = PortfolioLedger(
            initial_equity,
            allow_short_positions=True,
        )
        self._strategies[strategy_id] = StrategyAllocation(
            strategy_id=strategy_id,
            allocation_pct=allocation_pct,
            max_drawdown=max_drawdown,
            capital_base=initial_equity,
            current_equity=initial_equity,
            peak_equity=initial_equity,
        )

    def get_allocation(self, strategy_id: str) -> StrategyAllocation:
        """Return the allocation details for a strategy."""
        return self._get_strategy(strategy_id)

    # ── Trade recording ──────────────────────────────────────────────────

    def record_trade(self, strategy_id: str, trade: TradeRecord) -> None:
        """Record a trade and update the strategy's sleeve NAV."""
        alloc = self._get_strategy(strategy_id)
        alloc.trades.append(trade)

        try:
            self._get_ledger(strategy_id).apply_fill(
                trade.symbol,
                trade.side,
                trade.quantity,
                trade.price,
                strategy_id=trade.strategy_id or strategy_id,
                cost=trade.cost.total,
                option_contract=trade.option_contract,
                position_group_id=trade.position_group_id,
            )
        except AccountingError as exc:
            raise PortfolioError(str(exc)) from exc

        self._sync_allocation_state(strategy_id)

    def mark_to_market(
        self, strategy_id: str, prices: dict[str, float]
    ) -> None:
        """Mark a strategy sleeve to market using supplied prices."""
        try:
            self._get_ledger(strategy_id).mark_prices(prices)
        except AccountingError as exc:
            raise PortfolioError(str(exc)) from exc
        self._sync_allocation_state(strategy_id)

    # ── PnL & analytics ──────────────────────────────────────────────────

    def get_strategy_pnl(self, strategy_id: str) -> float:
        """Net PnL for a strategy (current equity minus initial equity)."""
        alloc = self._get_strategy(strategy_id)
        return alloc.current_equity - alloc.capital_base

    def get_strategy_option_greeks(
        self,
        strategy_id: str,
        greeks_by_instrument: dict[str, OptionGreeksSnapshot],
    ) -> PortfolioGreeks:
        """Aggregate signed option Greeks for one strategy sleeve."""
        delta = 0.0
        gamma = 0.0
        theta = 0.0
        vega = 0.0
        rho = 0.0
        missing: list[str] = []

        for position in self._get_ledger(strategy_id).get_all_positions():
            if position.option_contract is None:
                continue
            snapshot = greeks_by_instrument.get(position.instrument_key)
            if snapshot is None:
                missing.append(position.instrument_key)
                continue
            quantity = float(position.quantity)
            delta += quantity * snapshot.delta
            gamma += quantity * snapshot.gamma
            theta += quantity * snapshot.theta
            vega += quantity * snapshot.vega
            rho += quantity * snapshot.rho

        if missing:
            joined = ", ".join(sorted(missing))
            raise PortfolioError(f"Missing Greeks snapshot for: {joined}")

        return PortfolioGreeks(
            delta=delta,
            gamma=gamma,
            theta=theta,
            vega=vega,
            rho=rho,
        )

    def get_portfolio_summary(self) -> dict[str, object]:
        """Portfolio-wide summary with per-strategy breakdown."""
        breakdown: dict[str, dict[str, object]] = {}
        total_equity = 0.0

        for sid, alloc in self._strategies.items():
            ledger = self._get_ledger(sid)
            positions = ledger.get_all_positions()
            pnl = alloc.current_equity - alloc.capital_base
            breakdown[sid] = {
                "allocation_pct": alloc.allocation_pct,
                "capital_base": alloc.capital_base,
                "current_equity": alloc.current_equity,
                "cash": ledger.cash,
                "position_value": ledger.position_value,
                "realized_pnl": ledger.realized_pnl,
                "unrealized_pnl": ledger.unrealized_pnl,
                "pnl": pnl,
                "num_trades": len(alloc.trades),
                "open_positions": [
                    self._position_summary(position)
                    for position in positions
                ],
                "position_groups": self._position_groups(positions),
                "drawdown_breached": self.check_strategy_drawdown(sid),
            }
            total_equity += alloc.current_equity

        return {
            "total_capital": self._total_capital,
            "total_equity": total_equity,
            "total_pnl": total_equity - self._total_capital,
            "strategies": breakdown,
            "correlation": None,  # placeholder for future cross-strategy correlation
        }

    # ── Rebalancing ──────────────────────────────────────────────────────

    def rebalance_allocations(self, new_allocations: dict[str, float]) -> None:
        """Update allocation percentages. Must sum to <= 1.0.

        Flat strategies with no trade history are reseeded to the new allocation
        cash. Strategies that already have trade history keep their existing NAV;
        only the target allocation metadata changes.
        """
        total = sum(new_allocations.values())
        if total > 1.0 + 1e-9:
            raise PortfolioError(
                f"New allocations sum to {total:.4f}, which exceeds 1.0"
            )

        for sid in new_allocations:
            if sid not in self._strategies:
                raise PortfolioError(f"Unknown strategy '{sid}'")

        for pct in new_allocations.values():
            if not 0 < pct <= 1.0:
                raise PortfolioError("Each allocation must be in (0, 1]")

        for sid, pct in new_allocations.items():
            alloc = self._strategies[sid]
            alloc.allocation_pct = pct
            if not alloc.trades:
                initial_equity = self._total_capital * pct
                self._ledgers[sid] = PortfolioLedger(
                    initial_equity,
                    allow_short_positions=True,
                )
                alloc.capital_base = initial_equity
                alloc.current_equity = initial_equity
                alloc.peak_equity = initial_equity
            else:
                self._sync_allocation_state(sid)

    # ── Drawdown ─────────────────────────────────────────────────────────

    def check_strategy_drawdown(self, strategy_id: str) -> bool:
        """Return True if the strategy has exceeded its max drawdown."""
        alloc = self._get_strategy(strategy_id)
        if alloc.peak_equity <= 0:
            return False
        drawdown = (
            alloc.peak_equity - alloc.current_equity
        ) / alloc.peak_equity
        return drawdown > alloc.max_drawdown

    # ── Internals ────────────────────────────────────────────────────────

    def _sync_allocation_state(self, strategy_id: str) -> None:
        alloc = self._get_strategy(strategy_id)
        current_equity = self._get_ledger(strategy_id).total_equity
        alloc.current_equity = current_equity
        if current_equity > alloc.peak_equity:
            alloc.peak_equity = current_equity

    def _get_strategy(self, strategy_id: str) -> StrategyAllocation:
        try:
            return self._strategies[strategy_id]
        except KeyError:
            raise PortfolioError(
                f"Strategy '{strategy_id}' not found"
            ) from None

    def _get_ledger(self, strategy_id: str) -> PortfolioLedger:
        try:
            return self._ledgers[strategy_id]
        except KeyError:
            raise PortfolioError(
                f"Strategy '{strategy_id}' not found"
            ) from None

    @staticmethod
    def _position_summary(position: Position) -> dict[str, object]:
        option_contract = position.option_contract
        return {
            "symbol": position.symbol,
            "instrument_key": position.instrument_key,
            "position_key": position.position_key,
            "position_group_id": position.position_group_id,
            "quantity": position.quantity,
            "avg_price": position.avg_price,
            "current_price": position.current_price,
            "market_value": position.market_value,
            "unrealized_pnl": position.unrealized_pnl,
            "option_contract": (
                None
                if option_contract is None
                else {
                    "underlying": option_contract.underlying,
                    "expiry": option_contract.expiry.isoformat(),
                    "strike": option_contract.strike,
                    "option_type": option_contract.option_type.value,
                    "exchange": option_contract.exchange.value,
                    "lot_size": option_contract.lot_size,
                }
            ),
        }

    @classmethod
    def _position_groups(
        cls,
        positions: list[Position],
    ) -> dict[str, dict[str, object]]:
        groups: dict[str, dict[str, object]] = {}
        for position in positions:
            if not position.position_group_id:
                continue
            group = groups.setdefault(
                position.position_group_id,
                {
                    "num_legs": 0,
                    "market_value": 0.0,
                    "unrealized_pnl": 0.0,
                    "legs": [],
                },
            )
            group["num_legs"] = cast("int", group["num_legs"]) + 1
            group["market_value"] = (
                cast("float", group["market_value"]) + position.market_value
            )
            group["unrealized_pnl"] = (
                cast("float", group["unrealized_pnl"]) + position.unrealized_pnl
            )
            legs = cast("list[dict[str, object]]", group["legs"])
            legs.append(cls._position_summary(position))
        return groups
