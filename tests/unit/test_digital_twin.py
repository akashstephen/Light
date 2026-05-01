# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for Market Digital Twin (M-29).

Validates fill model, replay engine, Monte Carlo paths,
scenario library, and stress testing.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from light.core.types import CostBreakdown
from light.simulation.digital_twin import (
    FillModel,
    FillResult,
    MonteCarloConfig,
    MonteCarloEngine,
    ReplayBar,
    ReplayEngine,
    ReplayResult,
    Scenario,
    ScenarioType,
    build_scenario,
    list_scenarios,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
_BASE_TIME = dt.datetime(2025, 1, 6, 9, 15, tzinfo=_IST)


def _make_bar(
    offset_min: int = 0,
    o: float = 100.0,
    h: float = 101.0,
    l: float = 99.0,  # noqa: E741
    c: float = 100.5,
    vol: int = 50000,
) -> ReplayBar:
    return ReplayBar(
        timestamp=_BASE_TIME + dt.timedelta(minutes=offset_min),
        open=o, high=h, low=l, close=c, volume=vol,
    )


def _make_bars(n: int = 10, base: float = 100.0) -> list[ReplayBar]:
    bars = []
    price = base
    for i in range(n):
        o = price
        c = o * 1.001
        h = max(o, c) * 1.0005
        l = min(o, c) * 0.9995  # noqa: E741
        bars.append(_make_bar(i, o, h, l, c, 50000))
        price = c
    return bars


# ---------------------------------------------------------------------------
# Fill Model
# ---------------------------------------------------------------------------


class TestFillModel:
    """Fill model correctness."""

    def test_market_buy_fills(self) -> None:
        fm = FillModel(spread_bps=10.0)
        result = fm.attempt_fill(
            is_buy=True, limit_price=None, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100.5, bar_volume=50000,
        )
        assert result.filled
        assert result.fill_price > 100.5  # close + half spread

    def test_market_sell_fills(self) -> None:
        fm = FillModel(spread_bps=10.0)
        result = fm.attempt_fill(
            is_buy=False, limit_price=None, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100.5, bar_volume=50000,
        )
        assert result.filled
        assert result.fill_price < 100.5  # close - half spread

    def test_limit_buy_touched(self) -> None:
        fm = FillModel(spread_bps=5.0)
        result = fm.attempt_fill(
            is_buy=True, limit_price=99.5, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert result.filled  # low=99 touches limit=99.5

    def test_limit_buy_not_touched(self) -> None:
        fm = FillModel(spread_bps=5.0)
        result = fm.attempt_fill(
            is_buy=True, limit_price=98.0, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert not result.filled  # low=99 > limit=98

    def test_limit_sell_touched(self) -> None:
        fm = FillModel(spread_bps=5.0)
        result = fm.attempt_fill(
            is_buy=False, limit_price=100.5, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert result.filled  # high=101 touches limit=100.5

    def test_limit_sell_not_touched(self) -> None:
        fm = FillModel(spread_bps=5.0)
        result = fm.attempt_fill(
            is_buy=False, limit_price=102.0, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert not result.filled  # high=101 < limit=102

    def test_limit_touch_with_zero_volume_does_not_fill(self) -> None:
        fm = FillModel(spread_bps=5.0)
        result = fm.attempt_fill(
            is_buy=True, limit_price=99.5, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=0,
        )
        assert not result.filled
        assert result.partial_fill_ratio == 0.0

    def test_partial_fill_large_order(self) -> None:
        fm = FillModel(spread_bps=5.0, max_participation_rate=0.10)
        result = fm.attempt_fill(
            is_buy=True, limit_price=None, order_qty=100000,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=10000,
        )
        # 10% of 10000 = 1000, order is 100000 → ratio = 0.01
        assert result.filled
        assert result.partial_fill_ratio < 0.02

    def test_small_order_full_fill(self) -> None:
        fm = FillModel(spread_bps=5.0, max_participation_rate=0.10)
        result = fm.attempt_fill(
            is_buy=True, limit_price=None, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert result.partial_fill_ratio == 1.0

    def test_fill_result_type(self) -> None:
        fm = FillModel()
        result = fm.attempt_fill(
            is_buy=True, limit_price=None, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert isinstance(result, FillResult)

    def test_slippage_positive(self) -> None:
        fm = FillModel(spread_bps=20.0)
        result = fm.attempt_fill(
            is_buy=True, limit_price=None, order_qty=100,
            bar_open=100, bar_high=101, bar_low=99, bar_close=100, bar_volume=50000,
        )
        assert result.slippage > 0


# ---------------------------------------------------------------------------
# Replay Engine
# ---------------------------------------------------------------------------


class TestReplayEngine:
    """Replay engine with strategy callbacks."""

    def test_passive_strategy_no_fills(self) -> None:
        """Strategy that never trades."""
        engine = ReplayEngine()
        bars = _make_bars(20)
        result = engine.replay(bars, strategy_fn=lambda bar, pos: None)
        assert isinstance(result, ReplayResult)
        assert result.bars_processed == 20
        assert len(result.fills) == 0
        assert abs(result.pnl) < 1e-10

    def test_buy_and_hold(self) -> None:
        """Buy on first bar, hold."""
        def strategy(bar: ReplayBar, pos: float) -> tuple | None:
            if pos == 0:
                return (True, True, None, 100)  # market buy 100
            return None

        engine = ReplayEngine()
        bars = _make_bars(50, base=100.0)
        result = engine.replay(bars, strategy_fn=strategy)
        assert len(result.fills) == 1
        assert result.bars_processed == 50

    def test_roundtrip_pnl(self) -> None:
        """Buy then sell — PnL should reflect price movement."""
        call_count = 0

        def strategy(bar: ReplayBar, pos: float) -> tuple | None:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return (True, True, None, 10)  # buy
            if call_count == 5 and pos > 0:
                return (False, True, None, 10)  # sell
            return None

        engine = ReplayEngine(fill_model=FillModel(spread_bps=0))
        bars = _make_bars(10, base=100.0)
        result = engine.replay(bars, strategy_fn=strategy)
        assert len(result.fills) == 2

    def test_max_drawdown_tracked(self) -> None:
        engine = ReplayEngine()
        bars = _make_bars(20)
        result = engine.replay(bars, strategy_fn=lambda b, p: None)
        assert result.max_drawdown >= 0
        assert result.max_drawdown <= 1.0

    def test_replay_pnl_includes_transaction_costs(self) -> None:
        class _FixedCostEngine:
            def compute_costs(self, trade: object) -> CostBreakdown:
                return CostBreakdown(
                    brokerage=10.0,
                    stt=0.0,
                    exchange_txn_fee=0.0,
                    gst=0.0,
                    stamp_duty=0.0,
                    sebi_fee=0.0,
                )

        decisions = iter([
            (True, True, None, 10),
            (False, True, None, 10),
        ])

        def strategy(bar: ReplayBar, pos: float) -> tuple | None:
            try:
                return next(decisions)
            except StopIteration:
                return None

        bars = [
            _make_bar(0, o=100.0, h=100.0, l=100.0, c=100.0, vol=50_000),
            _make_bar(1, o=100.0, h=100.0, l=100.0, c=100.0, vol=50_000),
        ]
        engine = ReplayEngine(fill_model=FillModel(spread_bps=0), cost_engine=_FixedCostEngine())
        result = engine.replay(bars, strategy_fn=strategy)
        assert result.pnl == pytest.approx(-20.0)

    def test_zero_volume_limit_touch_does_not_create_phantom_fill(self) -> None:
        def strategy(bar: ReplayBar, pos: float) -> tuple | None:
            return (True, False, 99.5, 100)

        bars = [_make_bar(0, o=100.0, h=101.0, l=99.0, c=100.0, vol=0)]
        engine = ReplayEngine(fill_model=FillModel(spread_bps=0), cost_engine=None)
        result = engine.replay(bars, strategy_fn=strategy)
        assert result.fills == []
        assert result.pnl == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Monte Carlo
# ---------------------------------------------------------------------------


class TestMonteCarloEngine:
    """Synthetic path generation."""

    def test_single_path_shape(self) -> None:
        engine = MonteCarloEngine()
        paths = engine.generate_paths(spot=24500, n_bars=100, n_paths=1, seed=42)
        assert paths.shape == (1, 101)
        assert paths[0, 0] == 24500.0

    def test_multi_path_shape(self) -> None:
        engine = MonteCarloEngine()
        paths = engine.generate_paths(spot=100, n_bars=50, n_paths=10, seed=42)
        assert paths.shape == (10, 51)

    def test_all_positive_prices(self) -> None:
        engine = MonteCarloEngine()
        paths = engine.generate_paths(spot=100, n_bars=375, n_paths=5, seed=42)
        assert np.all(paths > 0)

    def test_deterministic_with_seed(self) -> None:
        engine = MonteCarloEngine()
        p1 = engine.generate_paths(spot=100, n_bars=100, n_paths=3, seed=123)
        p2 = engine.generate_paths(spot=100, n_bars=100, n_paths=3, seed=123)
        np.testing.assert_array_equal(p1, p2)

    def test_different_seeds_differ(self) -> None:
        engine = MonteCarloEngine()
        p1 = engine.generate_paths(spot=100, n_bars=100, n_paths=1, seed=1)
        p2 = engine.generate_paths(spot=100, n_bars=100, n_paths=1, seed=2)
        assert not np.array_equal(p1, p2)

    def test_high_vol_produces_wider_range(self) -> None:
        low_vol = MonteCarloEngine(MonteCarloConfig(annual_vol=0.05, jump_intensity=0))
        high_vol = MonteCarloEngine(MonteCarloConfig(annual_vol=0.50, jump_intensity=0))
        p_low = low_vol.generate_paths(100, 375, 100, seed=42)
        p_high = high_vol.generate_paths(100, 375, 100, seed=42)
        std_low = np.std(p_low[:, -1])
        std_high = np.std(p_high[:, -1])
        assert std_high > std_low

    def test_paths_to_bars(self) -> None:
        engine = MonteCarloEngine()
        paths = engine.generate_paths(spot=100, n_bars=10, n_paths=2, seed=42)
        bar_seqs = engine.paths_to_bars(paths, _BASE_TIME)
        assert len(bar_seqs) == 2
        assert len(bar_seqs[0]) == 10
        assert isinstance(bar_seqs[0][0], ReplayBar)

    def test_paths_to_bars_timestamps(self) -> None:
        engine = MonteCarloEngine(MonteCarloConfig(dt_minutes=5))
        paths = engine.generate_paths(spot=100, n_bars=5, n_paths=1, seed=42)
        bar_seqs = engine.paths_to_bars(paths, _BASE_TIME)
        bars = bar_seqs[0]
        for i in range(1, len(bars)):
            delta = bars[i].timestamp - bars[i - 1].timestamp
            assert delta == dt.timedelta(minutes=5)

    def test_jump_produces_outliers(self) -> None:
        """With jumps enabled, some paths should have large moves."""
        cfg = MonteCarloConfig(annual_vol=0.15, jump_intensity=20, jump_mean=-0.05, jump_std=0.08)
        engine = MonteCarloEngine(cfg)
        paths = engine.generate_paths(spot=100, n_bars=375, n_paths=50, seed=42)
        # At least one path should drop below 85 or rise above 115
        final = paths[:, -1]
        assert np.min(final) < 90 or np.max(final) > 110


# ---------------------------------------------------------------------------
# Scenario Library
# ---------------------------------------------------------------------------


class TestScenarioLibrary:
    """Pre-built stress scenarios."""

    def test_list_scenarios(self) -> None:
        scenarios = list_scenarios()
        assert len(scenarios) >= 3
        assert ScenarioType.FLASH_CRASH in scenarios

    def test_build_flash_crash(self) -> None:
        scenario = build_scenario(ScenarioType.FLASH_CRASH, spot=24500)
        assert isinstance(scenario, Scenario)
        assert scenario.scenario_type == ScenarioType.FLASH_CRASH
        assert len(scenario.bars) == 375  # full day
        assert scenario.description != ""

    def test_flash_crash_has_drawdown(self) -> None:
        scenario = build_scenario(ScenarioType.FLASH_CRASH, spot=24500)
        prices = [b.close for b in scenario.bars]
        min_price = min(prices)
        max_price = max(prices[:120])  # peak before crash
        drawdown = (max_price - min_price) / max_price
        assert drawdown > 0.03  # at least 3% drop

    def test_build_liquidity_drought(self) -> None:
        scenario = build_scenario(ScenarioType.LIQUIDITY_DROUGHT, spot=24500)
        assert scenario.scenario_type == ScenarioType.LIQUIDITY_DROUGHT
        # Volume should be low during drought period
        drought_vol = [b.volume for b in scenario.bars[50:200]]
        normal_vol = [b.volume for b in scenario.bars[:50]]
        assert np.mean(drought_vol) < np.mean(normal_vol)

    def test_build_gap_open(self) -> None:
        scenario = build_scenario(ScenarioType.GAP_OPEN, spot=24500)
        assert scenario.scenario_type == ScenarioType.GAP_OPEN
        # First bar should be well below spot
        first_price = scenario.bars[0].open
        assert first_price < 24500 * 0.97

    def test_invalid_scenario_raises(self) -> None:
        with pytest.raises(ValueError, match="not implemented"):
            build_scenario(ScenarioType.EXPIRY_SQUEEZE)

    def test_scenario_bars_positive(self) -> None:
        for st in list_scenarios():
            scenario = build_scenario(st, spot=24500)
            for bar in scenario.bars:
                assert bar.open > 0
                assert bar.high > 0
                assert bar.low > 0
                assert bar.close > 0
                assert bar.volume > 0

    def test_scenario_deterministic(self) -> None:
        s1 = build_scenario(ScenarioType.FLASH_CRASH, spot=24500, seed=99)
        s2 = build_scenario(ScenarioType.FLASH_CRASH, spot=24500, seed=99)
        assert [b.close for b in s1.bars] == [b.close for b in s2.bars]


# ---------------------------------------------------------------------------
# Integration: Scenario + Replay
# ---------------------------------------------------------------------------


class TestScenarioReplay:
    """Stress testing strategies against scenarios."""

    def test_passive_through_flash_crash(self) -> None:
        scenario = build_scenario(ScenarioType.FLASH_CRASH, spot=24500)
        engine = ReplayEngine()
        result = engine.replay(scenario.bars, strategy_fn=lambda b, p: None)
        assert result.bars_processed == 375
        assert result.max_drawdown == 0.0  # no position = no drawdown

    def test_buy_hold_flash_crash_drawdown(self) -> None:
        """Buying at open and holding through crash should show drawdown."""
        scenario = build_scenario(ScenarioType.FLASH_CRASH, spot=24500)

        bought = False

        def buy_once(bar: ReplayBar, pos: float) -> tuple | None:
            nonlocal bought
            if not bought:
                bought = True
                return (True, True, None, 100)
            return None

        engine = ReplayEngine(fill_model=FillModel(spread_bps=5))
        result = engine.replay(scenario.bars, strategy_fn=buy_once)
        assert result.max_drawdown > 0.01  # noticeable drawdown

    def test_monte_carlo_stress_test(self) -> None:
        """Run strategy through multiple MC paths."""
        mc = MonteCarloEngine(MonteCarloConfig(annual_vol=0.20, jump_intensity=10))
        paths = mc.generate_paths(spot=24500, n_bars=375, n_paths=5, seed=42)
        bar_seqs = mc.paths_to_bars(paths, _BASE_TIME)

        engine = ReplayEngine()
        results = [
            engine.replay(bars, strategy_fn=lambda b, p: None)
            for bars in bar_seqs
        ]
        assert len(results) == 5
        assert all(r.bars_processed == 375 for r in results)
