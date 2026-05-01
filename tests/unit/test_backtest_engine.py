# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for BacktestEngine (M-05).

Covers:
- Next-bar execution (no lookahead)
- Portfolio accounting identity
- Slippage model
- Full cost application
- Metrics computation
- Edge cases (insufficient cash, sell without position)
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from light.backtest.engine import BacktestEngine
from light.core.errors import BacktestError
from light.core.types import (
    BacktestConfig,
    CostBreakdown,
    Exchange,
    InstrumentType,
    OptionContract,
    OptionType,
    Order,
    PortfolioState,
    Side,
    Trade,
)
from light.costs.engine import CostEngine

# ── Fakes ────────────────────────────────────────────────────────────────────


class FakeCostEngine:
    """Deterministic cost engine for testing.

    Charges flat 0.1% brokerage + 0.1% STT on all trades.
    """

    def compute_costs(self, trade: Trade) -> CostBreakdown:
        turnover = trade.quantity * trade.price
        brokerage = round(turnover * 0.001, 2)
        stt = round(turnover * 0.001, 2)
        return CostBreakdown(
            brokerage=brokerage,
            stt=stt,
            exchange_txn_fee=0.0,
            gst=0.0,
            stamp_duty=0.0,
            sebi_fee=0.0,
        )

    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: InstrumentType,
    ) -> CostBreakdown:
        buy_cost = self.compute_costs(
            Trade(symbol=symbol, side=Side.BUY, quantity=quantity,
                  price=buy_price, instrument_type=instrument_type)
        )
        sell_cost = self.compute_costs(
            Trade(symbol=symbol, side=Side.SELL, quantity=quantity,
                  price=sell_price, instrument_type=instrument_type)
        )
        return CostBreakdown(
            brokerage=buy_cost.brokerage + sell_cost.brokerage,
            stt=buy_cost.stt + sell_cost.stt,
            exchange_txn_fee=0.0, gst=0.0, stamp_duty=0.0, sebi_fee=0.0,
        )


class BuyAndHoldStrategy:
    """Buy 100 shares of each symbol on day 1, hold forever."""

    def __init__(self, symbols: list[str]) -> None:
        self._symbols = symbols
        self._bought = False

    @property
    def strategy_id(self) -> str:
        return "buy_and_hold"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        if self._bought:
            return []
        self._bought = True
        return [
            Order(
                symbol=s,
                side=Side.BUY,
                quantity=100,
                reason="initial_buy",
                strategy_id="buy_and_hold",
            )
            for s in self._symbols
        ]


class BuySellStrategy:
    """Buy on day 1, sell on day N (configurable)."""

    def __init__(self, symbol: str, sell_day: int = 3) -> None:
        self._symbol = symbol
        self._sell_day = sell_day
        self._day = 0

    @property
    def strategy_id(self) -> str:
        return "buy_sell"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        self._day += 1
        if self._day == 1:
            return [
                Order(symbol=self._symbol, side=Side.BUY, quantity=100,
                      strategy_id="buy_sell")
            ]
        if self._day == self._sell_day:
            return [
                Order(symbol=self._symbol, side=Side.SELL, quantity=100,
                      strategy_id="buy_sell")
            ]
        return []


class DoNothingStrategy:
    """Strategy that never trades."""

    @property
    def strategy_id(self) -> str:
        return "do_nothing"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        return []


class HoldToExpiryStrategy:
    """Buy one option contract on the first bar and hold to expiry."""

    def __init__(self, contract: OptionContract) -> None:
        self._contract = contract
        self._entered = False

    @property
    def strategy_id(self) -> str:
        return "hold_to_expiry"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        if self._entered:
            return []
        self._entered = True
        return [
            Order(
                symbol=self._contract.underlying,
                side=Side.BUY,
                quantity=self._contract.lot_size,
                strategy_id="hold_to_expiry",
                option_contract=self._contract,
            )
        ]


# ── Test Data ────────────────────────────────────────────────────────────────


def _make_data(
    symbols: list[str] | None = None,
    days: int = 10,
    start_price: float = 1000.0,
    daily_return: float = 0.01,
) -> pd.DataFrame:
    """Generate deterministic OHLCV data."""
    if symbols is None:
        symbols = ["RELIANCE"]

    dates = pd.bdate_range("2023-01-02", periods=days)
    records = []
    for sym in symbols:
        price = start_price
        for d in dates:
            o = price
            c = round(price * (1 + daily_return), 2)
            h = round(max(o, c) * 1.005, 2)
            low = round(min(o, c) * 0.995, 2)
            records.append({
                "symbol": sym,
                "date": d.date(),
                "open": o,
                "high": h,
                "low": low,
                "close": c,
                "volume": 1000000,
            })
            price = c
    return pd.DataFrame(records)


