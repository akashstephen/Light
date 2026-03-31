"""Tests for the shared accounting ledger."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError
from light.core.types import Side


class TestPortfolioLedger:
    def test_buy_fill_preserves_equity_without_cost(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)

        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0)

        assert ledger.cash == pytest.approx(500.0)
        assert ledger.position_value == pytest.approx(500.0)
        assert ledger.total_equity == pytest.approx(1_000.0)
        assert ledger.realized_pnl == pytest.approx(0.0)

    def test_buy_cost_reduces_equity_immediately(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)

        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0, cost=5.0)

        assert ledger.cash == pytest.approx(495.0)
        assert ledger.total_equity == pytest.approx(995.0)
        assert ledger.realized_pnl == pytest.approx(-5.0)
        assert ledger.unrealized_pnl == pytest.approx(0.0)

    def test_sell_realizes_pnl_net_of_costs(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)
        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0, cost=5.0)

        ledger.apply_fill("RELIANCE", Side.SELL, 5, 110.0, cost=5.0)

        assert ledger.cash == pytest.approx(1_040.0)
        assert ledger.position_value == pytest.approx(0.0)
        assert ledger.realized_pnl == pytest.approx(40.0)
        assert ledger.total_equity == pytest.approx(1_040.0)

    def test_mark_prices_updates_unrealized_pnl(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)
        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0)

        ledger.mark_prices({"RELIANCE": 110.0})
        snapshot = ledger.snapshot(date(2024, 1, 15))

        assert snapshot.date == date(2024, 1, 15)
        assert snapshot.unrealized_pnl == pytest.approx(50.0)
        assert snapshot.net_pnl == pytest.approx(50.0)
        assert snapshot.total_equity == pytest.approx(1_050.0)

    def test_oversell_raises(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)
        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0)

        with pytest.raises(AccountingError, match="Cannot sell"):
            ledger.apply_fill("RELIANCE", Side.SELL, 10, 110.0)

    def test_negative_mark_price_raises(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)
        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0)

        with pytest.raises(AccountingError, match="non-negative"):
            ledger.mark_prices({"RELIANCE": -1.0})
