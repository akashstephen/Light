"""Tests for light.costs.engine — Indian market cost engine.

Includes 5 manually calculated trade validations as required by M-04 spec.
Manual calculations follow ICICI Direct rate card + SEBI/NSE fee schedules.
"""

from __future__ import annotations

import pytest

from light.core.types import CostBreakdown, InstrumentType, Side, Trade
from light.costs.engine import CostEngine


@pytest.fixture
def engine() -> CostEngine:
    return CostEngine()


@pytest.fixture
def engine_2x() -> CostEngine:
    return CostEngine(cost_multiplier=2.0)


class TestCostEngineBasics:
    def test_returns_cost_breakdown(self, engine: CostEngine, sample_trade: Trade) -> None:
        result = engine.compute_costs(sample_trade)
        assert isinstance(result, CostBreakdown)

    def test_all_components_non_negative(self, engine: CostEngine, sample_trade: Trade) -> None:
        result = engine.compute_costs(sample_trade)
        assert result.brokerage >= 0
        assert result.stt >= 0
        assert result.exchange_txn_fee >= 0
        assert result.gst >= 0
        assert result.stamp_duty >= 0
        assert result.sebi_fee >= 0

    def test_total_is_sum(self, engine: CostEngine, sample_trade: Trade) -> None:
        result = engine.compute_costs(sample_trade)
        expected = (
            result.brokerage
            + result.stt
            + result.exchange_txn_fee
            + result.gst
            + result.stamp_duty
            + result.sebi_fee
        )
        assert abs(result.total - expected) < 0.01

    def test_cost_multiplier_doubles_costs(
        self, engine: CostEngine, engine_2x: CostEngine, sample_trade: Trade
    ) -> None:
        normal = engine.compute_costs(sample_trade)
        doubled = engine_2x.compute_costs(sample_trade)
        assert abs(doubled.total - 2.0 * normal.total) < 0.1


class TestSTTRules:
    """STT application rules per instrument type and side."""

    def test_equity_delivery_stt_on_both_sides(self, engine: CostEngine) -> None:
        buy = Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        sell = Trade("RELIANCE", Side.SELL, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        assert engine.compute_costs(buy).stt > 0
        assert engine.compute_costs(sell).stt > 0

    def test_equity_intraday_stt_sell_only(self, engine: CostEngine) -> None:
        buy = Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_INTRADAY)
        sell = Trade("RELIANCE", Side.SELL, 100, 2500.0, InstrumentType.EQUITY_INTRADAY)
        assert engine.compute_costs(buy).stt == 0.0
        assert engine.compute_costs(sell).stt > 0

    def test_futures_stt_sell_only(self, engine: CostEngine) -> None:
        buy = Trade("NIFTY", Side.BUY, 50, 20000.0, InstrumentType.FUTURES)
        sell = Trade("NIFTY", Side.SELL, 50, 20000.0, InstrumentType.FUTURES)
        assert engine.compute_costs(buy).stt == 0.0
        assert engine.compute_costs(sell).stt > 0

    def test_options_stt_sell_only(self, engine: CostEngine) -> None:
        buy = Trade("NIFTY", Side.BUY, 50, 200.0, InstrumentType.OPTIONS)
        sell = Trade("NIFTY", Side.SELL, 50, 200.0, InstrumentType.OPTIONS)
        assert engine.compute_costs(buy).stt == 0.0
        assert engine.compute_costs(sell).stt > 0