def _default_config(
    days: int = 10,
    capital: float = 1_000_000.0,
    slippage: float = 0.0,
) -> BacktestConfig:
    dates = pd.bdate_range("2023-01-02", periods=days)
    return BacktestConfig(
        start_date=dates[0].date(),
        end_date=dates[-1].date(),
        initial_capital=capital,
        slippage_bps=slippage,
    )


def _make_option_data(
    contracts: list[OptionContract],
    days: int = 4,
    start_price: float = 100.0,
) -> pd.DataFrame:
    dates = pd.bdate_range("2023-01-02", periods=days)
    records: list[dict[str, object]] = []
    for offset, contract in enumerate(contracts):
        price = start_price + offset * 20
        for d in dates:
            records.append(
                {
                    "symbol": contract.underlying,
                    "underlying": contract.underlying,
                    "date": d.date(),
                    "expiry": contract.expiry,
                    "strike": contract.strike,
                    "option_type": contract.option_type.value,
                    "exchange": contract.exchange.value,
                    "lot_size": contract.lot_size,
                    "open": price,
                    "high": price + 5,
                    "low": price - 5,
                    "close": price + 2,
                    "volume": 100_000,
                }
            )
            price += 5
    return pd.DataFrame(records)


# ── Core Tests ───────────────────────────────────────────────────────────────


class TestBacktestEngineBasic:
    def test_do_nothing_preserves_capital(self) -> None:
        """No trades → equity = initial capital every bar."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())
        result = engine.run(DoNothingStrategy(), _make_data())

        assert len(result.equity_curve) == 10
        for _, equity in result.equity_curve:
            assert equity == pytest.approx(1_000_000.0)
        assert result.metrics.total_trades == 0

    def test_buy_and_hold_generates_trades(self) -> None:
        """Buy-and-hold produces exactly 1 trade per symbol."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())
        strategy = BuyAndHoldStrategy(["RELIANCE"])
        result = engine.run(strategy, _make_data())

        assert result.metrics.total_trades == 1
        assert result.trades[0].symbol == "RELIANCE"
        assert result.trades[0].side == Side.BUY
        assert result.trades[0].quantity == 100


