# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Market Digital Twin — replay engine, Monte Carlo paths, scenario library.

Provides:
1. **ReplayEngine** — replay historical intraday bars with a fill model.
2. **MonteCarloEngine** — generate synthetic price paths with vol + jumps.
3. **ScenarioLibrary** — pre-built adverse scenarios (flash crash, gap open, etc.).
4. **FillModel** — simple spread-aware fill model.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

import numpy as np

from light.core.types import InstrumentType, Side, Trade
from light.costs.engine import CostEngine

_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

if TYPE_CHECKING:
    from numpy.typing import NDArray


# ---------------------------------------------------------------------------
# Fill model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FillResult:
    """Outcome of a fill attempt against a bar."""

    filled: bool
    fill_price: float
    slippage: float  # signed, positive = adverse
    partial_fill_ratio: float  # 0..1, 1.0 = full fill


@dataclass(frozen=True, slots=True)
class FillModel:
    """Simple fill model based on bar OHLC data.

    Rules:
      - Market orders fill at bar close + half spread (buy) or - half spread (sell).
      - Limit orders fill at limit price if the bar's range touched it,
        with slippage equal to half the spread.
      - Partial fills based on order size relative to bar volume.
    """

    spread_bps: float = 5.0  # bid-ask spread in basis points
    max_participation_rate: float = 0.10  # max fraction of bar volume

    def attempt_fill(
        self,
        is_buy: bool,
        limit_price: float | None,
        order_qty: int,
        bar_open: float,
        bar_high: float,
        bar_low: float,
        bar_close: float,
        bar_volume: int,
    ) -> FillResult:
        """Attempt to fill an order against a single bar."""
        spread = bar_close * self.spread_bps / 10000.0
        half_spread = spread / 2.0

        # Participation-based partial fill
        max_qty = min(order_qty, int(bar_volume * self.max_participation_rate))
        fill_ratio = max_qty / max(order_qty, 1)

        if limit_price is None:
            # Market order: fill at close +/- half spread
            fill_price = bar_close + half_spread if is_buy else bar_close - half_spread
            slippage = half_spread
            return FillResult(
                filled=fill_ratio > 0,
                fill_price=fill_price,
                slippage=slippage,
                partial_fill_ratio=fill_ratio,
            )

        # Limit order: check if bar range touches limit — fill at limit price
        if is_buy:
            touched = bar_low <= limit_price
            fill_price = limit_price
        else:
            touched = bar_high >= limit_price
            fill_price = limit_price

        if not touched or fill_ratio <= 0.0:
            return FillResult(filled=False, fill_price=0.0, slippage=0.0, partial_fill_ratio=0.0)

        # Slippage = distance from mid-price (bar_close) to fill price
        slippage = abs(fill_price - bar_close)
        return FillResult(
            filled=True,
            fill_price=fill_price,
            slippage=slippage,
            partial_fill_ratio=fill_ratio,
        )


