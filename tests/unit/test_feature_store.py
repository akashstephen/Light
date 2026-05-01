# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for FeatureStore (M-23)."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

from light.core.errors import DataError, DataNotFoundError
from light.research.feature_store import FeatureStore

if TYPE_CHECKING:
    from pathlib import Path

# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def fs(tmp_path: Path) -> FeatureStore:
    """FeatureStore with temporary data directory."""
    return FeatureStore(tmp_path)


def _make_ohlcv(
    symbols: list[str] | None = None,
    days: int = 300,
    start: str = "2023-01-01",
) -> pd.DataFrame:
    """Generate synthetic OHLCV data."""
    if symbols is None:
        symbols = ["RELIANCE", "INFY"]

    rng = np.random.default_rng(42)
    records = []
    dates = pd.bdate_range(start, periods=days)
    for sym in symbols:
        price = 1000.0
        for d in dates:
            ret = rng.normal(0.0005, 0.02)
            price *= 1 + ret
            o = price * (1 + rng.normal(0, 0.005))
            h = max(price, o) * (1 + abs(rng.normal(0, 0.01)))
            low = min(price, o) * (1 - abs(rng.normal(0, 0.01)))
            vol = int(rng.integers(100000, 5000000))
            records.append(
                {
                    "symbol": sym,
                    "date": d.date(),
                    "open": round(o, 2),
                    "high": round(h, 2),
                    "low": round(low, 2),
                    "close": round(price, 2),
                    "volume": vol,
                }
            )
    return pd.DataFrame(records)


def _simple_feature(df: pd.DataFrame) -> pd.DataFrame:
    """A trivial feature: close / open ratio."""
    result = df[["symbol", "date"]].copy()
    result["co_ratio"] = df["close"] / df["open"]
    return result


def _bad_feature(df: pd.DataFrame) -> pd.DataFrame:
    """Feature that doesn't return required columns."""
    return pd.DataFrame({"value": [1, 2, 3]})


def _future_close_feature(df: pd.DataFrame) -> pd.DataFrame:
    """Intentionally unsafe feature that peeks one row ahead."""
    result = df[["symbol", "date"]].copy()
    result["next_close"] = df.groupby("symbol")["close"].shift(-1)
    return result.dropna()


# ── Registration Tests ───────────────────────────────────────────────────────


class TestRegistration:
    def test_register_feature(self, fs: FeatureStore) -> None:
        fs.register_feature(
            "co_ratio", _simple_feature, description="Close/Open ratio"
        )
        assert "co_ratio" in fs._registry

    def test_register_with_dependencies(self, fs: FeatureStore) -> None:
        fs.register_feature(
            "momentum_signal",
            _simple_feature,
            dependencies=["momentum", "volatility"],
        )
        assert fs._registry["momentum_signal"].dependencies == [
            "momentum",
            "volatility",
        ]


# ── Compute Tests ────────────────────────────────────────────────────────────


class TestCompute:
    def test_compute_and_cache(self, fs: FeatureStore) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=50)
        as_of = ohlcv["date"].max()

        result = fs.compute_feature_as_of("co_ratio", ohlcv, as_of=as_of)
        assert "co_ratio" in result.columns
        assert len(result) == len(ohlcv)

        # Second call should use cache
        cached = fs.compute_feature_as_of("co_ratio", ohlcv, as_of=as_of)
        assert len(cached) == len(result)

    def test_compute_unregistered_raises(self, fs: FeatureStore) -> None:
        ohlcv = _make_ohlcv(days=10)
        with pytest.raises(DataNotFoundError, match="not registered"):
            fs.compute_feature_as_of(
                "nonexistent", ohlcv, as_of=ohlcv["date"].max()
            )

    def test_bad_feature_raises(self, fs: FeatureStore) -> None:
        fs.register_feature("bad", _bad_feature)
        ohlcv = _make_ohlcv(days=10)
        with pytest.raises(DataError, match="symbol and date"):
            fs.compute_feature_as_of("bad", ohlcv, as_of=ohlcv["date"].max())

    def test_force_recompute(self, fs: FeatureStore) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=30)
        as_of = ohlcv["date"].max()

        fs.compute_feature_as_of("co_ratio", ohlcv, as_of=as_of)
        result = fs.compute_feature_as_of(
            "co_ratio", ohlcv, as_of=as_of, force=True
        )
        assert len(result) == len(ohlcv)

    def test_catalog_updated(self, fs: FeatureStore) -> None:
        fs.register_feature(
            "co_ratio", _simple_feature, description="test feature"
        )
        ohlcv = _make_ohlcv(days=30)
        as_of = ohlcv["date"].max()
        fs.compute_feature_as_of("co_ratio", ohlcv, as_of=as_of)

        features = fs.list_features()
        assert len(features) == 1
        assert features[0]["name"] == "co_ratio"
        assert features[0]["description"] == "test feature"
        assert features[0]["computed_through"] == as_of.isoformat()
        assert "updated_at" in features[0]

    def test_data_hash_changes_when_middle_row_changes(self, fs: FeatureStore) -> None:
        ohlcv = _make_ohlcv(days=30)
        modified = ohlcv.copy()
        modified.loc[len(modified) // 2, "close"] += 1.23
        assert fs._compute_data_hash(ohlcv) != fs._compute_data_hash(modified)

    def test_compute_requires_explicit_boundary(
        self, fs: FeatureStore
    ) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=10)

        with pytest.raises(
            DataError, match="exactly one of as_of or window_end"
        ):
            fs.compute_feature("co_ratio", ohlcv)

    def test_compute_as_of_filters_future_rows(
        self, fs: FeatureStore
    ) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=20)
        as_of = ohlcv["date"].iloc[7]

        result = fs.compute_feature_as_of("co_ratio", ohlcv, as_of=as_of)

        assert not result.empty
        assert result["date"].max() <= as_of

    def test_compute_window_rejects_future_rows(
        self, fs: FeatureStore
    ) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=15)

        with pytest.raises(DataError, match="exceeds window_end"):
            fs.compute_feature_window(
                "co_ratio", ohlcv, window_end=ohlcv["date"].iloc[5]
            )

    def test_compute_window_accepts_bounded_input(
        self, fs: FeatureStore
    ) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=15).iloc[:6].copy()
        window_end = ohlcv["date"].max()

        result = fs.compute_feature_window(
            "co_ratio", ohlcv, window_end=window_end
        )

        assert len(result) == len(ohlcv)
        assert result["date"].max() == window_end

    def test_as_of_prevents_future_row_leakage(
        self, fs: FeatureStore
    ) -> None:
        fs.register_feature("next_close", _future_close_feature)
        ohlcv = _make_ohlcv(symbols=["RELIANCE"], days=5)
        as_of = ohlcv["date"].iloc[2]

        result = fs.compute_feature_as_of("next_close", ohlcv, as_of=as_of)

        assert set(result["date"]) == {ohlcv["date"].iloc[0], ohlcv["date"].iloc[1]}
        assert as_of not in set(result["date"])