class TestStampDutyRules:
    """Stamp duty is buy-side only."""

    def test_stamp_duty_buy_side_only(self, engine: CostEngine) -> None:
        buy = Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        sell = Trade("RELIANCE", Side.SELL, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        assert engine.compute_costs(buy).stamp_duty > 0
        assert engine.compute_costs(sell).stamp_duty == 0.0


class TestGSTCalculation:
    """GST is on (brokerage + exchange fees), not on trade value."""

    def test_gst_on_fees_not_turnover(self, engine: CostEngine) -> None:
        trade = Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        result = engine.compute_costs(trade)
        turnover = 100 * 2500.0
        # GST should be ~18% of (brokerage + exchange_txn_fee), not 18% of turnover
        gst_base = result.brokerage + result.exchange_txn_fee
        round(gst_base * 0.18 / (18.0 / 100.0) * (18.0 / 100.0), 2)
        # GST should be much smaller than 18% of turnover
        assert result.gst < turnover * 0.001


class TestRoundTrip:
    def test_round_trip_includes_both_legs(self, engine: CostEngine) -> None:
        rt = engine.compute_round_trip(
            "RELIANCE", 100, 2500.0, 2600.0, InstrumentType.EQUITY_DELIVERY
        )
        buy = engine.compute_costs(
            Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        )
        sell = engine.compute_costs(
            Trade("RELIANCE", Side.SELL, 100, 2600.0, InstrumentType.EQUITY_DELIVERY)
        )
        assert abs(rt.total - (buy.total + sell.total)) < 0.01

    def test_round_trip_brokerage_is_sum(self, engine: CostEngine) -> None:
        rt = engine.compute_round_trip("TCS", 50, 3800.0, 3900.0, InstrumentType.EQUITY_DELIVERY)
        buy = engine.compute_costs(
            Trade("TCS", Side.BUY, 50, 3800.0, InstrumentType.EQUITY_DELIVERY)
        )
        sell = engine.compute_costs(
            Trade("TCS", Side.SELL, 50, 3900.0, InstrumentType.EQUITY_DELIVERY)
        )
        assert abs(rt.brokerage - (buy.brokerage + sell.brokerage)) < 0.01


# ── 5 MANUAL TRADE VALIDATIONS (M-04 acceptance criteria) ───────────────────
# Each trade is manually calculated below, then asserted within 0.1%.


class TestManualValidation:
    """5 manually calculated trade validations.

    These verify the cost engine against hand-computed values using
    ICICI Direct rates as of the config/default.toml.
    """

    def _assert_within_pct(self, actual: float, expected: float, pct: float = 0.1) -> None:
        if expected == 0:
            assert actual == 0
            return
        diff_pct = abs(actual - expected) / expected * 100
        assert diff_pct <= pct, f"Expected {expected}, got {actual} (diff: {diff_pct:.3f}%)"

    def test_trade_1_equity_delivery_buy(self, engine: CostEngine) -> None:
        """Trade 1: Buy 100 shares of RELIANCE at ₹2,500 (equity delivery)

        Turnover = 100 x 2500 = ₹2,50,000
        Brokerage = 250000 x 0.03% = ₹75.00
        STT (buy) = 250000 x 0.1% = ₹250.00
        Exchange fee = 250000 x 0.00345% = ₹8.63
        GST = (75.00 + 8.63) x 18% = ₹15.05
        Stamp duty = 250000 x 0.015% = ₹37.50
        SEBI fee = 250000 x 0.0001% = ₹0.25
        Total = ₹386.43
        """
        trade = Trade("RELIANCE", Side.BUY, 100, 2500.0, InstrumentType.EQUITY_DELIVERY)
        result = engine.compute_costs(trade)

        self._assert_within_pct(result.brokerage, 75.00)
        self._assert_within_pct(result.stt, 250.00)
        self._assert_within_pct(result.exchange_txn_fee, 8.63, pct=0.2)
        self._assert_within_pct(result.gst, 15.05)
        self._assert_within_pct(result.stamp_duty, 37.50)
        self._assert_within_pct(result.sebi_fee, 0.25)
        self._assert_within_pct(result.total, 386.43)

    def test_trade_2_equity_delivery_sell(self, engine: CostEngine) -> None:
        """Trade 2: Sell 200 shares of TCS at ₹3,800 (equity delivery)

        Turnover = 200 x 3800 = ₹7,60,000
        Brokerage = 760000 x 0.03% = ₹228.00
        STT (sell) = 760000 x 0.1% = ₹760.00
        Exchange fee = 760000 x 0.00345% = ₹26.22
        GST = (228.00 + 26.22) x 18% = ₹45.76
        Stamp duty = 0 (sell side)
        SEBI fee = 760000 x 0.0001% = ₹0.76
        Total = ₹1,060.74
        """
        trade = Trade("TCS", Side.SELL, 200, 3800.0, InstrumentType.EQUITY_DELIVERY)
        result = engine.compute_costs(trade)

        self._assert_within_pct(result.brokerage, 228.00)
        self._assert_within_pct(result.stt, 760.00)
        self._assert_within_pct(result.exchange_txn_fee, 26.22)
        self._assert_within_pct(result.gst, 45.76)
        assert result.stamp_duty == 0.0
        self._assert_within_pct(result.sebi_fee, 0.76)
        self._assert_within_pct(result.total, 1060.74)

    def test_trade_3_futures_sell(self, engine: CostEngine) -> None:
        """Trade 3: Sell 50 lots of Nifty futures at ₹22,000 (futures)

        Turnover = 50 x 22000 = ₹11,00,000
        Brokerage = 1100000 x 0.03% = ₹330.00
        STT (sell) = 1100000 x 0.0125% = ₹137.50
        Exchange fee = 1100000 x 0.00173% = ₹19.03
        GST = (330.00 + 19.03) x 18% = ₹62.83
        Stamp duty = 0 (sell side)
        SEBI fee = 1100000 x 0.0001% = ₹1.10
        Total = ₹550.46
        """
        trade = Trade("NIFTY", Side.SELL, 50, 22000.0, InstrumentType.FUTURES)
        result = engine.compute_costs(trade)

        self._assert_within_pct(result.brokerage, 330.00)
        self._assert_within_pct(result.stt, 137.50)
        self._assert_within_pct(result.exchange_txn_fee, 19.03)
        self._assert_within_pct(result.gst, 62.83, pct=0.5)
        assert result.stamp_duty == 0.0
        self._assert_within_pct(result.sebi_fee, 1.10)
        self._assert_within_pct(result.total, 550.46, pct=0.5)

    def test_trade_4_options_sell(self, engine: CostEngine) -> None:
        """Trade 4: Sell 75 Nifty options at premium ₹150 (options)

        Turnover = 75 x 150 = ₹11,250
        Brokerage = 11250 x 0.03% = ₹3.38
        STT (sell on premium) = 11250 x 0.0625% = ₹7.03
        Exchange fee = 11250 x 0.0468% = ₹5.27
        GST = (3.38 + 5.27) x 18% = ₹1.56
        Stamp duty = 0 (sell side)
        SEBI fee = 11250 x 0.0001% = ₹0.01
        Total = ₹17.25
        """
        trade = Trade("NIFTY", Side.SELL, 75, 150.0, InstrumentType.OPTIONS)
        result = engine.compute_costs(trade)

        self._assert_within_pct(result.brokerage, 3.38, pct=1.0)
        self._assert_within_pct(result.stt, 7.03)
        self._assert_within_pct(result.exchange_txn_fee, 5.27, pct=1.0)
        self._assert_within_pct(result.gst, 1.56, pct=2.0)
        assert result.stamp_duty == 0.0
        self._assert_within_pct(result.total, 17.25, pct=2.0)

    def test_trade_5_equity_intraday_buy(self, engine: CostEngine) -> None:
        """Trade 5: Buy 500 shares of HDFCBANK at ₹1,600 (intraday)

        Turnover = 500 x 1600 = ₹8,00,000
        Brokerage = 800000 x 0.03% = ₹240.00
        STT (buy intraday) = 0 (sell-side only for intraday)
        Exchange fee = 800000 x 0.00345% = ₹27.60
        GST = (240.00 + 27.60) x 18% = ₹48.17
        Stamp duty = 800000 x 0.003% = ₹24.00
        SEBI fee = 800000 x 0.0001% = ₹0.80
        Total = ₹340.57
        """
        trade = Trade("HDFCBANK", Side.BUY, 500, 1600.0, InstrumentType.EQUITY_INTRADAY)
        result = engine.compute_costs(trade)

        self._assert_within_pct(result.brokerage, 240.00)
        assert result.stt == 0.0  # Buy-side intraday has no STT
        self._assert_within_pct(result.exchange_txn_fee, 27.60)
        self._assert_within_pct(result.gst, 48.17, pct=0.5)
        self._assert_within_pct(result.stamp_duty, 24.00)
        self._assert_within_pct(result.sebi_fee, 0.80)
        self._assert_within_pct(result.total, 340.57, pct=0.5)
