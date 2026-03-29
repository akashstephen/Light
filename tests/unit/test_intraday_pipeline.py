"""Tests for Intraday Data Pipeline (M-26).

Validates bar storage, gap detection, session boundaries,
QC checks, bar aggregation, and data retrieval.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from light.core.constants import IST
from light.intraday.pipeline import (
    GapInfo,
    IntradayBar,
    IntradayQCReport,
    IntradayStore,
    Timeframe,
    generate_sample_bars,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# Use a known trading day (Monday)
_TRADE_DATE = dt.date(2025, 1, 6)
_SESSION_START = dt.datetime(2025, 1, 6, 9, 15, tzinfo=IST)
_SESSION_END = dt.datetime(2025, 1, 6, 15, 30, tzinfo=IST)


def _make_bar(
    symbol: str = "RELIANCE",
    ts: dt.datetime | None = None,
    o: float = 100.0,
    h: float = 101.0,
    l: float = 99.0,  # noqa: E741
    c: float = 100.5,
    vol: int = 10000,
    tf: Timeframe = Timeframe.MIN_1,
) -> IntradayBar:
    if ts is None:
        ts = _SESSION_START
    return IntradayBar(
        symbol=symbol, timestamp=ts, open=o, high=h, low=l, close=c,
        volume=vol, timeframe=tf,
    )


def _make_session_bars(
    symbol: str = "RELIANCE",
    date: dt.date = _TRADE_DATE,
    tf: Timeframe = Timeframe.MIN_1,
    n_bars: int = 10,
    base_price: float = 100.0,
) -> list[IntradayBar]:
    """Create sequential bars within a session."""
    interval = 1 if tf == Timeframe.MIN_1 else 5
    start = dt.datetime.combine(date, dt.time(9, 15, tzinfo=IST))
    bars = []
    for i in range(n_bars):
        ts = start + dt.timedelta(minutes=i * interval)
        bars.append(
            _make_bar(symbol=symbol, ts=ts, o=base_price + i, h=base_price + i + 1,
                      l=base_price + i - 0.5, c=base_price + i + 0.5, vol=1000 * (i + 1), tf=tf)
        )
    return bars


@pytest.fixture()
def store(tmp_path: type) -> IntradayStore:
    return IntradayStore(root=tmp_path)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Store — write / read
# ---------------------------------------------------------------------------


class TestIntradayStoreWrite:
    """Test bar persistence."""

    def test_append_returns_count(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=5)
        count = store.append_bars(bars)
        assert count == 5

    def test_append_empty_returns_zero(self, store: IntradayStore) -> None:
        assert store.append_bars([]) == 0

    def test_dedup_on_reappend(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=5)
        store.append_bars(bars)
        # Re-append same bars
        count2 = store.append_bars(bars)
        # Dedup should mean no *net* new records
        df = store.get_bars(["RELIANCE"], _SESSION_START, _SESSION_END)
        assert len(df) == 5

    def test_multi_symbol(self, store: IntradayStore) -> None:
        bars_a = _make_session_bars(symbol="RELIANCE", n_bars=3)
        bars_b = _make_session_bars(symbol="TCS", n_bars=4)
        store.append_bars(bars_a + bars_b)
        df = store.get_bars(["RELIANCE", "TCS"], _SESSION_START, _SESSION_END)
        assert len(df[df["symbol"] == "RELIANCE"]) == 3
        assert len(df[df["symbol"] == "TCS"]) == 4


class TestIntradayStoreRead:
    """Test data retrieval."""

    def test_get_bars_filters_by_symbol(self, store: IntradayStore) -> None:
        bars = _make_session_bars(symbol="RELIANCE", n_bars=5)
        bars += _make_session_bars(symbol="TCS", n_bars=3)
        store.append_bars(bars)
        df = store.get_bars(["RELIANCE"], _SESSION_START, _SESSION_END)
        assert len(df) == 5
        assert set(df["symbol"]) == {"RELIANCE"}

    def test_get_bars_time_range(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=30)
        store.append_bars(bars)
        # First 10 minutes only
        end = _SESSION_START + dt.timedelta(minutes=9)
        df = store.get_bars(["RELIANCE"], _SESSION_START, end)
        assert len(df) == 10

    def test_get_bars_empty_result(self, store: IntradayStore) -> None:
        df = store.get_bars(["NOBODY"], _SESSION_START, _SESSION_END)
        assert len(df) == 0
        assert "symbol" in df.columns

    def test_get_bars_sorted(self, store: IntradayStore) -> None:
        # Insert in reverse order
        bars = list(reversed(_make_session_bars(n_bars=10)))
        store.append_bars(bars)
        df = store.get_bars(["RELIANCE"], _SESSION_START, _SESSION_END)
        timestamps = df["timestamp"].tolist()
        assert timestamps == sorted(timestamps)


# ---------------------------------------------------------------------------
# QC Checks
# ---------------------------------------------------------------------------


class TestIntradayQC:
    """Quality checks on intraday data."""

    def test_qc_passes_for_clean_data(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=20)
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert isinstance(report, IntradayQCReport)
        assert report.passed
        assert report.checks_failed == 0

    def test_qc_fails_for_no_data(self, store: IntradayStore) -> None:
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert not report.passed
        assert "No data" in report.errors[0]

    def test_qc_detects_negative_price(self, store: IntradayStore) -> None:
        bars = [_make_bar(o=-5.0, h=10.0, l=-6.0, c=5.0)]
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert report.checks_failed > 0
        assert any("non-positive" in e for e in report.errors)

    def test_qc_detects_high_lt_low(self, store: IntradayStore) -> None:
        bars = [_make_bar(o=100.0, h=95.0, l=105.0, c=100.0)]
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert any("high < low" in e for e in report.errors)

    def test_qc_detects_negative_volume(self, store: IntradayStore) -> None:
        bars = [_make_bar(vol=-100)]
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert any("negative volume" in e for e in report.errors)

    def test_qc_report_dataset_name(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=5)
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert "1min" in report.dataset
        assert _TRADE_DATE.isoformat() in report.dataset


# ---------------------------------------------------------------------------
# Gap Detection
# ---------------------------------------------------------------------------


class TestGapDetection:
    """Gap detection within trading sessions."""

    def test_no_gaps_in_continuous_bars(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=20)
        store.append_bars(bars)
        gaps = store.detect_gaps(["RELIANCE"], _TRADE_DATE)
        assert len(gaps) == 0

    def test_detects_gap(self, store: IntradayStore) -> None:
        # Create bars with a 5-minute gap (missing bars at minute 2, 3, 4)
        bars = _make_session_bars(n_bars=10)
        # Remove bars at index 2, 3, 4 (minutes 2, 3, 4)
        bars_with_gap = [b for i, b in enumerate(bars) if i not in (2, 3, 4)]
        store.append_bars(bars_with_gap)
        gaps = store.detect_gaps(["RELIANCE"], _TRADE_DATE)
        assert len(gaps) > 0
        assert isinstance(gaps[0], GapInfo)
        assert gaps[0].symbol == "RELIANCE"

    def test_gap_info_fields(self, store: IntradayStore) -> None:
        bars = _make_session_bars(n_bars=10)
        # Remove bar at index 3 (3 min gap isn't > 1.5x, remove 3 and 4)
        bars_with_gap = [b for i, b in enumerate(bars) if i not in (3, 4, 5)]
        store.append_bars(bars_with_gap)
        gaps = store.detect_gaps(["RELIANCE"], _TRADE_DATE)
        assert len(gaps) >= 1
        gap = gaps[0]
        assert gap.gap_minutes > 1.5  # > 1.5 * interval

    def test_no_gaps_for_empty_data(self, store: IntradayStore) -> None:
        gaps = store.detect_gaps(["NOBODY"], _TRADE_DATE)
        assert gaps == []


# ---------------------------------------------------------------------------
# Bar Aggregation (1min → 5min)
# ---------------------------------------------------------------------------


class TestBarAggregation:
    """Resampling 1-min bars to 5-min bars."""

    def test_resample_basic(self) -> None:
        bars = _make_session_bars(n_bars=10, tf=Timeframe.MIN_1)
        result = IntradayStore.resample_1min_to_5min(bars)
        assert len(result) == 2  # 10 bars → 2 x 5-min buckets

    def test_resample_ohlcv_correctness(self) -> None:
        bars = _make_session_bars(n_bars=5, tf=Timeframe.MIN_1, base_price=100.0)
        result = IntradayStore.resample_1min_to_5min(bars)
        assert len(result) == 1
        agg = result[0]
        # Open = first bar's open
        assert agg.open == bars[0].open
        # Close = last bar's close
        assert agg.close == bars[-1].close
        # High = max of all highs
        assert agg.high == max(b.high for b in bars)
        # Low = min of all lows
        assert agg.low == min(b.low for b in bars)
        # Volume = sum
        assert agg.volume == sum(b.volume for b in bars)

    def test_resample_timeframe(self) -> None:
        bars = _make_session_bars(n_bars=5, tf=Timeframe.MIN_1)
        result = IntradayStore.resample_1min_to_5min(bars)
        assert all(b.timeframe == Timeframe.MIN_5 for b in result)

    def test_resample_empty(self) -> None:
        assert IntradayStore.resample_1min_to_5min([]) == []

    def test_resample_preserves_symbol(self) -> None:
        bars = _make_session_bars(symbol="HDFCBANK", n_bars=5)
        result = IntradayStore.resample_1min_to_5min(bars)
        assert all(b.symbol == "HDFCBANK" for b in result)

    def test_resample_multi_symbol(self) -> None:
        bars_a = _make_session_bars(symbol="A", n_bars=5)
        bars_b = _make_session_bars(symbol="B", n_bars=5)
        result = IntradayStore.resample_1min_to_5min(bars_a + bars_b)
        symbols = {b.symbol for b in result}
        assert symbols == {"A", "B"}


# ---------------------------------------------------------------------------
# Sample Data Generator
# ---------------------------------------------------------------------------


class TestSampleGenerator:
    """Synthetic data generation for testing."""

    def test_generates_bars(self) -> None:
        bars = generate_sample_bars("NIFTY", _TRADE_DATE)
        assert len(bars) > 0
        assert all(isinstance(b, IntradayBar) for b in bars)

    def test_session_boundaries(self) -> None:
        bars = generate_sample_bars("NIFTY", _TRADE_DATE)
        first = bars[0].timestamp
        last = bars[-1].timestamp
        assert first.time() >= dt.time(9, 15)
        assert last.time() < dt.time(15, 30)

    def test_positive_prices(self) -> None:
        bars = generate_sample_bars("NIFTY", _TRADE_DATE)
        for b in bars:
            assert b.open > 0
            assert b.high > 0
            assert b.low > 0
            assert b.close > 0
            assert b.volume > 0

    def test_high_ge_low(self) -> None:
        bars = generate_sample_bars("NIFTY", _TRADE_DATE)
        for b in bars:
            assert b.high >= b.low

    def test_non_trading_day_returns_empty(self) -> None:
        # Saturday
        bars = generate_sample_bars("NIFTY", dt.date(2025, 1, 4))
        assert bars == []

    def test_5min_bars(self) -> None:
        bars_1m = generate_sample_bars("NIFTY", _TRADE_DATE, Timeframe.MIN_1)
        bars_5m = generate_sample_bars("NIFTY", _TRADE_DATE, Timeframe.MIN_5)
        assert len(bars_1m) > len(bars_5m)
        assert all(b.timeframe == Timeframe.MIN_5 for b in bars_5m)

    def test_deterministic_with_seed(self) -> None:
        bars_a = generate_sample_bars("NIFTY", _TRADE_DATE, seed=123)
        bars_b = generate_sample_bars("NIFTY", _TRADE_DATE, seed=123)
        assert [b.close for b in bars_a] == [b.close for b in bars_b]

    def test_different_seeds_differ(self) -> None:
        bars_a = generate_sample_bars("NIFTY", _TRADE_DATE, seed=1)
        bars_b = generate_sample_bars("NIFTY", _TRADE_DATE, seed=2)
        assert [b.close for b in bars_a] != [b.close for b in bars_b]


# ---------------------------------------------------------------------------
# Cross-module: store + generator integration
# ---------------------------------------------------------------------------


class TestStoreIntegration:
    """End-to-end: generate → store → retrieve → QC."""

    def test_roundtrip(self, store: IntradayStore) -> None:
        bars = generate_sample_bars("RELIANCE", _TRADE_DATE)
        store.append_bars(bars)
        df = store.get_bars(["RELIANCE"], _SESSION_START, _SESSION_END)
        assert len(df) == len(bars)

    def test_qc_on_generated_data(self, store: IntradayStore) -> None:
        bars = generate_sample_bars("RELIANCE", _TRADE_DATE)
        store.append_bars(bars)
        report = store.run_qc(["RELIANCE"], _TRADE_DATE)
        assert report.passed

    def test_no_gaps_in_generated_data(self, store: IntradayStore) -> None:
        bars = generate_sample_bars("RELIANCE", _TRADE_DATE)
        store.append_bars(bars)
        gaps = store.detect_gaps(["RELIANCE"], _TRADE_DATE)
        assert len(gaps) == 0