# ---------------------------------------------------------------------------
# Replay engine
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReplayBar:
    """A single bar in the replay sequence."""

    timestamp: dt.datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Result of replaying a strategy over historical bars."""

    bars_processed: int
    fills: list[FillResult]
    pnl: float
    max_drawdown: float


OrderDecisionFn = Callable[[ReplayBar, float], tuple[bool, bool, float | None, int] | None]
"""Callback: (bar, current_position) → (is_buy, is_market, limit_price, qty) or None."""


@dataclass
class ReplayEngine:
    """Replays historical intraday bars with fill simulation."""

    fill_model: FillModel = field(default_factory=FillModel)
    instrument_type: InstrumentType = InstrumentType.EQUITY_INTRADAY
    cost_engine: CostEngine | None = field(default_factory=CostEngine)

    def replay(
        self,
        bars: list[ReplayBar],
        strategy_fn: OrderDecisionFn,
        initial_cash: float = 1_000_000.0,
    ) -> ReplayResult:
        """Run strategy_fn over each bar and simulate fills.

        Parameters
        ----------
        strategy_fn : callable(bar, position) -> order_tuple or None
            Returns (is_buy, is_market_order, limit_price, qty) or None to skip.
        """
        cash = initial_cash
        position = 0.0
        fills: list[FillResult] = []
        peak_equity = initial_cash
        max_dd = 0.0

        for bar in bars:
            decision = strategy_fn(bar, position)
            if decision is not None:
                is_buy, is_market, limit_price, qty = decision
                lp = None if is_market else limit_price

                result = self.fill_model.attempt_fill(
                    is_buy=is_buy,
                    limit_price=lp,
                    order_qty=qty,
                    bar_open=bar.open,
                    bar_high=bar.high,
                    bar_low=bar.low,
                    bar_close=bar.close,
                    bar_volume=bar.volume,
                )

                if result.filled:
                    filled_qty = int(qty * result.partial_fill_ratio)
                    if filled_qty <= 0:
                        continue
                    if is_buy:
                        cash -= result.fill_price * filled_qty
                        position += filled_qty
                    else:
                        cash += result.fill_price * filled_qty
                        position -= filled_qty
                    if self.cost_engine is not None:
                        trade = Trade(
                            symbol="SIM",
                            side=Side.BUY if is_buy else Side.SELL,
                            quantity=filled_qty,
                            price=result.fill_price,
                            instrument_type=self.instrument_type,
                        )
                        cash -= self.cost_engine.compute_costs(trade).total
                    fills.append(result)

            # Mark-to-market
            equity = cash + position * bar.close
            peak_equity = max(peak_equity, equity)
            dd = (peak_equity - equity) / peak_equity if peak_equity > 0 else 0.0
            max_dd = max(max_dd, dd)

        final_equity = cash + position * (bars[-1].close if bars else 0.0)
        pnl = final_equity - initial_cash

        return ReplayResult(
            bars_processed=len(bars),
            fills=fills,
            pnl=pnl,
            max_drawdown=max_dd,
        )


# ---------------------------------------------------------------------------
# Monte Carlo engine
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MonteCarloConfig:
    """Configuration for synthetic path generation."""

    annual_vol: float = 0.15
    annual_drift: float = 0.08
    jump_intensity: float = 5.0  # expected jumps per year
    jump_mean: float = -0.03  # mean jump size (log)
    jump_std: float = 0.05  # jump size std (log)
    dt_minutes: int = 1  # bar interval in minutes
    trading_minutes_per_day: int = 375  # 9:15 to 15:30


@dataclass
class MonteCarloEngine:
    """Generate synthetic price paths with GBM + jumps (Merton model)."""

    config: MonteCarloConfig = field(default_factory=MonteCarloConfig)

    def generate_paths(
        self,
        spot: float,
        n_bars: int,
        n_paths: int = 1,
        seed: int | None = None,
    ) -> NDArray[np.float64]:
        """Generate synthetic price paths.

        Returns array of shape (n_paths, n_bars + 1) where column 0 is spot.
        """
        rng = np.random.default_rng(seed)
        cfg = self.config

        # Time step in years
        dt_yr = cfg.dt_minutes / (cfg.trading_minutes_per_day * 252)
        sqrt_dt = np.sqrt(dt_yr)

        # Drift adjusted for jump compensation
        jump_compensation = cfg.jump_intensity * (
            np.exp(cfg.jump_mean + 0.5 * cfg.jump_std**2) - 1
        )
        mu = cfg.annual_drift - jump_compensation

        paths = np.zeros((n_paths, n_bars + 1), dtype=np.float64)
        if spot <= 0:
            msg = f"Spot price must be positive, got {spot}"
            raise ValueError(msg)
        paths[:, 0] = spot

        for step in range(n_bars):
            # GBM component
            z = rng.standard_normal(n_paths)
            gbm = (mu - 0.5 * cfg.annual_vol**2) * dt_yr + cfg.annual_vol * sqrt_dt * z

            # Jump component (Poisson)
            n_jumps = rng.poisson(cfg.jump_intensity * dt_yr, n_paths)
            jump_sizes = np.zeros(n_paths)
            for i in range(n_paths):
                if n_jumps[i] > 0:
                    jumps = rng.normal(cfg.jump_mean, cfg.jump_std, n_jumps[i])
                    jump_sizes[i] = float(np.sum(jumps))

            log_return = gbm + jump_sizes
            paths[:, step + 1] = paths[:, step] * np.exp(log_return)

        return paths

    def paths_to_bars(
        self,
        paths: NDArray[np.float64],
        start_time: dt.datetime,
        symbol: str = "SIM",
        seed: int | None = None,
    ) -> list[list[ReplayBar]]:
        """Convert Monte Carlo paths to ReplayBar sequences.

        Returns list of bar sequences (one per path).
        """
        rng = np.random.default_rng(seed)
        interval = dt.timedelta(minutes=self.config.dt_minutes)
        result: list[list[ReplayBar]] = []

        for path_idx in range(paths.shape[0]):
            bars: list[ReplayBar] = []
            current_time = start_time
            for i in range(1, paths.shape[1]):
                o = float(paths[path_idx, i - 1])
                c = float(paths[path_idx, i])
                noise = abs(float(rng.normal(0, 0.001 * o)))
                h = max(o, c) + noise
                l = min(o, c) - noise  # noqa: E741
                vol = int(rng.integers(5000, 50000))
                bars.append(
                    ReplayBar(
                        timestamp=current_time,
                        open=round(o, 2),
                        high=round(h, 2),
                        low=round(l, 2),
                        close=round(c, 2),
                        volume=vol,
                    )
                )
                current_time += interval
            result.append(bars)

        return result


# ---------------------------------------------------------------------------
# Scenario library
# ---------------------------------------------------------------------------


class ScenarioType(Enum):
    """Pre-built stress scenarios."""

    FLASH_CRASH = "flash_crash"
    LIQUIDITY_DROUGHT = "liquidity_drought"
    GAP_OPEN = "gap_open"
    EXPIRY_SQUEEZE = "expiry_squeeze"
    RECOVERY_RALLY = "recovery_rally"


@dataclass(frozen=True, slots=True)
class Scenario:
    """A named stress scenario with bar data."""

    name: str
    scenario_type: ScenarioType
    description: str
    bars: list[ReplayBar]


def _make_flash_crash(
    spot: float,
    n_bars: int = 375,
    crash_start: int = 100,
    crash_depth: float = 0.08,
    recovery: float = 0.5,
    seed: int = 42,
) -> list[ReplayBar]:
    """Sudden 8% drop over 15 bars, partial recovery."""
    rng = np.random.default_rng(seed)
    bars: list[ReplayBar] = []
    price = spot
    base_time = dt.datetime(2025, 1, 6, 9, 15, tzinfo=_IST)

    crash_end = crash_start + 15
    recovery_end = crash_end + 30
    trough = spot * (1 - crash_depth)

    for i in range(n_bars):
        if i < crash_start:
            ret = rng.normal(0, 0.0005)
        elif i < crash_end:
            frac = (i - crash_start) / (crash_end - crash_start)
            target = spot * (1 - crash_depth * frac)
            ret = (target - price) / price
        elif i < recovery_end:
            frac = (i - crash_end) / (recovery_end - crash_end)
            target = trough + (spot - trough) * recovery * frac
            ret = (target - price) / price
        else:
            ret = rng.normal(0, 0.0008)

        o = price
        c = o * (1 + ret)
        h = max(o, c) * (1 + abs(float(rng.normal(0, 0.0003))))
        l = min(o, c) * (1 - abs(float(rng.normal(0, 0.0003))))  # noqa: E741
        vol = int(rng.integers(10000, 100000))
        if crash_start <= i < crash_end:
            vol *= 5  # spike in volume during crash

        bars.append(ReplayBar(
            timestamp=base_time + dt.timedelta(minutes=i),
            open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2),
            volume=vol,
        ))
        price = c

    return bars


def _make_liquidity_drought(
    spot: float,
    n_bars: int = 375,
    drought_start: int = 50,
    drought_end: int = 200,
    seed: int = 42,
) -> list[ReplayBar]:
    """Period of extremely low volume with wider spreads."""
    rng = np.random.default_rng(seed)
    bars: list[ReplayBar] = []
    price = spot
    base_time = dt.datetime(2025, 1, 6, 9, 15, tzinfo=_IST)

    for i in range(n_bars):
        if drought_start <= i < drought_end:
            ret = rng.normal(0, 0.002)  # higher vol
            vol = int(rng.integers(100, 2000))  # very low volume
        else:
            ret = rng.normal(0, 0.0005)
            vol = int(rng.integers(10000, 50000))

        o = price
        c = o * (1 + ret)
        h = max(o, c) * (1 + abs(float(rng.normal(0, 0.0005))))
        l = min(o, c) * (1 - abs(float(rng.normal(0, 0.0005))))  # noqa: E741

        bars.append(ReplayBar(
            timestamp=base_time + dt.timedelta(minutes=i),
            open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2),
            volume=vol,
        ))
        price = c

    return bars


def _make_gap_open(
    spot: float,
    gap_pct: float = -0.05,
    n_bars: int = 375,
    seed: int = 42,
) -> list[ReplayBar]:
    """Market opens with a 5% gap down."""
    rng = np.random.default_rng(seed)
    bars: list[ReplayBar] = []
    price = spot * (1 + gap_pct)  # gap at open
    base_time = dt.datetime(2025, 1, 6, 9, 15, tzinfo=_IST)

    for i in range(n_bars):
        if i < 30:
            ret = rng.normal(0.0003, 0.001)  # slight recovery
            vol = int(rng.integers(50000, 200000))  # high volume
        else:
            ret = rng.normal(0, 0.0005)
            vol = int(rng.integers(10000, 50000))

        o = price
        c = o * (1 + ret)
        h = max(o, c) * (1 + abs(float(rng.normal(0, 0.0003))))
        l = min(o, c) * (1 - abs(float(rng.normal(0, 0.0003))))  # noqa: E741

        bars.append(ReplayBar(
            timestamp=base_time + dt.timedelta(minutes=i),
            open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2),
            volume=vol,
        ))
        price = c

    return bars


_SCENARIO_BUILDERS: dict[ScenarioType, tuple[str, Callable[..., list[ReplayBar]]]] = {
    ScenarioType.FLASH_CRASH: (
        "Sudden 8% intraday crash with partial recovery",
        _make_flash_crash,
    ),
    ScenarioType.LIQUIDITY_DROUGHT: (
        "Extended period of extremely low volume and wide spreads",
        _make_liquidity_drought,
    ),
    ScenarioType.GAP_OPEN: (
        "5% gap-down at market open with high-volume recovery attempt",
        _make_gap_open,
    ),
}


def build_scenario(
    scenario_type: ScenarioType,
    spot: float = 24500.0,
    seed: int = 42,
    **kwargs: float | int,
) -> Scenario:
    """Build a pre-defined stress scenario."""
    if scenario_type not in _SCENARIO_BUILDERS:
        msg = f"Scenario {scenario_type} not implemented"
        raise ValueError(msg)

    description, builder = _SCENARIO_BUILDERS[scenario_type]
    bars = builder(spot=spot, seed=seed, **kwargs)

    return Scenario(
        name=scenario_type.value,
        scenario_type=scenario_type,
        description=description,
        bars=bars,
    )


def list_scenarios() -> list[ScenarioType]:
    """Return all available scenario types."""
    return list(_SCENARIO_BUILDERS.keys())
