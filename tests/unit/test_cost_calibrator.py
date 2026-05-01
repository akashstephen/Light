# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-33: Online Cost Calibrator."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from light.core.constants import IST
from light.costs.calibrator import (
    CostCalibrationConfig,
    CostConfidence,
    CostEstimate,
    CostObservation,
    OnlineCostCalibrator,
    TimeBucket,
    classify_time_bucket,
)

# ── Helpers ──────────────────────────────────────────────────────────────────


def _obs(
    instrument: str = "RELIANCE",
    timestamp: datetime | None = None,
    time_bucket: TimeBucket = TimeBucket.MID_MORNING,
    side: str = "BUY",
    order_size_lots: int = 10,
    order_size_pct_adv: float = 0.01,
    expected_price: float = 2500.0,
    order_price: float = 2500.0,
    fill_price: float = 2501.0,
    quoted_spread_bps: float = 2.0,
    fill_latency_ms: float = 50.0,
) -> CostObservation:
    if timestamp is None:
        timestamp = datetime(2024, 6, 15, 10, 30, tzinfo=IST)
    return CostObservation(
        instrument=instrument,
        timestamp=timestamp,
        time_bucket=time_bucket,
        side=side,
        order_size_lots=order_size_lots,
        order_size_pct_adv=order_size_pct_adv,
        expected_price=expected_price,
        order_price=order_price,
        fill_price=fill_price,
        quoted_spread_bps=quoted_spread_bps,
        fill_latency_ms=fill_latency_ms,
    )


# ── TimeBucket Classification ────────────────────────────────────────────────


