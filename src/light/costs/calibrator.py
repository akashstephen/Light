# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Online cost calibrator — learns true trading costs from fills.

Maintains per-instrument, per-time-bucket cost models that update from
every paper and live trade fill.  Provides calibrated cost estimates and
exports cost schedules for the backtest engine.

Architecture reference: Section 13.2 — Online Cost Calibrator.
"""

from __future__ import annotations

import logging
import math
import statistics
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from light.core.constants import IST

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from datetime import datetime


# ── Enums ────────────────────────────────────────────────────────────────────


class TimeBucket(Enum):
    """IST intraday time buckets for cost segmentation."""

    OPEN_AUCTION = "09:00-09:15"
    EARLY_MORNING = "09:15-09:45"
    MID_MORNING = "09:45-11:30"
    LUNCH = "11:30-13:00"
    AFTERNOON = "13:00-14:30"
    CLOSING_APPROACH = "14:30-15:15"
    CLOSE_AUCTION = "15:15-15:30"
    EXPIRY_DAY_OVERRIDE = "expiry_override"


class CostConfidence(Enum):
    """Confidence level for a cost estimate."""

    CALIBRATED = "calibrated"
    INSUFFICIENT_DATA = "insufficient_data"


# ── Data Structures ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CostObservation:
    """A single cost observation extracted from a fill event."""

    instrument: str
    timestamp: datetime
    time_bucket: TimeBucket
    side: str
    order_size_lots: int
    order_size_pct_adv: float
    expected_price: float
    order_price: float
    fill_price: float
    quoted_spread_bps: float
    fill_latency_ms: float
    was_partial: bool = False
    was_rejected: bool = False
    is_expiry_day: bool = False


@dataclass(frozen=True)
class CostEstimate:
    """Calibrated cost estimate for a hypothetical trade."""

    spread_bps: float
    slippage_bps: float
    rejection_prob: float
    partial_fill_prob: float
    expected_fill_latency_ms: float
    confidence: CostConfidence
    n_observations: int


@dataclass(frozen=True)
class CostSchedule:
    """Exported cost schedule for backtest engine consumption."""

    time_varying_spread: dict[str, float]
    size_impact_coefficient: float
    size_impact_intercept: float
    base_slippage: float
    expiry_day_multiplier: float


@dataclass
class CostCalibrationConfig:
    """Configuration for the cost calibrator."""

    ewma_span: int = 20
    decay_start_days: int = 60
    decay_half_life_days: int = 20
    min_observations_for_calibrated: int = 10


# ── Conservative Defaults ────────────────────────────────────────────────────

COST_DEFAULTS: dict[str, dict[str, float]] = {
    "nifty_futures": {
        "spread_bps": 0.5,
        "slippage_bps": 1.0,
        "impact_per_pct_adv": 3.0,
    },
    "nifty_options_atm": {
        "spread_bps": 3.0,
        "slippage_bps": 5.0,
        "impact_per_pct_adv": 15.0,
    },
    "nifty_options_otm": {
        "spread_bps": 8.0,
        "slippage_bps": 12.0,
        "impact_per_pct_adv": 30.0,
    },
    "stock_futures_liquid": {
        "spread_bps": 2.0,
        "slippage_bps": 3.0,
        "impact_per_pct_adv": 8.0,
    },
    "stock_futures_illiquid": {
        "spread_bps": 8.0,
        "slippage_bps": 10.0,
        "impact_per_pct_adv": 25.0,
    },
    "equity_large_cap": {
        "spread_bps": 3.0,
        "slippage_bps": 5.0,
        "impact_per_pct_adv": 10.0,
    },
    "equity_mid_cap": {
        "spread_bps": 8.0,
        "slippage_bps": 12.0,
        "impact_per_pct_adv": 30.0,
    },
}

# ── Internal Model ───────────────────────────────────────────────────────────


@dataclass
class _BucketModel:
    """EWMA-based cost model for one instrument-bucket pair."""

    spread_bps: float = 0.0
    slippage_bps: float = 0.0
    fill_latency_ms: float = 0.0
    rejection_rate: float = 0.0
    partial_fill_rate: float = 0.0
    n_observations: int = 0
    # Impact regression: slippage = intercept + coefficient * size_pct_adv
    _sum_x: float = 0.0
    _sum_y: float = 0.0
    _sum_xx: float = 0.0
    _sum_xy: float = 0.0
    _sum_w: float = 0.0
    last_updated: datetime | None = None

    @property
    def impact_coefficient(self) -> float:
        if self.n_observations < 3:
            return 0.0
        w = self._sum_w
        denom = w * self._sum_xx - self._sum_x**2
        scale = w * self._sum_xx if self._sum_xx > 0 else 1.0
        if abs(denom) < 1e-10 * scale:
            return 0.0
        return (w * self._sum_xy - self._sum_x * self._sum_y) / denom

    @property
    def impact_intercept(self) -> float:
        if self.n_observations < 3:
            return self.slippage_bps
        w = self._sum_w
        coeff = self.impact_coefficient
        return (self._sum_y - coeff * self._sum_x) / w


# ── Time Bucket Classification ───────────────────────────────────────────────

# Boundaries in minutes from midnight IST
_BUCKET_BOUNDARIES: list[tuple[int, int, TimeBucket]] = [
    (540, 555, TimeBucket.OPEN_AUCTION),       # 9:00-9:15
    (555, 585, TimeBucket.EARLY_MORNING),       # 9:15-9:45
    (585, 690, TimeBucket.MID_MORNING),         # 9:45-11:30
    (690, 780, TimeBucket.LUNCH),               # 11:30-13:00
    (780, 870, TimeBucket.AFTERNOON),           # 13:00-14:30
    (870, 915, TimeBucket.CLOSING_APPROACH),    # 14:30-15:15
    (915, 930, TimeBucket.CLOSE_AUCTION),       # 15:15-15:30
]

_MAD_TO_SIGMA = 1.4826
_MIN_SLIPPAGE_DISPERSION_BPS = 1.0


def classify_time_bucket(
    timestamp: datetime, *, is_expiry_day: bool = False
) -> TimeBucket:
    """Classify a timestamp into a TimeBucket.

    Args:
        timestamp: Timestamp to classify. Aware timestamps are normalized to IST;
            naive timestamps are assumed to already be in IST.
        is_expiry_day: If True, overrides to EXPIRY_DAY_OVERRIDE.
    """
    if is_expiry_day:
        return TimeBucket.EXPIRY_DAY_OVERRIDE

    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(IST)

    minutes = timestamp.hour * 60 + timestamp.minute
    for start, end, bucket in _BUCKET_BOUNDARIES:
        if start <= minutes < end:
            return bucket

    return TimeBucket.MID_MORNING


# ── Main Calibrator ──────────────────────────────────────────────────────────


class OnlineCostCalibrator:
    """Learns true trading costs from paper and live fills.

    Updates per-instrument, per-time-bucket cost models with EWMA
    and provides calibrated cost estimates.
    """

    def __init__(
        self,
        config: CostCalibrationConfig | None = None,
        instrument_class_map: dict[str, str] | None = None,
    ) -> None:
        """Initialise the calibrator.

        Args:
            config: Calibration config (EWMA span, decay params).
            instrument_class_map: Maps instrument symbols to default
                classes (e.g. ``{"NIFTY": "nifty_futures"}``).
        """
        self.config = config or CostCalibrationConfig()
        self._models: dict[tuple[str, TimeBucket], _BucketModel] = {}
        self._observations: list[CostObservation] = []
        self._instrument_class_map = instrument_class_map or {}
        self._alpha = 2.0 / (self.config.ewma_span + 1)

    # ── Observation ──────────────────────────────────────────────────────

    def observe(self, obs: CostObservation) -> None:
        """Ingest a cost observation and update the relevant model.

        Called after every fill (paper or live).
        """
        key = (obs.instrument, obs.time_bucket)

        model = self._models.get(key)
        if model is None:
            model = _BucketModel()
            self._models[key] = model

        actual_slippage = self._compute_slippage_bps(obs)
        alpha = self._alpha

        # MAD outlier filter — reject extreme slippage (Leys et al. 2013)
        if model.n_observations >= 5:
            recent = [
                self._compute_slippage_bps(o)
                for o in self._observations[-20:]
                if (o.instrument, o.time_bucket) == key
            ]
            if len(recent) >= 5:
                med = statistics.median(recent)
                mad = statistics.median([abs(x - med) for x in recent])
                # Use a 1 bp dispersion floor so identical histories still reject
                # absurd fills instead of failing open on MAD == 0.
                sigma_robust = _MAD_TO_SIGMA * max(
                    mad,
                    _MIN_SLIPPAGE_DISPERSION_BPS,
                )
                if abs(actual_slippage - med) > 3 * sigma_robust:
                    logger.warning(
                        "Outlier slippage %.1f bps rejected for %s (MAD filter)",
                        actual_slippage,
                        obs.instrument,
                    )
                    return

        self._observations.append(obs)

        if model.n_observations == 0:
            model.spread_bps = obs.quoted_spread_bps
            model.slippage_bps = actual_slippage
            model.fill_latency_ms = obs.fill_latency_ms
            model.rejection_rate = 1.0 if obs.was_rejected else 0.0
            model.partial_fill_rate = 1.0 if obs.was_partial else 0.0
        else:
            model.spread_bps = alpha * obs.quoted_spread_bps + (1 - alpha) * model.spread_bps
            model.slippage_bps = alpha * actual_slippage + (1 - alpha) * model.slippage_bps
            model.fill_latency_ms = (
                alpha * obs.fill_latency_ms + (1 - alpha) * model.fill_latency_ms
            )
            rej = 1.0 if obs.was_rejected else 0.0
            model.rejection_rate = alpha * rej + (1 - alpha) * model.rejection_rate
            part = 1.0 if obs.was_partial else 0.0
            model.partial_fill_rate = alpha * part + (1 - alpha) * model.partial_fill_rate

        # Update impact regression statistics with EWMA decay
        decay = 1 - alpha
        model._sum_w = decay * model._sum_w + 1.0
        model._sum_x = decay * model._sum_x + obs.order_size_pct_adv
        model._sum_y = decay * model._sum_y + actual_slippage
        model._sum_xx = decay * model._sum_xx + obs.order_size_pct_adv**2
        model._sum_xy = (
            decay * model._sum_xy
            + obs.order_size_pct_adv * actual_slippage
        )

        model.n_observations += 1
        model.last_updated = obs.timestamp

    # ── Cost Estimate ────────────────────────────────────────────────────

    def get_cost_estimate(
        self,
        instrument: str,
        side: str,
        size_pct_adv: float,
        timestamp: datetime,
        *,
        is_expiry_day: bool = False,
    ) -> CostEstimate:
        """Return calibrated cost estimate for a hypothetical trade.

        Falls back to conservative defaults if insufficient observations.
        """
        bucket = classify_time_bucket(timestamp, is_expiry_day=is_expiry_day)
        key = (instrument, bucket)
        model = self._models.get(key)
        min_obs = self.config.min_observations_for_calibrated

        if model is not None and model.n_observations >= min_obs:
            slippage = model.slippage_bps + model.impact_coefficient * size_pct_adv
            return CostEstimate(
                spread_bps=model.spread_bps,
                slippage_bps=max(slippage, 0.0),
                rejection_prob=model.rejection_rate,
                partial_fill_prob=model.partial_fill_rate,
                expected_fill_latency_ms=model.fill_latency_ms,
                confidence=CostConfidence.CALIBRATED,
                n_observations=model.n_observations,
            )

        return self._conservative_default(instrument, size_pct_adv)

    # ── Aggregate Model ──────────────────────────────────────────────────

    def get_instrument_aggregate(self, instrument: str) -> _BucketModel | None:
        """Get aggregate model across all time buckets for an instrument.

        Returns None if no observations exist.
        """
        models = [
            m
            for (inst, _bucket), m in self._models.items()
            if inst == instrument
        ]
        if not models:
            return None

        total_n = sum(m.n_observations for m in models)
        if total_n == 0:
            return None

        agg = _BucketModel(n_observations=total_n)
        for m in models:
            w = m.n_observations / total_n
            agg.spread_bps += m.spread_bps * w
            agg.slippage_bps += m.slippage_bps * w
            agg.fill_latency_ms += m.fill_latency_ms * w
            agg.rejection_rate += m.rejection_rate * w
            agg.partial_fill_rate += m.partial_fill_rate * w
            agg._sum_x += m._sum_x
            agg._sum_y += m._sum_y
            agg._sum_xx += m._sum_xx
            agg._sum_xy += m._sum_xy
            agg._sum_w += m._sum_w
        return agg

    # ── Export for Backtest ───────────────────────────────────────────────

    def export_for_backtest(self) -> dict[str, CostSchedule]:
        """Export calibrated costs as CostSchedule per instrument."""
        instruments: set[str] = set()
        for inst, _bucket in self._models:
            instruments.add(inst)

        schedules: dict[str, CostSchedule] = {}
        for inst in sorted(instruments):
            bucket_spreads: dict[str, float] = {}
            normal_slippages: list[float] = []
            expiry_slippages: list[float] = []

            for (i, bucket), model in self._models.items():
                if i != inst or model.n_observations == 0:
                    continue
                bucket_spreads[bucket.value] = model.spread_bps
                if bucket == TimeBucket.EXPIRY_DAY_OVERRIDE:
                    expiry_slippages.append(model.slippage_bps)
                else:
                    normal_slippages.append(model.slippage_bps)

            agg = self.get_instrument_aggregate(inst)
            base_slip = agg.slippage_bps if agg else 0.0
            coeff = agg.impact_coefficient if agg else 0.0
            intercept = agg.impact_intercept if agg else 0.0

            avg_normal = sum(normal_slippages) / len(normal_slippages) if normal_slippages else 1.0
            avg_expiry = (
                sum(expiry_slippages) / len(expiry_slippages)
                if expiry_slippages
                else avg_normal
            )
            exp_mult = avg_expiry / avg_normal if avg_normal > 0 else 1.0

            schedules[inst] = CostSchedule(
                time_varying_spread=bucket_spreads,
                size_impact_coefficient=coeff,
                size_impact_intercept=intercept,
                base_slippage=base_slip,
                expiry_day_multiplier=exp_mult,
            )

        return schedules

    # ── Decay ────────────────────────────────────────────────────────────

    def compute_observation_weight(self, age_days: float) -> float:
        """Compute weight for an observation based on age.

        Full weight for observations within ``decay_start_days``.
        Exponential decay beyond that with given half-life.
        """
        if age_days <= self.config.decay_start_days:
            return 1.0
        excess = age_days - self.config.decay_start_days
        return math.exp(-excess * math.log(2) / self.config.decay_half_life_days)

    # ── Properties ───────────────────────────────────────────────────────

    @property
    def observations(self) -> list[CostObservation]:
        """Return all stored observations."""
        return list(self._observations)

    @property
    def model_count(self) -> int:
        """Number of instrument-bucket models tracked."""
        return len(self._models)

    def get_model(
        self, instrument: str, bucket: TimeBucket
    ) -> _BucketModel | None:
        """Get the model for a specific instrument-bucket pair."""
        return self._models.get((instrument, bucket))

    # ── Internal ─────────────────────────────────────────────────────────

    def _compute_slippage_bps(self, obs: CostObservation) -> float:
        # Scale-invariant: use max(|price|, tick_size) to avoid noise
        # amplification on cheap instruments (deep OTM options, penny stocks)
        _tick_size = 0.05  # NSE minimum tick for equities
        denom = max(abs(obs.order_price), _tick_size)
        return abs(obs.fill_price - obs.order_price) / denom * 10_000

    def _conservative_default(
        self, instrument: str, size_pct_adv: float
    ) -> CostEstimate:
        inst_class = self._instrument_class_map.get(instrument, "equity_large_cap")
        defaults = COST_DEFAULTS.get(inst_class, COST_DEFAULTS["equity_large_cap"])

        slippage = defaults["slippage_bps"] + defaults["impact_per_pct_adv"] * size_pct_adv

        return CostEstimate(
            spread_bps=defaults["spread_bps"],
            slippage_bps=slippage,
            rejection_prob=0.0,
            partial_fill_prob=0.0,
            expected_fill_latency_ms=0.0,
            confidence=CostConfidence.INSUFFICIENT_DATA,
            n_observations=0,
        )
