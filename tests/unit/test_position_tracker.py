# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Position Tracker module (M-11)."""

from __future__ import annotations

from datetime import date

import pytest

from light.core.errors import ExecutionError
from light.core.types import (
    BrokerPosition,
    Exchange,
    OptionContract,
    OptionType,
    Order,
    OrderType,
    Position,
    ProductType,
    Side,
)
from light.execution.position_tracker import PositionTracker

# ── Helpers ──────────────────────────────────────────────────────────────────


def _broker_pos(
    symbol: str,
    quantity: int,
    avg_price: float,
    *,
    exchange: Exchange = Exchange.NSE,
    product_type: ProductType = ProductType.CNC,
    last_price: float = 0.0,
    pnl: float = 0.0,
    expiry: date | None = None,
    strike: float | None = None,
    option_type: OptionType | None = None,
    lot_size: int = 1,
    position_group_id: str = "",
) -> BrokerPosition:
    return BrokerPosition(
        symbol=symbol,
        exchange=exchange,
        product_type=product_type,
        quantity=quantity,
        avg_price=avg_price,
        last_price=last_price,
        pnl=pnl,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        lot_size=lot_size,
        position_group_id=position_group_id,
    )


# ── Apply Fill — Basic ──────────────────────────────────────────────────────


class TestApplyFillBasic:
    def test_single_buy_creates_position(self) -> None:
        tracker = PositionTracker()
        pos = tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        assert pos.symbol == "RELIANCE"
        assert pos.quantity == 10
        assert pos.avg_price == 2500.0

    def test_single_sell_after_buy(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("INFY", Side.BUY, 20, 1500.0)
        pos = tracker.apply_fill("INFY", Side.SELL, 10, 1600.0)
        assert pos.quantity == 10
        assert pos.avg_price == 1500.0  # avg unchanged on sell

    def test_full_sell_removes_position(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("TCS", Side.BUY, 5, 3000.0)
        pos = tracker.apply_fill("TCS", Side.SELL, 5, 3100.0)
        assert pos.quantity == 0
        assert tracker.get_position("TCS") is None

    def test_sell_returns_fill_price_as_current(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("HDFC", Side.BUY, 10, 2700.0)
        pos = tracker.apply_fill("HDFC", Side.SELL, 10, 2800.0)
        assert pos.current_price == 2800.0


# ── Weighted Average Cost ───────────────────────────────────────────────────


class TestWeightedAverageCost:
    def test_two_buys_at_different_prices(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        pos = tracker.apply_fill("RELIANCE", Side.BUY, 10, 2600.0)
        assert pos.quantity == 20
        assert pos.avg_price == pytest.approx(2550.0)

    def test_three_buys_weighted_average(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("SBIN", Side.BUY, 100, 500.0)
        tracker.apply_fill("SBIN", Side.BUY, 50, 520.0)
        pos = tracker.apply_fill("SBIN", Side.BUY, 50, 480.0)
        expected = (100 * 500 + 50 * 520 + 50 * 480) / 200
        assert pos.quantity == 200
        assert pos.avg_price == pytest.approx(expected)

    def test_buy_sell_buy_recalculates_avg(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("ITC", Side.BUY, 100, 400.0)
        tracker.apply_fill("ITC", Side.SELL, 50, 450.0)
        pos = tracker.apply_fill("ITC", Side.BUY, 50, 420.0)
        expected = (50 * 400 + 50 * 420) / 100
        assert pos.avg_price == pytest.approx(expected)


# ── Fill Validation ─────────────────────────────────────────────────────────


class TestFillValidation:
    def test_zero_quantity_raises(self) -> None:
        tracker = PositionTracker()
        with pytest.raises(ExecutionError, match="positive"):
            tracker.apply_fill("X", Side.BUY, 0, 100.0)

    def test_negative_quantity_raises(self) -> None:
        tracker = PositionTracker()
        with pytest.raises(ExecutionError, match="positive"):
            tracker.apply_fill("X", Side.BUY, -5, 100.0)

    def test_negative_price_raises(self) -> None:
        tracker = PositionTracker()
        with pytest.raises(ExecutionError, match="non-negative"):
            tracker.apply_fill("X", Side.BUY, 10, -1.0)

    def test_oversell_raises(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        with pytest.raises(ExecutionError, match="Cannot sell"):
            tracker.apply_fill("RELIANCE", Side.SELL, 20, 2600.0)

    def test_sell_without_position_raises(self) -> None:
        tracker = PositionTracker()
        with pytest.raises(ExecutionError, match="Cannot sell"):
            tracker.apply_fill("NONEXIST", Side.SELL, 1, 100.0)

    def test_grouped_option_short_open_is_allowed(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        position = tracker.apply_fill(
            "NIFTY",
            Side.SELL,
            25,
            100.0,
            option_contract=contract,
            position_group_id="call-spread-1",
        )

        assert position.quantity == -25
        assert position.position_group_id == "call-spread-1"
        assert tracker.get_position("NIFTY", contract, "call-spread-1") == position

    def test_ungrouped_option_short_open_is_rejected(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        with pytest.raises(ExecutionError, match="requires position_group_id"):
            tracker.apply_fill(
                "NIFTY",
                Side.SELL,
                25,
                100.0,
                option_contract=contract,
            )


# ── Position Queries ────────────────────────────────────────────────────────


class TestPositionQueries:
    def test_get_position_returns_none_for_unknown(self) -> None:
        tracker = PositionTracker()
        assert tracker.get_position("UNKNOWN") is None

    def test_get_position_returns_frozen_position(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("INFY", Side.BUY, 10, 1500.0, strategy_id="strat-1")
        pos = tracker.get_position("INFY")
        assert pos is not None
        assert isinstance(pos, Position)
        assert pos.strategy_id == "strat-1"
        with pytest.raises(AttributeError):
            pos.quantity = 999  # type: ignore[misc]

    def test_get_all_positions_empty(self) -> None:
        tracker = PositionTracker()
        assert tracker.get_all_positions() == []

    def test_get_all_positions_multiple(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        tracker.apply_fill("TCS", Side.BUY, 5, 3000.0)
        positions = tracker.get_all_positions()
        assert len(positions) == 2
        symbols = {p.symbol for p in positions}
        assert symbols == {"RELIANCE", "TCS"}


# ── Portfolio Value ─────────────────────────────────────────────────────────


class TestPortfolioValue:
    def test_portfolio_value_simple(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("A", Side.BUY, 10, 100.0)
        tracker.apply_fill("B", Side.BUY, 20, 50.0)
        value = tracker.get_portfolio_value({"A": 110.0, "B": 55.0})
        assert value == pytest.approx(10 * 110.0 + 20 * 55.0)

    def test_portfolio_value_empty(self) -> None:
        tracker = PositionTracker()
        assert tracker.get_portfolio_value({}) == pytest.approx(0.0)

    def test_portfolio_value_missing_price_raises(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        with pytest.raises(ExecutionError, match="No price"):
            tracker.get_portfolio_value({})


# ── Reconciliation ──────────────────────────────────────────────────────────


class TestReconciliation:
    def test_no_discrepancies(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        broker = [_broker_pos("RELIANCE", 10, 2500.0)]
        assert tracker.reconcile(broker) == []

    def test_quantity_mismatch(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0)
        broker = [_broker_pos("RELIANCE", 15, 2500.0)]
        msgs = tracker.reconcile(broker)
        assert len(msgs) == 1
        assert "quantity mismatch" in msgs[0]

    def test_avg_price_mismatch(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("INFY", Side.BUY, 10, 1500.0)
        broker = [_broker_pos("INFY", 10, 1510.0)]
        msgs = tracker.reconcile(broker)
        assert len(msgs) == 1
        assert "avg_price mismatch" in msgs[0]

    def test_internal_only_position(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("TCS", Side.BUY, 5, 3000.0)
        msgs = tracker.reconcile([])
        assert len(msgs) == 1
        assert "broker has no position" in msgs[0]

    def test_broker_only_position(self) -> None:
        tracker = PositionTracker()
        broker = [_broker_pos("HDFC", 20, 2700.0)]
        msgs = tracker.reconcile(broker)
        assert len(msgs) == 1
        assert "internal has no position" in msgs[0]

    def test_multiple_discrepancies(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("A", Side.BUY, 10, 100.0)
        tracker.apply_fill("B", Side.BUY, 5, 200.0)
        broker = [
            _broker_pos("A", 10, 100.0),
            _broker_pos("C", 8, 300.0),
        ]
        msgs = tracker.reconcile(broker)
        assert any("B" in m for m in msgs)
        assert any("C" in m for m in msgs)

    def test_reconcile_empty_both(self) -> None:
        tracker = PositionTracker()
        assert tracker.reconcile([]) == []

    def test_grouped_option_positions_reconcile_by_position_key(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        tracker.apply_fill(
            "NIFTY",
            Side.BUY,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-1",
        )
        tracker.apply_fill(
            "NIFTY",
            Side.SELL,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-2",
        )

        broker = [
            _broker_pos(
                "NIFTY",
                25,
                100.0,
                exchange=Exchange.NFO,
                product_type=ProductType.NRML,
                expiry=contract.expiry,
                strike=contract.strike,
                option_type=contract.option_type,
                lot_size=contract.lot_size,
                position_group_id="spread-1",
            ),
            _broker_pos(
                "NIFTY",
                -25,
                100.0,
                exchange=Exchange.NFO,
                product_type=ProductType.NRML,
                expiry=contract.expiry,
                strike=contract.strike,
                option_type=contract.option_type,
                lot_size=contract.lot_size,
                position_group_id="spread-2",
            ),
        ]

        assert tracker.reconcile(broker) == []

    def test_live_reconcile_aggregates_offsetting_groups_by_instrument(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        tracker.apply_fill(
            "NIFTY",
            Side.BUY,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-1",
        )
        tracker.apply_fill(
            "NIFTY",
            Side.SELL,
            25,
            120.0,
            option_contract=contract,
            position_group_id="spread-2",
        )

        assert tracker.reconcile_aggregated_by_instrument([]) == []

    def test_live_reconcile_skips_avg_check_for_offsetting_groups(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        tracker.apply_fill(
            "NIFTY",
            Side.BUY,
            25,
            100.0,
            option_contract=contract,
            position_group_id="spread-1",
        )
        tracker.apply_fill(
            "NIFTY",
            Side.SELL,
            10,
            120.0,
            option_contract=contract,
            position_group_id="spread-2",
        )

        broker = [
            _broker_pos(
                "NIFTY",
                15,
                999.0,
                exchange=Exchange.NFO,
                product_type=ProductType.NRML,
                expiry=contract.expiry,
                strike=contract.strike,
                option_type=contract.option_type,
                lot_size=contract.lot_size,
            )
        ]

        assert tracker.reconcile_aggregated_by_instrument(broker) == []


# ── Flatten All ─────────────────────────────────────────────────────────────


class TestFlattenAll:
    def test_flatten_generates_sell_orders(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("RELIANCE", Side.BUY, 10, 2500.0, strategy_id="s1")
        tracker.apply_fill("TCS", Side.BUY, 5, 3000.0, strategy_id="s2")
        orders = tracker.flatten_all()
        assert len(orders) == 2
        for order in orders:
            assert isinstance(order, Order)
            assert order.side is Side.SELL
            assert order.order_type is OrderType.MARKET
            assert order.reason == "flatten_all"
        symbols = {o.symbol for o in orders}
        assert symbols == {"RELIANCE", "TCS"}

    def test_flatten_empty_portfolio(self) -> None:
        tracker = PositionTracker()
        assert tracker.flatten_all() == []

    def test_flatten_preserves_strategy_id(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("INFY", Side.BUY, 10, 1500.0, strategy_id="momentum")
        orders = tracker.flatten_all()
        assert orders[0].strategy_id == "momentum"

    def test_flatten_order_quantities_match(self) -> None:
        tracker = PositionTracker()
        tracker.apply_fill("X", Side.BUY, 42, 100.0)
        orders = tracker.flatten_all()
        assert orders[0].quantity == 42

    def test_flatten_preserves_option_contract_identity(self) -> None:
        tracker = PositionTracker()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        tracker.apply_fill("NIFTY", Side.BUY, 25, 100.0, option_contract=contract)

        orders = tracker.flatten_all()
        assert orders[0].option_contract == contract