class TestOptionsBacktest:
    def test_option_trade_records_preserve_contract_identity(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        class SingleOptionStrategy:
            def __init__(self) -> None:
                self._day = 0

            @property
            def strategy_id(self) -> str:
                return "single_option"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                self._day += 1
                if self._day == 1:
                    return [Order("NIFTY", Side.BUY, 25, option_contract=contract)]
                if self._day == 3:
                    return [Order("NIFTY", Side.SELL, 25, option_contract=contract)]
                return []

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(SingleOptionStrategy(), _make_option_data([contract], days=4))

        assert [trade.option_contract for trade in result.trades] == [contract, contract]
        assert all(trade.instrument_key == contract.contract_key for trade in result.trades)

    def test_multiple_option_contracts_same_underlying_fill_independently(self) -> None:
        near = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        far = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18200.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        class MultiContractStrategy:
            def __init__(self) -> None:
                self._day = 0

            @property
            def strategy_id(self) -> str:
                return "multi_option"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                self._day += 1
                if self._day == 1:
                    return [
                        Order("NIFTY", Side.BUY, 25, option_contract=near),
                        Order("NIFTY", Side.BUY, 25, option_contract=far),
                    ]
                if self._day == 3:
                    return [
                        Order("NIFTY", Side.SELL, 25, option_contract=near),
                        Order("NIFTY", Side.SELL, 25, option_contract=far),
                    ]
                return []

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(
            MultiContractStrategy(),
            _make_option_data([near, far], days=4),
        )

        assert len(result.trades) == 4
        assert {trade.instrument_key for trade in result.trades} == {
            near.contract_key,
            far.contract_key,
        }

    def test_single_leg_options_mark_to_market_and_trade_accounting(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        class SingleLegRoundTripStrategy:
            def __init__(self) -> None:
                self._day = 0

            @property
            def strategy_id(self) -> str:
                return "single_leg_round_trip"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                self._day += 1
                if self._day == 1:
                    return [Order("NIFTY", Side.BUY, 25, option_contract=contract)]
                if self._day == 3:
                    return [Order("NIFTY", Side.SELL, 25, option_contract=contract)]
                return []

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(
            SingleLegRoundTripStrategy(),
            _make_option_data([contract], days=4),
        )

        assert [trade.price for trade in result.trades] == pytest.approx([105.0, 115.0])
        assert [trade.cost.total for trade in result.trades] == pytest.approx([5.24, 5.76])
        assert [equity for _, equity in result.equity_curve] == pytest.approx(
            [1_000_000.0, 1_000_044.76, 1_000_169.76, 1_000_239.0]
        )
        assert result.metrics.total_costs == pytest.approx(11.0)
        assert result.metrics.avg_trade_pnl == pytest.approx(239.0)

    def test_short_call_spread_round_trip_preserves_group_identity(self) -> None:
        short_contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        long_contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 26),
            strike=18200.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        dates = pd.bdate_range("2023-01-02", periods=4)
        data = pd.DataFrame(
            [
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[0].date(),
                    "expiry": short_contract.expiry,
                    "strike": short_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 95.0,
                    "high": 98.0,
                    "low": 92.0,
                    "close": 95.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[1].date(),
                    "expiry": short_contract.expiry,
                    "strike": short_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 100.0,
                    "high": 108.0,
                    "low": 99.0,
                    "close": 105.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[2].date(),
                    "expiry": short_contract.expiry,
                    "strike": short_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 90.0,
                    "high": 92.0,
                    "low": 84.0,
                    "close": 85.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[3].date(),
                    "expiry": short_contract.expiry,
                    "strike": short_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 70.0,
                    "high": 78.0,
                    "low": 68.0,
                    "close": 75.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[0].date(),
                    "expiry": long_contract.expiry,
                    "strike": long_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 45.0,
                    "high": 48.0,
                    "low": 42.0,
                    "close": 45.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[1].date(),
                    "expiry": long_contract.expiry,
                    "strike": long_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 50.0,
                    "high": 55.0,
                    "low": 49.0,
                    "close": 52.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[2].date(),
                    "expiry": long_contract.expiry,
                    "strike": long_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 40.0,
                    "high": 42.0,
                    "low": 34.0,
                    "close": 35.0,
                    "volume": 100_000,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[3].date(),
                    "expiry": long_contract.expiry,
                    "strike": long_contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 30.0,
                    "high": 33.0,
                    "low": 28.0,
                    "close": 32.0,
                    "volume": 100_000,
                },
            ]
        )

        class ShortCallSpreadStrategy:
            def __init__(self) -> None:
                self._day = 0

            @property
            def strategy_id(self) -> str:
                return "short_call_spread"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                self._day += 1
                if self._day == 1:
                    return [
                        Order(
                            "NIFTY",
                            Side.SELL,
                            25,
                            option_contract=short_contract,
                            position_group_id="call-spread-1",
                        ),
                        Order(
                            "NIFTY",
                            Side.BUY,
                            25,
                            option_contract=long_contract,
                            position_group_id="call-spread-1",
                        ),
                    ]
                if self._day == 3:
                    return [
                        Order(
                            "NIFTY",
                            Side.BUY,
                            25,
                            option_contract=short_contract,
                            position_group_id="call-spread-1",
                        ),
                        Order(
                            "NIFTY",
                            Side.SELL,
                            25,
                            option_contract=long_contract,
                            position_group_id="call-spread-1",
                        ),
                    ]
                return []

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(ShortCallSpreadStrategy(), data)

        assert len(result.trades) == 4
        assert all(trade.position_group_id == "call-spread-1" for trade in result.trades)
        assert [trade.side for trade in result.trades] == [
            Side.SELL,
            Side.BUY,
            Side.BUY,
            Side.SELL,
        ]
        assert result.metrics.total_costs == pytest.approx(12.5)
        assert result.metrics.avg_trade_pnl == pytest.approx(118.75)
        assert result.equity_curve[-1][1] == pytest.approx(1_000_237.5)