# ── get_feature Tests ────────────────────────────────────────────────────────


class TestGetFeature:
    def test_retrieve_computed_feature(self, fs: FeatureStore) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(symbols=["RELIANCE", "INFY"], days=100)
        fs.compute_feature_as_of(
            "co_ratio", ohlcv, as_of=ohlcv["date"].max()
        )

        result = fs.get_feature(
            "co_ratio",
            ["RELIANCE"],
            date(2023, 1, 1),
            date(2023, 12, 31),
        )
        assert all(result["symbol"] == "RELIANCE")
        assert "co_ratio" in result.columns

    def test_feature_not_found(self, fs: FeatureStore) -> None:
        with pytest.raises(DataNotFoundError):
            fs.get_feature(
                "nonexistent", ["A"], date(2023, 1, 1), date(2023, 12, 31)
            )


# ── Built-in Features ───────────────────────────────────────────────────────


class TestBuiltinFeatures:
    def test_momentum_returns(self) -> None:
        ohlcv = _make_ohlcv(symbols=["RELIANCE"], days=300)
        result = FeatureStore.momentum_returns(ohlcv, period=252, skip=21)

        assert "momentum" in result.columns
        assert len(result) > 0
        assert all(result["symbol"] == "RELIANCE")
        # Momentum should be finite
        assert result["momentum"].notna().all()

    def test_momentum_empty_input(self) -> None:
        empty = pd.DataFrame(
            columns=["symbol", "date", "open", "high", "low", "close", "volume"]
        )
        result = FeatureStore.momentum_returns(empty)
        assert len(result) == 0

    def test_realized_volatility(self) -> None:
        ohlcv = _make_ohlcv(symbols=["INFY"], days=100)
        result = FeatureStore.realized_volatility(ohlcv, window=20)

        assert "volatility" in result.columns
        assert len(result) > 0
        # Volatility should be positive
        assert (result["volatility"] > 0).all()

    def test_volatility_empty_input(self) -> None:
        empty = pd.DataFrame(
            columns=["symbol", "date", "open", "high", "low", "close", "volume"]
        )
        result = FeatureStore.realized_volatility(empty)
        assert len(result) == 0


# ── Invalidate Tests ─────────────────────────────────────────────────────────


class TestInvalidate:
    def test_invalidate_clears_cache(self, fs: FeatureStore) -> None:
        fs.register_feature("co_ratio", _simple_feature)
        ohlcv = _make_ohlcv(days=30)
        fs.compute_feature_as_of(
            "co_ratio", ohlcv, as_of=ohlcv["date"].max()
        )

        assert fs.invalidate("co_ratio")
        # After invalidation, get_feature should fail (no data files)
        with pytest.raises(DataNotFoundError):
            fs.get_feature(
                "co_ratio",
                ["RELIANCE"],
                date(2023, 1, 1),
                date(2023, 12, 31),
            )

    def test_invalidate_nonexistent(self, fs: FeatureStore) -> None:
        assert not fs.invalidate("nonexistent")
