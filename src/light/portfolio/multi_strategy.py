"""Multi-strategy portfolio with per-strategy capital allocation and accounting."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from light.core.errors import LightError


class PortfolioError(LightError):
    """Error in portfolio management."""

if TYPE_CHECKING:
    from light.core.types import TradeRecord


@dataclass
class StrategyAllocation:
    """Tracks capital allocation and performance for a single strategy."""

    strategy_id: str
    allocation_pct: float
    max_drawdown: float
    current_equity: float
    peak_equity: float
    trades: list[TradeRecord] = field(default_factory=list)


class MultiStrategyPortfolio:
    """Manages multiple strategies running in parallel.

    Each strategy receives a fraction of total capital and is tracked
    independently for PnL, drawdown, and trade history.
    """

    def __init__(self, total_capital: float) -> None:
        if total_capital <= 0:
            raise PortfolioError("total_capital must be positive")
        self._total_capital = total_capital
        self._strategies: dict[str, StrategyAllocation] = {}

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
        """Register a strategy with a capital allocation percentage.

        Args:
            strategy_id: Unique identifier for the strategy.
            allocation_pct: Fraction of total capital (0, 1].
            max_drawdown: Maximum allowed drawdown as a fraction (0, 1].
        """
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
        self._strategies[strategy_id] = StrategyAllocation(
            strategy_id=strategy_id,
            allocation_pct=allocation_pct,
            max_drawdown=max_drawdown,
            current_equity=initial_equity,
            peak_equity=initial_equity,
        )

    def get_allocation(self, strategy_id: str) -> StrategyAllocation:
        """Return the allocation details for a strategy."""
        return self._get_strategy(strategy_id)

    # ── Trade recording ──────────────────────────────────────────────────

    def record_trade(self, strategy_id: str, trade: TradeRecord) -> None:
        """Record a trade and update the strategy's equity."""
        from light.core.types import Side

        alloc = self._get_strategy(strategy_id)
        alloc.trades.append(trade)

        gross = trade.quantity * trade.price
        cost = trade.cost.total
        if trade.side == Side.BUY:
            alloc.current_equity -= gross + cost
        else:
            alloc.current_equity += gross - cost

        if alloc.current_equity > alloc.peak_equity:
            alloc.peak_equity = alloc.current_equity

    # ── PnL & analytics ──────────────────────────────────────────────────

    def get_strategy_pnl(self, strategy_id: str) -> float:
        """Net PnL for a strategy (current equity minus initial equity)."""
        alloc = self._get_strategy(strategy_id)
        initial = self._total_capital * alloc.allocation_pct
        return alloc.current_equity - initial

    def get_portfolio_summary(self) -> dict[str, object]:
        """Portfolio-wide summary with per-strategy breakdown."""
        breakdown: dict[str, dict[str, object]] = {}
        total_equity = 0.0

        for sid, alloc in self._strategies.items():
            initial = self._total_capital * alloc.allocation_pct
            pnl = alloc.current_equity - initial
            breakdown[sid] = {
                "allocation_pct": alloc.allocation_pct,
                "current_equity": alloc.current_equity,
                "pnl": pnl,
                "num_trades": len(alloc.trades),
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

        All keys must refer to existing strategies.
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
            new_equity = self._total_capital * pct
            alloc.current_equity = new_equity
            alloc.peak_equity = new_equity

    # ── Drawdown ─────────────────────────────────────────────────────────

    def check_strategy_drawdown(self, strategy_id: str) -> bool:
        """Return True if the strategy has exceeded its max drawdown."""
        alloc = self._get_strategy(strategy_id)
        if alloc.peak_equity <= 0:
            return False
        drawdown = (alloc.peak_equity - alloc.current_equity) / alloc.peak_equity
        return drawdown > alloc.max_drawdown

    # ── Internals ────────────────────────────────────────────────────────

    def _get_strategy(self, strategy_id: str) -> StrategyAllocation:
        try:
            return self._strategies[strategy_id]
        except KeyError:
            raise PortfolioError(f"Strategy '{strategy_id}' not found") from None