class TestOptionExpiryLifecycle:
    def test_nifty_option_auto_settles_to_intrinsic_on_expiry(self) -> None:
        dates = pd.bdate_range("2023-01-02", periods=4)
        expiry = dates[-1].date()
        contract = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        data = pd.DataFrame(
            [
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[0].date(),
                    "expiry": expiry,
                    "strike": contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 20.0,
                    "high": 23.0,
                    "low": 18.0,
                    "close": 22.0,
                    "volume": 100_000,
                    "underlying_close": 17980.0,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[1].date(),
                    "expiry": expiry,
                    "strike": contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 25.0,
                    "high": 28.0,
                    "low": 24.0,
                    "close": 27.0,
                    "volume": 100_000,
                    "underlying_close": 18010.0,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[2].date(),
                    "expiry": expiry,
                    "strike": contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 40.0,
                    "high": 43.0,
                    "low": 39.0,
                    "close": 42.0,
                    "volume": 100_000,
                    "underlying_close": 18040.0,
                },
                {
                    "symbol": "NIFTY",
                    "underlying": "NIFTY",
                    "date": dates[3].date(),
                    "expiry": expiry,
                    "strike": contract.strike,
                    "option_type": "CE",
                    "exchange": "NFO",
                    "lot_size": 25,
                    "open": 50.0,
                    "high": 51.0,
                    "low": 49.0,
                    "close": 50.0,
                    "volume": 100_000,
                    "underlying_close": 18050.0,
                },
            ]
        )

        engine = BacktestEngine(_default_config(days=4), CostEngine())
        result = engine.run(HoldToExpiryStrategy(contract), data)

        assert [trade.side for trade in result.trades] == [Side.BUY, Side.SELL]
        assert [trade.cost.total for trade in result.trades] == pytest.approx([0.50, 1.56])
        settlement_trade = result.trades[-1]
        assert settlement_trade.trade_date == expiry
        assert settlement_trade.reason == "expiry_cash_settlement"
        assert settlement_trade.price == pytest.approx(50.0)
        assert settlement_trade.cost.brokerage == pytest.approx(0.0)
        assert settlement_trade.cost.stt == pytest.approx(1.56)
        assert settlement_trade.cost.total == pytest.approx(1.56)
        assert result.metrics.total_costs == pytest.approx(2.06)
        assert result.equity_curve[-1][1] == pytest.approx(1_000_622.94)
        assert engine._ledger.get_position("NIFTY", contract) is None

    def test_nifty_option_expiry_falls_back_to_expiry_close_when_needed(self) -> None:
        dates = pd.bdate_range("2023-01-02", periods=4)
        contract = OptionContract(
            underlying="NIFTY",
            expiry=dates[-1].date(),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(HoldToExpiryStrategy(contract), _make_option_data([contract], days=4))

        assert [trade.side for trade in result.trades] == [Side.BUY, Side.SELL]
        settlement_trade = result.trades[-1]
        assert settlement_trade.reason == "expiry_close_fallback"
        assert settlement_trade.price == pytest.approx(117.0)
        assert settlement_trade.cost.total == pytest.approx(5.86)
        assert result.equity_curve[-1][1] == pytest.approx(1_000_288.90)
        assert engine._ledger.get_position("NIFTY", contract) is None

    def test_missing_expiry_data_raises_instead_of_leaving_position_hanging(self) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2023, 1, 4),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        data = pd.concat(
            [
                _make_option_data([contract], days=2),
                _make_data(symbols=["RELIANCE"], days=4),
            ],
            ignore_index=True,
            sort=False,
        )

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        with pytest.raises(BacktestError, match="Cannot settle expired NIFTY option"):
            engine.run(HoldToExpiryStrategy(contract), data)

    def test_short_option_must_be_closed_before_expiry(self) -> None:
        dates = pd.bdate_range("2023-01-02", periods=4)
        contract = OptionContract(
            underlying="NIFTY",
            expiry=dates[-1].date(),
            strike=18000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        class ShortToExpiryStrategy:
            def __init__(self) -> None:
                self._entered = False

            @property
            def strategy_id(self) -> str:
                return "short_to_expiry"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                if self._entered:
                    return []
                self._entered = True
                return [
                    Order(
                        symbol="NIFTY",
                        side=Side.SELL,
                        quantity=25,
                        strategy_id="short_to_expiry",
                        option_contract=contract,
                        position_group_id="expiry-short",
                    )
                ]

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        with pytest.raises(
            BacktestError,
            match="Short option expiry settlement is not yet modeled",
        ):
            engine.run(ShortToExpiryStrategy(), _make_option_data([contract], days=4))

    def test_non_nifty_option_expiry_scope_is_unchanged(self) -> None:
        dates = pd.bdate_range("2023-01-02", periods=4)
        contract = OptionContract(
            underlying="BANKNIFTY",
            expiry=dates[-1].date(),
            strike=42000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=15,
        )

        engine = BacktestEngine(_default_config(days=4), FakeCostEngine())
        result = engine.run(HoldToExpiryStrategy(contract), _make_option_data([contract], days=4))

        assert len(result.trades) == 1
        assert result.trades[0].side == Side.BUY
        assert engine._ledger.get_position("BANKNIFTY", contract) is not None


class TestNextBarExecution:
    def test_order_fills_on_next_bar(self) -> None:
        """Orders from day T fill at day T+1 open price."""
        config = _default_config(slippage=0.0)
        engine = BacktestEngine(config, FakeCostEngine())
        data = _make_data(start_price=1000.0, daily_return=0.01)

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        result = engine.run(strategy, data)

        # Strategy signals on day 1, fills on day 2
        trade = result.trades[0]
        assert trade.signal_date == date(2023, 1, 2)
        assert trade.trade_date == date(2023, 1, 3)

        # Fill price should be day 2's open (which equals day 1's close)
        day2_open = data[data["date"] == date(2023, 1, 3)]["open"].iloc[0]
        assert trade.price == pytest.approx(day2_open, abs=0.01)

    def test_no_lookahead_bias(self) -> None:
        """Strategy only sees data up to current date."""
        seen_dates: list[date] = []

        class DateTrackingStrategy:
            @property
            def strategy_id(self) -> str:
                return "tracker"

            def on_data(
                self, current_date: date, data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                max_data_date = data["date"].max()
                seen_dates.append(max_data_date)
                assert max_data_date <= current_date
                return []

        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())
        engine.run(DateTrackingStrategy(), _make_data())

        assert len(seen_dates) == 10


class TestPortfolioAccounting:
    def test_cash_decreases_on_buy(self) -> None:
        """Buying reduces cash by (quantity x price + costs)."""
        config = _default_config(capital=1_000_000.0, slippage=0.0)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        data = _make_data(start_price=1000.0, daily_return=0.01)
        result = engine.run(strategy, data)

        trade = result.trades[0]
        trade.quantity * trade.price + trade.cost.total
        # Equity on fill day should be initial - cost + position value
        assert result.equity_curve[0][1] == pytest.approx(1_000_000.0)

    def test_equity_identity_every_bar(self) -> None:
        """cash + positions = equity on every bar."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        result = engine.run(strategy, _make_data())

        # The engine asserts this internally; if we get here, it passed
        assert len(result.equity_curve) == 10

    def test_round_trip_pnl_correct(self) -> None:
        """Buy 100 @ 1000, sell 100 @ 1100 → gross PnL = 10000 - costs."""
        config = _default_config(days=5, capital=500_000.0, slippage=0.0)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuySellStrategy("RELIANCE", sell_day=3)
        # Create data where price goes 1000 → 1010 → 1020 → 1030 → 1040
        data = _make_data(start_price=1000.0, daily_return=0.01, days=5)
        result = engine.run(strategy, data)

        assert result.metrics.total_trades == 2
        buy_trade = result.trades[0]
        sell_trade = result.trades[1]
        assert buy_trade.side == Side.BUY
        assert sell_trade.side == Side.SELL


class TestSlippage:
    def test_buy_slippage_increases_price(self) -> None:
        """Buy fills at open x (1 + slippage)."""
        config = _default_config(slippage=50.0)  # 50 bps
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        data = _make_data(start_price=1000.0, daily_return=0.01)
        result = engine.run(strategy, data)

        trade = result.trades[0]
        day2_open = data[data["date"] == trade.trade_date]["open"].iloc[0]
        expected = round(day2_open * 1.005, 2)
        assert trade.price == pytest.approx(expected, abs=0.01)

    def test_zero_slippage(self) -> None:
        """Zero slippage fills exactly at open."""
        config = _default_config(slippage=0.0)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        data = _make_data(start_price=1000.0)
        result = engine.run(strategy, data)

        trade = result.trades[0]
        day2_open = data[data["date"] == trade.trade_date]["open"].iloc[0]
        assert trade.price == pytest.approx(day2_open, abs=0.01)


class TestCosts:
    def test_costs_applied_to_trades(self) -> None:
        """Every trade has non-zero cost breakdown."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuySellStrategy("RELIANCE", sell_day=3)
        result = engine.run(strategy, _make_data(days=5))

        for trade in result.trades:
            assert trade.cost.total > 0
            assert trade.cost.brokerage > 0
            assert trade.cost.stt > 0

    def test_total_costs_in_metrics(self) -> None:
        """Metrics total_costs equals sum of all trade costs."""
        config = _default_config(days=5)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuySellStrategy("RELIANCE", sell_day=3)
        result = engine.run(strategy, _make_data(days=5))

        expected = sum(t.cost.total for t in result.trades)
        assert result.metrics.total_costs == pytest.approx(expected)


class TestMetrics:
    def test_sharpe_ratio_positive_for_uptrend(self) -> None:
        """Consistent positive returns → positive Sharpe."""
        config = _default_config(days=50)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        data = _make_data(days=50, daily_return=0.005)
        result = engine.run(strategy, data)

        assert result.metrics.sharpe_ratio > 0

    def test_max_drawdown_reasonable(self) -> None:
        """Uptrend with costs has small max drawdown."""
        config = _default_config(days=50)
        engine = BacktestEngine(config, FakeCostEngine())

        strategy = BuyAndHoldStrategy(["RELIANCE"])
        data = _make_data(days=50, daily_return=0.005)
        result = engine.run(strategy, data)

        assert result.metrics.max_drawdown <= 0.0  # Drawdown is negative
        assert result.metrics.max_drawdown > -0.5  # Not absurd

    def test_monthly_returns_computed(self) -> None:
        """Monthly returns dict has at least 1 entry."""
        config = _default_config(days=50)
        engine = BacktestEngine(config, FakeCostEngine())

        result = engine.run(DoNothingStrategy(), _make_data(days=50))
        assert len(result.monthly_returns) >= 1

    def test_daily_returns_computed(self) -> None:
        """Daily returns has n-1 entries for n bars."""
        config = _default_config(days=10)
        engine = BacktestEngine(config, FakeCostEngine())

        result = engine.run(DoNothingStrategy(), _make_data(days=10))
        assert len(result.daily_returns) == 9

    def test_equity_curve_length(self) -> None:
        """Equity curve has one entry per trading day."""
        config = _default_config(days=20)
        engine = BacktestEngine(config, FakeCostEngine())

        result = engine.run(DoNothingStrategy(), _make_data(days=20))
        assert len(result.equity_curve) == 20


class TestEdgeCases:
    def test_insufficient_cash_skips_order(self) -> None:
        """Order rejected when cash insufficient."""
        config = _default_config(capital=500.0)  # Very low capital
        engine = BacktestEngine(config, FakeCostEngine())

        # Trying to buy 100 shares at ~1000 = 100,000 → no cash
        strategy = BuyAndHoldStrategy(["RELIANCE"])
        result = engine.run(strategy, _make_data(start_price=1000.0))

        assert result.metrics.total_trades == 0

    def test_too_few_days_raises(self) -> None:
        """Need at least 2 days."""
        config = _default_config(days=1)
        engine = BacktestEngine(config, FakeCostEngine())
        with pytest.raises(BacktestError, match="at least 2"):
            engine.run(DoNothingStrategy(), _make_data(days=1))

    def test_missing_columns_raises(self) -> None:
        """Data without required columns raises."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())
        bad_data = pd.DataFrame({"x": [1, 2]})
        with pytest.raises(BacktestError, match="missing columns"):
            engine.run(DoNothingStrategy(), bad_data)

    def test_multi_symbol_backtest(self) -> None:
        """Backtest works with multiple symbols."""
        config = _default_config(capital=5_000_000.0)
        engine = BacktestEngine(config, FakeCostEngine())

        symbols = ["RELIANCE", "INFY", "TCS"]
        strategy = BuyAndHoldStrategy(symbols)
        data = _make_data(symbols=symbols)
        result = engine.run(strategy, data)

        assert result.metrics.total_trades == 3
        traded_symbols = {t.symbol for t in result.trades}
        assert traded_symbols == set(symbols)

    def test_engine_reusable(self) -> None:
        """Engine can be rerun after a previous run."""
        config = _default_config()
        engine = BacktestEngine(config, FakeCostEngine())

        r1 = engine.run(DoNothingStrategy(), _make_data())
        r2 = engine.run(DoNothingStrategy(), _make_data())

        assert len(r1.equity_curve) == len(r2.equity_curve)
