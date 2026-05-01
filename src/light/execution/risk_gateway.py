# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Risk Gateway — pre-trade risk checks before order submission (M-13)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from light.core.types import OrderType, Side

if TYPE_CHECKING:
    from light.core.types import Order, PortfolioState


@dataclass(frozen=True)
class RiskLimits:
    """Configurable risk limits for the gateway."""

    max_order_value: float = 500_000.0
    max_position_pct: float = 0.10
    max_daily_orders: int = 50
    max_daily_turnover: float = 5_000_000.0
    max_open_positions: int = 20


@dataclass(frozen=True)
class RiskCheckResult:
    """Outcome of running all pre-trade risk checks on an order."""

    passed: bool
    reasons: tuple[str, ...]
    order: Order


class RiskGateway:
    """Pre-trade risk gatekeeper between strategy signals and order submission."""

    def __init__(self, limits: RiskLimits | None = None) -> None:
        self._limits = limits or RiskLimits()
        self._daily_order_count: int = 0
        self._daily_turnover: float = 0.0
        self._blocked_symbols: set[str] = set()
        self._last_reset_date: date | None = None

    @property
    def limits(self) -> RiskLimits:
        return self._limits

    # ── Public API ───────────────────────────────────────────────────────

    def check_order(
        self,
        order: Order,
        portfolio: PortfolioState,
        current_date: date | None = None,
    ) -> RiskCheckResult:
        """Run all risk checks and return a pass/fail result with reasons."""
        option_reference_date = current_date or portfolio.date
        self._maybe_reset_daily(option_reference_date or date.today())

        reasons: list[str] = []

        self._check_blocked_symbol(order, reasons)
        self._check_option_contract_constraints(
            order,
            portfolio,
            option_reference_date,
            reasons,
        )
        self._check_market_price_reference(order, portfolio, reasons)
        self._check_order_value(order, portfolio, reasons)
        self._check_position_concentration(order, portfolio, reasons)
        self._check_daily_order_count(reasons)
        self._check_daily_turnover(order, portfolio, reasons)
        self._check_open_positions(order, portfolio, reasons)

        passed = len(reasons) == 0
        if passed:
            self._daily_order_count += 1
            self._daily_turnover += _estimate_order_value(order, portfolio)

        return RiskCheckResult(
            passed=passed,
            reasons=tuple(reasons),
            order=order,
        )

    def add_blocked_symbol(self, symbol: str) -> None:
        """Add a symbol to the block list."""
        self._blocked_symbols.add(symbol)

    def remove_blocked_symbol(self, symbol: str) -> None:
        """Remove a symbol from the block list."""
        self._blocked_symbols.discard(symbol)

    def reset_daily_counters(self) -> None:
        """Reset counters at the start of each trading day."""
        self._daily_order_count = 0
        self._daily_turnover = 0.0
        self._last_reset_date = date.today()

    def restore_state(
        self,
        *,
        daily_order_count: int,
        daily_turnover: float,
        last_reset_date: date | None,
    ) -> None:
        """Restore counters from a durable recovery snapshot."""
        if daily_order_count < 0:
            msg = f"daily_order_count must be non-negative, got {daily_order_count}"
            raise ValueError(msg)
        if daily_turnover < 0:
            msg = f"daily_turnover must be non-negative, got {daily_turnover}"
            raise ValueError(msg)
        self._daily_order_count = daily_order_count
        self._daily_turnover = daily_turnover
        self._last_reset_date = last_reset_date

    def _maybe_reset_daily(self, current_date: date) -> None:
        """Auto-reset daily counters on date change."""
        if self._last_reset_date is None or current_date > self._last_reset_date:
            self._daily_order_count = 0
            self._daily_turnover = 0.0
            self._last_reset_date = current_date

    def get_risk_report(self) -> dict[str, Any]:
        """Return a summary of the current risk state."""
        return {
            "daily_order_count": self._daily_order_count,
            "daily_turnover": self._daily_turnover,
            "last_reset_date": (
                self._last_reset_date.isoformat()
                if self._last_reset_date is not None
                else None
            ),
            "max_daily_orders": self._limits.max_daily_orders,
            "max_daily_turnover": self._limits.max_daily_turnover,
            "max_order_value": self._limits.max_order_value,
            "max_position_pct": self._limits.max_position_pct,
            "max_open_positions": self._limits.max_open_positions,
            "blocked_symbols": sorted(self._blocked_symbols),
        }

    # ── Individual checks ────────────────────────────────────────────────

    def _check_blocked_symbol(self, order: Order, reasons: list[str]) -> None:
        if (
            order.symbol in self._blocked_symbols
            or order.instrument_key in self._blocked_symbols
        ):
            reasons.append(f"Symbol {order.symbol} is on the block list")

    def _check_order_value(
        self, order: Order, portfolio: PortfolioState, reasons: list[str]
    ) -> None:
        value = _estimate_order_value(order, portfolio)
        if value > self._limits.max_order_value:
            reasons.append(
                f"Order value {value:.2f} exceeds max {self._limits.max_order_value:.2f}"
            )

    def _check_position_concentration(
        self, order: Order, portfolio: PortfolioState, reasons: list[str]
    ) -> None:
        equity = portfolio.total_equity
        if equity <= 0:
            reasons.append(
                f"Portfolio equity {equity:.2f} is non-positive; cannot assess concentration"
            )
            return

        projected_quantity = _projected_position_quantity(order, portfolio)
        reference_price = _reference_price(order, portfolio)
        projected = abs(projected_quantity) * reference_price

        pct = projected / equity
        if pct > self._limits.max_position_pct:
            reasons.append(
                f"Position concentration {pct:.2%} exceeds max {self._limits.max_position_pct:.2%}"
            )

    def _check_daily_order_count(self, reasons: list[str]) -> None:
        if self._daily_order_count >= self._limits.max_daily_orders:
            reasons.append(
                f"Daily order count {self._daily_order_count} "
                f"would exceed max {self._limits.max_daily_orders}"
            )

    def _check_daily_turnover(
        self, order: Order, portfolio: PortfolioState, reasons: list[str]
    ) -> None:
        value = _estimate_order_value(order, portfolio)
        projected = self._daily_turnover + value
        if projected > self._limits.max_daily_turnover:
            reasons.append(
                f"Daily turnover {projected:.2f} would exceed max "
                f"{self._limits.max_daily_turnover:.2f}"
            )

    def _check_open_positions(
        self, order: Order, portfolio: PortfolioState, reasons: list[str]
    ) -> None:
        projected_quantity = _projected_position_quantity(order, portfolio)
        current_quantity = _current_position_quantity(order, portfolio)
        if projected_quantity == 0 or current_quantity != 0:
            return

        is_new_long = order.side is Side.BUY
        is_new_grouped_option_short = (
            order.side is Side.SELL and order.option_contract is not None
        )
        if not is_new_long and not is_new_grouped_option_short:
            return

        existing_positions = {
            p.position_key for p in portfolio.positions if p.quantity != 0
        }
        if len(existing_positions) >= self._limits.max_open_positions:
            reasons.append(
                f"Open positions {len(existing_positions)} "
                f"would exceed max {self._limits.max_open_positions}"
            )

    def _check_market_price_reference(
        self, order: Order, portfolio: PortfolioState, reasons: list[str]
    ) -> None:
        if order.order_type not in {OrderType.MARKET, OrderType.SL_M}:
            return
        if _estimate_order_value(order, portfolio) > 0.0:
            return
        reasons.append(
            f"Market order {order.symbol} has no price reference; "
            "provide limit_price or an existing marked position"
        )

    def _check_option_contract_constraints(
        self,
        order: Order,
        portfolio: PortfolioState,
        current_date: date | None,
        reasons: list[str],
    ) -> None:
        contract = order.option_contract
        if contract is None:
            self._check_unsupported_short(order, portfolio, reasons)
            return

        if order.quantity % contract.lot_size != 0:
            reasons.append(
                f"Option order quantity {order.quantity} must align to lot size {contract.lot_size}"
            )

        if current_date is not None and contract.expiry < current_date:
            reasons.append(
                f"Option contract {contract.contract_key} expired on {contract.expiry.isoformat()}"
            )

        if order.side is not Side.SELL:
            return

        projected_quantity = _projected_position_quantity(order, portfolio)
        if projected_quantity >= 0:
            return

        if not order.position_group_id:
            reasons.append("Opening short option positions requires position_group_id")
        if current_date is not None and contract.expiry <= current_date:
            reasons.append("Short option legs must be closed before expiry")

    def _check_unsupported_short(
        self,
        order: Order,
        portfolio: PortfolioState,
        reasons: list[str],
    ) -> None:
        if order.side is not Side.SELL:
            return
        if _projected_position_quantity(order, portfolio) >= 0:
            return
        reasons.append(f"Short selling {order.symbol} is not supported by the execution gateway")


# ── Helpers ──────────────────────────────────────────────────────────────────


def _estimate_order_value(order: Order, portfolio: PortfolioState) -> float:
    """Estimate the monetary value of an order.

    Returns 0.0 if no price reference is available (avoids crashing risk checks).
    """
    if order.limit_price is not None:
        return order.quantity * order.limit_price

    for pos in portfolio.positions:
        if pos.instrument_key == order.instrument_key:
            return order.quantity * pos.current_price

    return 0.0


def _current_position_quantity(order: Order, portfolio: PortfolioState) -> int:
    for pos in portfolio.positions:
        if pos.position_key == order.position_key:
            return pos.quantity
    return 0


def _reference_price(order: Order, portfolio: PortfolioState) -> float:
    if order.limit_price is not None:
        return order.limit_price
    for pos in portfolio.positions:
        if pos.position_key == order.position_key:
            return pos.current_price
    return 0.0


def _projected_position_quantity(order: Order, portfolio: PortfolioState) -> int:
    current_quantity = _current_position_quantity(order, portfolio)
    signed_delta = order.quantity if order.side is Side.BUY else -order.quantity
    return current_quantity + signed_delta