class TestClassifyTimeBucket:
    def test_open_auction(self) -> None:
        ts = datetime(2024, 6, 15, 9, 10, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.OPEN_AUCTION

    def test_early_morning(self) -> None:
        ts = datetime(2024, 6, 15, 9, 30, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.EARLY_MORNING

    def test_mid_morning(self) -> None:
        ts = datetime(2024, 6, 15, 10, 30, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.MID_MORNING

    def test_lunch(self) -> None:
        ts = datetime(2024, 6, 15, 12, 0, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.LUNCH

    def test_afternoon(self) -> None:
        ts = datetime(2024, 6, 15, 14, 0, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.AFTERNOON

    def test_closing_approach(self) -> None:
        ts = datetime(2024, 6, 15, 15, 0, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.CLOSING_APPROACH

    def test_close_auction(self) -> None:
        ts = datetime(2024, 6, 15, 15, 20, tzinfo=IST)
        assert classify_time_bucket(ts) == TimeBucket.CLOSE_AUCTION

    def test_expiry_day_override(self) -> None:
        ts = datetime(2024, 6, 15, 10, 30, tzinfo=IST)
        assert (
            classify_time_bucket(ts, is_expiry_day=True)
            == TimeBucket.EXPIRY_DAY_OVERRIDE
        )

    def test_aware_timestamps_are_normalized_to_ist(self) -> None:
        ts = datetime(2024, 6, 15, 4, 0, tzinfo=UTC)  # 09:30 IST
        assert classify_time_bucket(ts) == TimeBucket.EARLY_MORNING


# ── EWMA Observation ─────────────────────────────────────────────────────────


class TestObserve:
    def test_single_observation_initialises_model(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(_obs())
        assert cal.model_count == 1

    def test_multiple_observations_accumulate(self) -> None:
        cal = OnlineCostCalibrator(config=CostCalibrationConfig(ewma_span=5))
        for _ in range(5):
            cal.observe(_obs(quoted_spread_bps=10.0))
        cal.observe(_obs(quoted_spread_bps=2.0))
        model = cal.get_model("RELIANCE", TimeBucket.MID_MORNING)
        assert model is not None
        assert model.spread_bps < 10.0

    def test_different_symbols_tracked_separately(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(_obs(instrument="RELIANCE", quoted_spread_bps=2.0))
        cal.observe(_obs(instrument="TCS", quoted_spread_bps=8.0))
        m_r = cal.get_model("RELIANCE", TimeBucket.MID_MORNING)
        m_t = cal.get_model("TCS", TimeBucket.MID_MORNING)
        assert m_r is not None and m_t is not None
        assert m_r.spread_bps < m_t.spread_bps

    def test_different_buckets_tracked_separately(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(
            _obs(time_bucket=TimeBucket.OPEN_AUCTION, quoted_spread_bps=10.0)
        )
        cal.observe(
            _obs(time_bucket=TimeBucket.LUNCH, quoted_spread_bps=2.0)
        )
        m_open = cal.get_model("RELIANCE", TimeBucket.OPEN_AUCTION)
        m_lunch = cal.get_model("RELIANCE", TimeBucket.LUNCH)
        assert m_open is not None and m_lunch is not None
        assert m_open.spread_bps > m_lunch.spread_bps

    def test_zero_mad_history_rejects_extreme_outlier_without_storing_it(self) -> None:
        cal = OnlineCostCalibrator()
        for _ in range(5):
            cal.observe(_obs(order_price=2500.0, fill_price=2500.25))

        model_before = cal.get_model("RELIANCE", TimeBucket.MID_MORNING)
        assert model_before is not None
        assert model_before.n_observations == 5

        cal.observe(_obs(order_price=2500.0, fill_price=2600.0))

        model_after = cal.get_model("RELIANCE", TimeBucket.MID_MORNING)
        assert model_after is not None
        assert model_after.n_observations == 5
        assert len(cal.observations) == 5


# ── Cost Estimate (with fallback) ────────────────────────────────────────────


class TestCostEstimate:
    def test_calibrated_estimate(self) -> None:
        config = CostCalibrationConfig(min_observations_for_calibrated=1)
        cal = OnlineCostCalibrator(config=config)
        cal.observe(_obs())
        ts = datetime(2024, 6, 15, 10, 30, tzinfo=IST)
        est = cal.get_cost_estimate("RELIANCE", "BUY", 0.01, ts)
        assert isinstance(est, CostEstimate)
        assert est.spread_bps > 0

    def test_unknown_instrument_returns_default(self) -> None:
        cal = OnlineCostCalibrator()
        ts = datetime(2024, 6, 15, 10, 30, tzinfo=IST)
        est = cal.get_cost_estimate("UNKNOWN_SYM", "BUY", 0.01, ts)
        assert isinstance(est, CostEstimate)
        assert est.spread_bps > 0

    def test_utc_timestamp_matches_ist_bucket(self) -> None:
        config = CostCalibrationConfig(min_observations_for_calibrated=1)
        cal = OnlineCostCalibrator(config=config)
        cal.observe(_obs(time_bucket=TimeBucket.EARLY_MORNING))
        ts = datetime(2024, 6, 15, 4, 0, tzinfo=UTC)  # 09:30 IST
        est = cal.get_cost_estimate("RELIANCE", "BUY", 0.01, ts)
        assert est.confidence is CostConfidence.CALIBRATED
        assert est.n_observations == 1


# ── Export ────────────────────────────────────────────────────────────────────


class TestExport:
    def test_export_returns_dict(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(_obs())
        schedule = cal.export_for_backtest()
        assert isinstance(schedule, dict)
        assert "RELIANCE" in schedule

    def test_export_empty_returns_empty(self) -> None:
        cal = OnlineCostCalibrator()
        schedule = cal.export_for_backtest()
        assert schedule == {}


# ── Observation Weight ───────────────────────────────────────────────────────


class TestObservationWeight:
    def test_recent_has_full_weight(self) -> None:
        cal = OnlineCostCalibrator()
        assert cal.compute_observation_weight(0.0) == pytest.approx(1.0)

    def test_old_has_decayed_weight(self) -> None:
        cal = OnlineCostCalibrator()
        # Default decay_start_days=60, so 100 days should decay
        weight = cal.compute_observation_weight(100.0)
        assert weight < 1.0
        assert weight > 0.0


# ── Properties ───────────────────────────────────────────────────────────────


class TestProperties:
    def test_observations_list(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(_obs())
        assert len(cal.observations) == 1

    def test_model_count(self) -> None:
        cal = OnlineCostCalibrator()
        cal.observe(_obs())
        assert cal.model_count == 1

    def test_get_model_missing(self) -> None:
        cal = OnlineCostCalibrator()
        assert cal.get_model("X", TimeBucket.LUNCH) is None
