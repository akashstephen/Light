# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the shared accounting ledger."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.accounting import PortfolioLedger
from light.core.errors import AccountingError
from light.core.types import Exchange, OptionContract, OptionType, Side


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

    def test_short_sell_preserves_equity_when_enabled(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0, allow_short_positions=True)

        ledger.apply_fill("RELIANCE", Side.SELL, 5, 100.0)

        assert ledger.cash == pytest.approx(1_500.0)
        assert ledger.position_value == pytest.approx(-500.0)
        assert ledger.total_equity == pytest.approx(1_000.0)
        assert ledger.realized_pnl == pytest.approx(0.0)

    def test_buy_to_cover_realizes_short_pnl(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0, allow_short_positions=True)
        ledger.apply_fill("RELIANCE", Side.SELL, 5, 100.0, cost=2.0)

        ledger.apply_fill("RELIANCE", Side.BUY, 5, 80.0, cost=2.0)

        assert ledger.cash == pytest.approx(1_096.0)
        assert ledger.position_value == pytest.approx(0.0)
        assert ledger.realized_pnl == pytest.approx(96.0)
        assert ledger.total_equity == pytest.approx(1_096.0)

    def test_negative_mark_price_raises(self) -> None:
        ledger = PortfolioLedger(initial_cash=1_000.0)
        ledger.apply_fill("RELIANCE", Side.BUY, 5, 100.0)

        with pytest.raises(AccountingError, match="non-negative"):
            ledger.mark_prices({"RELIANCE": -1.0})

    def test_option_positions_are_distinct_by_contract(self) -> None:
        ledger = PortfolioLedger(initial_cash=100_000.0)
        near = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23500.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        ledger.apply_fill("NIFTY", Side.BUY, 25, 100.0, option_contract=near)
        ledger.apply_fill("NIFTY", Side.BUY, 25, 80.0, option_contract=far)

        positions = ledger.get_all_positions()
        assert len(positions) == 2
        assert {position.instrument_key for position in positions} == {
            near.contract_key,
            far.contract_key,
        }

    def test_option_mark_prices_use_contract_keys(self) -> None:
        ledger = PortfolioLedger(initial_cash=100_000.0)
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        ledger.apply_fill("NIFTY", Side.BUY, 25, 100.0, option_contract=contract)
        ledger.mark_prices({contract.contract_key: 120.0})

        position = ledger.get_position("NIFTY", contract)
        assert position is not None
        assert position.current_price == pytest.approx(120.0)

    def test_same_contract_positions_are_distinct_by_group_id(self) -> None:
        ledger = PortfolioLedger(initial_cash=100_000.0, allow_short_positions=True)
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        ledger.apply_fill(
            "NIFTY",
            Side.SELL,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-a",
        )
        ledger.apply_fill(
            "NIFTY",
            Side.BUY,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-b",
        )

        positions = ledger.get_all_positions()
        assert len(positions) == 2
        assert {position.position_group_id for position in positions} == {
            "spread-a",
            "spread-b",
        }
        assert {position.position_key for position in positions} == {
            f"{contract.contract_key}::spread-a",
            f"{contract.contract_key}::spread-b",
        }
