# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Feature store — pre-computed feature library.

Computes and caches features (momentum, volatility, etc.) as Parquet files.
Features are versioned by code_hash + data_hash for reproducibility.

Structure:
    data/features/{feature_name}/{YYYY}.parquet
    data/features/catalog.json  (feature metadata)
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
from collections.abc import Callable
from datetime import UTC, date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import DataError, DataNotFoundError

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)

# Type alias for feature computation functions
FeatureFunc = Callable[["pd.DataFrame"], "pd.DataFrame"]


class FeatureStore:
    """Pre-computed feature library with versioning.

    Features are computed once, stored as Parquet, and reused across
    experiments. Versioning via code_hash + data_hash ensures
    reproducibility between backtest and live.
    """

    def __init__(self, data_dir: Path | str = "data/features") -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.catalog_path = self.data_dir / "catalog.json"
        self._registry: dict[str, FeatureDefinition] = {}

    # ── Feature Registration ─────────────────────────────────────────────

    def register_feature(
        self,
        name: str,
        func: FeatureFunc,
        description: str = "",
        dependencies: list[str] | None = None,
    ) -> None:
        """Register a feature computation function.

        The function receives a DataFrame with columns:
            symbol, date, open, high, low, close, volume
        and must return a DataFrame with columns:
            symbol, date, {name}
        """
        code_hash = self._compute_code_hash(func)
        self._registry[name] = FeatureDefinition(
            name=name,
            func=func,
            description=description,
            code_hash=code_hash,
            dependencies=dependencies or [],
        )
        logger.info("Registered feature: %s (hash=%s)", name, code_hash[:8])

    def compute_feature(
        self,
        name: str,
        ohlcv: pd.DataFrame,
        *,
        as_of: date | None = None,
        window_end: date | None = None,
        force: bool = False,
    ) -> pd.DataFrame:
        """Compute a feature and cache the result.

        Feature computation must be explicitly bounded on the right edge to
        prevent future rows from leaking into the feature function. Callers
        must provide either:

        - ``as_of`` to let ``FeatureStore`` filter a larger frame down to the
          allowed point-in-time boundary, or
        - ``window_end`` when the input frame is already window-bounded and
          must be validated as such.

        If cached and not forced, returns cached version. If data_hash changed,
        recomputes automatically.
        """

        if name not in self._registry:
            msg = f"Feature not registered: {name}"
            raise DataNotFoundError(msg)

        defn = self._registry[name]
        bounded_ohlcv, boundary_end = self._prepare_ohlcv_for_compute(
            ohlcv, as_of=as_of, window_end=window_end
        )
        data_hash = self._compute_data_hash(bounded_ohlcv)

        # Check cache
        if not force:
            cached = self._load_cached(name, defn.code_hash, data_hash)
            if cached is not None:
                return cached

        # Compute
        logger.info("Computing feature: %s", name)
        result = defn.func(bounded_ohlcv)
        result = self._validate_feature_output(name, result, boundary_end)

        # Cache
        self._save_cached(name, result, defn.code_hash, data_hash)

        # Update catalog
        self._update_catalog(
            name, defn, data_hash, len(result), computed_through=boundary_end
        )

        return result

    def compute_feature_as_of(
        self,
        name: str,
        ohlcv: pd.DataFrame,
        as_of: date,
        *,
        force: bool = False,
    ) -> pd.DataFrame:
        """Compute a feature with an explicit point-in-time boundary."""
        return self.compute_feature(
            name, ohlcv, as_of=as_of, force=force
        )

    def compute_feature_window(
        self,
        name: str,
        ohlcv: pd.DataFrame,
        *,
        window_end: date,
        force: bool = False,
    ) -> pd.DataFrame:
        """Compute a feature from caller-sliced windowed input."""
        return self.compute_feature(
            name, ohlcv, window_end=window_end, force=force
        )

    def get_feature(
        self,
        name: str,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """Retrieve a pre-computed feature for given symbols and date range."""
        import pandas as pd

        feature_dir = self.data_dir / name
        if not feature_dir.exists():
            msg = f"Feature not found: {name}"
            raise DataNotFoundError(msg)

        parquet_files = sorted(feature_dir.glob("*.parquet"))
        # Exclude catalog.json-related files
        parquet_files = [f for f in parquet_files if f.suffix == ".parquet"]

        if not parquet_files:
            msg = f"No data files for feature: {name}"
            raise DataNotFoundError(msg)

        dfs = [pd.read_parquet(f) for f in parquet_files]
        df = pd.concat(dfs, ignore_index=True)

        df["date"] = pd.to_datetime(df["date"]).dt.date
        mask = (
            df["symbol"].isin(symbols)
            & (df["date"] >= start_date)
            & (df["date"] <= end_date)
        )
        result = df[mask].sort_values(["symbol", "date"]).reset_index(
            drop=True
        )

        if result.empty:
            msg = f"No data for {name} with symbols {symbols}"
            raise DataNotFoundError(msg)

        return result

    def list_features(self) -> list[dict[str, Any]]:
        """List all registered features with metadata."""
        catalog = self._load_catalog()
        return list(catalog.values())

    def invalidate(self, name: str) -> bool:
        """Invalidate cached data for a feature.

        Removes parquet files; next compute_feature will recompute.
        """
        feature_dir = self.data_dir / name
        if not feature_dir.exists():
            return False

        for f in feature_dir.glob("*.parquet"):
            f.unlink()

        catalog = self._load_catalog()
        if name in catalog:
            del catalog[name]
            self._save_catalog(catalog)

        logger.info("Invalidated feature cache: %s", name)
        return True

    # ── Built-in Features ────────────────────────────────────────────────

    @staticmethod
    def momentum_returns(
        ohlcv: pd.DataFrame, period: int = 252, skip: int = 21
    ) -> pd.DataFrame:
        """Compute momentum returns (skip recent month).

        Formula: close[t-skip] / close[t-period] - 1
        """
        import pandas as pd

        results = []
        for _symbol, group in ohlcv.groupby("symbol"):
            g = group.sort_values("date").copy()
            g["momentum"] = (
                g["close"].shift(skip) / g["close"].shift(period) - 1
            )
            results.append(
                g[["symbol", "date", "momentum"]].dropna()
            )

        if not results:
            return pd.DataFrame(columns=["symbol", "date", "momentum"])
        return pd.concat(results, ignore_index=True)

    @staticmethod
    def realized_volatility(
        ohlcv: pd.DataFrame, window: int = 20
    ) -> pd.DataFrame:
        """Compute realized volatility (annualized std of log returns).

        Uses Yang-Zhang-inspired close-to-close estimator for simplicity.
        Window = 20 trading days ~ 1 month.
        """
        import numpy as np
        import pandas as pd

        results = []
        for _symbol, group in ohlcv.groupby("symbol"):
            g = group.sort_values("date").copy()
            log_ret = np.log(g["close"] / g["close"].shift(1))
            g["volatility"] = log_ret.rolling(window).std() * np.sqrt(252)  # type: ignore[attr-defined]
            results.append(
                g[["symbol", "date", "volatility"]].dropna()
            )

        if not results:
            return pd.DataFrame(
                columns=["symbol", "date", "volatility"]
            )
        return pd.concat(results, ignore_index=True)

    # ── Private ──────────────────────────────────────────────────────────

    def _compute_code_hash(self, func: FeatureFunc) -> str:
        """Hash the source code of a feature function."""
        try:
            source = inspect.getsource(func)
        except OSError:
            source = func.__qualname__
        return hashlib.sha256(source.encode()).hexdigest()[:16]

    @staticmethod
    def _compute_data_hash(df: pd.DataFrame) -> str:
        """Hash the input data for cache validation."""
        import pandas as pd

        digest = hashlib.sha256()
        digest.update(str(tuple(df.columns)).encode())
        digest.update(str(tuple(str(dtype) for dtype in df.dtypes)).encode())
        row_hashes = pd.util.hash_pandas_object(df, index=True).to_numpy()
        digest.update(row_hashes.tobytes())
        return digest.hexdigest()[:16]

    def _load_cached(
        self, name: str, code_hash: str, data_hash: str
    ) -> pd.DataFrame | None:
        """Load cached feature if code+data hashes match."""
        import pandas as pd

        catalog = self._load_catalog()
        entry = catalog.get(name)
        if entry is None:
            return None
        if (
            entry.get("code_hash") != code_hash
            or entry.get("data_hash") != data_hash
        ):
            return None

        feature_dir = self.data_dir / name
        parquet_files = sorted(feature_dir.glob("*.parquet"))
        if not parquet_files:
            return None

        dfs = [pd.read_parquet(f) for f in parquet_files]
        return pd.concat(dfs, ignore_index=True)

    def _save_cached(
        self,
        name: str,
        df: pd.DataFrame,
        code_hash: str,
        data_hash: str,
    ) -> None:
        """Save computed feature to parquet."""
        feature_dir = self.data_dir / name
        feature_dir.mkdir(parents=True, exist_ok=True)

        # Save as single file (partition by year later if needed)
        path = feature_dir / "data.parquet"
        df.to_parquet(path, index=False)

    def _update_catalog(
        self,
        name: str,
        defn: FeatureDefinition,
        data_hash: str,
        row_count: int,
        *,
        computed_through: date,
    ) -> None:
        """Update feature catalog metadata."""
        from datetime import datetime

        catalog = self._load_catalog()
        catalog[name] = {
            "name": name,
            "description": defn.description,
            "code_hash": defn.code_hash,
            "data_hash": data_hash,
            "row_count": row_count,
            "dependencies": defn.dependencies,
            "computed_through": computed_through.isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._save_catalog(catalog)

    def _load_catalog(self) -> dict[str, Any]:
        """Load feature catalog from JSON."""
        if not self.catalog_path.exists():
            return {}
        return json.loads(self.catalog_path.read_text())  # type: ignore[no-any-return]

    def _save_catalog(self, catalog: dict[str, Any]) -> None:
        """Save feature catalog to JSON."""
        self.catalog_path.write_text(
            json.dumps(catalog, indent=2) + "\n"
        )

    def _prepare_ohlcv_for_compute(
        self,
        ohlcv: pd.DataFrame,
        *,
        as_of: date | None = None,
        window_end: date | None = None,
    ) -> tuple[pd.DataFrame, date]:
        """Normalize and bound feature input on the right edge."""
        import pandas as pd

        if (as_of is None) == (window_end is None):
            msg = (
                "Feature computation requires exactly one of as_of "
                "or window_end"
            )
            raise DataError(msg)

        if "symbol" not in ohlcv.columns or "date" not in ohlcv.columns:
            msg = "OHLCV input must contain symbol and date columns"
            raise DataError(msg)

        boundary_end = as_of if as_of is not None else window_end
        if boundary_end is None:
            msg = "Feature computation boundary could not be resolved"
            raise DataError(msg)

        prepared = ohlcv.copy()
        prepared["date"] = pd.to_datetime(prepared["date"]).dt.date
        prepared = prepared.sort_values(["symbol", "date"]).reset_index(
            drop=True
        )

        if as_of is not None:
            return (
                prepared[prepared["date"] <= as_of]
                .reset_index(drop=True),
                boundary_end,
            )

        future_rows = prepared[prepared["date"] > boundary_end]
        if not future_rows.empty:
            max_date = future_rows["date"].max()
            msg = (
                "Window-bounded feature input exceeds window_end "
                f"{boundary_end} (max date {max_date})"
            )
            raise DataError(msg)

        return prepared, boundary_end

    def _validate_feature_output(
        self,
        name: str,
        result: pd.DataFrame,
        boundary_end: date,
    ) -> pd.DataFrame:
        """Validate feature output schema and temporal boundary."""
        import pandas as pd

        if "symbol" not in result.columns or "date" not in result.columns:
            msg = f"Feature {name} must return symbol and date columns"
            raise DataError(msg)

        prepared = result.copy()
        prepared["date"] = pd.to_datetime(prepared["date"]).dt.date
        future_rows = prepared[prepared["date"] > boundary_end]
        if not future_rows.empty:
            max_date = future_rows["date"].max()
            msg = (
                f"Feature {name} produced rows beyond boundary "
                f"{boundary_end} (max date {max_date})"
            )
            raise DataError(msg)

        return prepared.sort_values(["symbol", "date"]).reset_index(
            drop=True
        )


class FeatureDefinition:
    """Metadata for a registered feature."""

    __slots__ = (
        "code_hash",
        "dependencies",
        "description",
        "func",
        "name",
    )

    def __init__(
        self,
        name: str,
        func: FeatureFunc,
        description: str,
        code_hash: str,
        dependencies: list[str],
    ) -> None:
        self.name = name
        self.func = func
        self.description = description
        self.code_hash = code_hash
        self.dependencies = dependencies
