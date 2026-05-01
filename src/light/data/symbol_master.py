# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Symbol master — canonical symbol identity and corporate actions.

Provides ISIN-based symbol lookup, historical name resolution,
and corporate action adjusted prices. ISIN is the stable identifier;
NSE symbols change over time (mergers, rebranding).

Data stored as JSON (symbol master) and Parquet (adjustment factors).
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import (
    SymbolNotFoundError,
    UnsupportedCorporateActionError,
)
from light.core.types import Symbol

if TYPE_CHECKING:
    from light.core.protocols import DataStoreProtocol

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)

DEFAULT_ADJUSTMENT_DIRNAME = "adjustment_factors"
LEGACY_ADJUSTMENT_DIRNAME = "adjustments"
SUPPORTED_FACTOR_ACTIONS = frozenset({"SPLIT", "BONUS"})


class SymbolMaster:
    """Canonical symbol identity with ISIN-based lookup.

    Implements SymbolMasterProtocol.

    Loads symbol data from a JSON file and provides lookup by
    NSE symbol (current or historical) or ISIN. Handles corporate
    action adjustments for price data.
    """

    def __init__(
        self,
        master_file: Path | str = "config/instruments/symbol_master.json",
    ) -> None:
        self.master_file = Path(master_file)
        self._symbols: dict[str, Symbol] = {}  # keyed by ISIN
        self._nse_to_isin: dict[str, str] = {}  # current NSE symbol → ISIN
        self._historical_to_isin: dict[str, str] = {}  # old name → ISIN
        if self.master_file.exists():
            self._load()

    def _load(self) -> None:
        """Load symbol master from JSON."""
        data = json.loads(self.master_file.read_text())
        for entry in data:
            symbol = Symbol(
                nse_symbol=entry["nse_symbol"],
                isin=entry["isin"],
                name=entry["name"],
                sector=entry.get("sector", ""),
                listing_date=(
                    date.fromisoformat(entry["listing_date"])
                    if entry.get("listing_date")
                    else None
                ),
                delisting_date=(
                    date.fromisoformat(entry["delisting_date"])
                    if entry.get("delisting_date")
                    else None
                ),
                previous_symbols=tuple(
                    entry.get("previous_symbols", [])
                ),
            )
            self._symbols[symbol.isin] = symbol
            self._nse_to_isin[symbol.nse_symbol] = symbol.isin
            for prev in symbol.previous_symbols:
                self._historical_to_isin[prev] = symbol.isin

    def add_symbol(self, symbol: Symbol) -> None:
        """Register a symbol (for programmatic population)."""
        self._symbols[symbol.isin] = symbol
        self._nse_to_isin[symbol.nse_symbol] = symbol.isin
        for prev in symbol.previous_symbols:
            self._historical_to_isin[prev] = symbol.isin

    def save(self) -> None:
        """Persist symbol master to JSON."""
        self.master_file.parent.mkdir(parents=True, exist_ok=True)
        data = []
        for sym in sorted(
            self._symbols.values(), key=lambda s: s.nse_symbol
        ):
            entry: dict[str, Any] = {
                "nse_symbol": sym.nse_symbol,
                "isin": sym.isin,
                "name": sym.name,
                "sector": sym.sector,
            }
            if sym.listing_date:
                entry["listing_date"] = sym.listing_date.isoformat()
            if sym.delisting_date:
                entry["delisting_date"] = sym.delisting_date.isoformat()
            if sym.previous_symbols:
                entry["previous_symbols"] = list(sym.previous_symbols)
            data.append(entry)
        self.master_file.write_text(
            json.dumps(data, indent=2) + "\n"
        )

    # ── SymbolMasterProtocol ─────────────────────────────────────────────

    def lookup(
        self, symbol: str, as_of: date | None = None
    ) -> Symbol:
        """Resolve a symbol (current or historical) to canonical identity.

        Looks up by:
        1. Current NSE symbol
        2. Historical symbol name (previous_symbols)
        3. ISIN directly

        If as_of is provided, checks that the symbol was active on that
        date (i.e., listed and not yet delisted).

        Raises SymbolNotFoundError if no match.
        """
        isin = (
            self._nse_to_isin.get(symbol)
            or self._historical_to_isin.get(symbol)
        )
        if isin is None and symbol in self._symbols:
            isin = symbol  # Direct ISIN lookup

        if isin is None or isin not in self._symbols:
            msg = f"Symbol not found: {symbol}"
            raise SymbolNotFoundError(msg)

        sym = self._symbols[isin]

        if as_of is not None:
            if sym.listing_date and as_of < sym.listing_date:
                msg = (
                    f"{symbol} was not listed on {as_of} "
                    f"(listed {sym.listing_date})"
                )
                raise SymbolNotFoundError(msg)
            if sym.delisting_date and as_of > sym.delisting_date:
                msg = (
                    f"{symbol} was delisted on {sym.delisting_date}"
                )
                raise SymbolNotFoundError(msg)

        return sym

    def get_adjusted_prices(
        self,
        symbol: str,
        start: date,
        end: date,
        data_store: DataStoreProtocol | None = None,
        adjustment_dir: Path | str | None = None,
    ) -> pd.DataFrame:
        """Return backward-adjusted OHLCV for a symbol.

        Loads raw OHLCV from data_store and applies adjustment factors
        (from corporate actions like splits and bonuses).

        If no adjustment factors exist, returns unadjusted data.
        """

        sym = self.lookup(symbol)

        if data_store is None:
            msg = "data_store is required for get_adjusted_prices"
            raise ValueError(msg)

        raw = data_store.get_ohlcv(
            [sym.nse_symbol], start, end, adjusted=False
        )

        if adjustment_dir is None:
            # No adjustments — return raw
            return raw

        adj_dir = Path(adjustment_dir)
        factors = self._load_adjustment_factors(sym.isin, adj_dir)

        if factors is None or factors.empty:
            return raw

        return self._apply_adjustments(raw, factors)

    def get_adjustment_factors(
        self,
        symbol: str,
        adjustment_dir: Path | str | None = None,
    ) -> pd.DataFrame:
        """Return saved adjustment factors for a symbol.

        If no factor file exists, returns an empty DataFrame with columns
        ``date`` and ``factor``.
        """
        import pandas as pd

        sym = self.lookup(symbol)
        adj_dir = self._resolve_adjustment_dir(adjustment_dir)
        if adj_dir is None:
            return pd.DataFrame(columns=["date", "factor"])

        factors = self._load_adjustment_factors(sym.isin, adj_dir)
        if factors is None:
            return pd.DataFrame(columns=["date", "factor"])
        return factors

    def all_symbols(self, as_of: date | None = None) -> list[Symbol]:
        """All symbols, optionally filtered to those active on as_of."""
        if as_of is None:
            return list(self._symbols.values())

        active = []
        for sym in self._symbols.values():
            if sym.listing_date and as_of < sym.listing_date:
                continue
            if sym.delisting_date and as_of > sym.delisting_date:
                continue
            active.append(sym)
        return active

    # ── Corporate actions ────────────────────────────────────────────────

    def save_adjustment_factors(
        self,
        isin: str,
        factors: pd.DataFrame,
        adjustment_dir: Path | str,
    ) -> Path:
        """Save adjustment factors for a symbol.

        factors DataFrame must have columns: date, factor
        where factor is the cumulative adjustment multiplier.
        """
        adj_dir = Path(adjustment_dir)
        adj_dir.mkdir(parents=True, exist_ok=True)
        path = adj_dir / f"{isin}.parquet"
        prepared = self._prepare_factor_frame(factors)
        prepared.to_parquet(path, index=False)
        return path

    @staticmethod
    def build_adjustment_factors(
        actions: pd.DataFrame,
        trading_dates: pd.Series | list[date],
    ) -> pd.DataFrame:
        """Build backward adjustment factors from corporate action records.

        Supported action types:
        - ``SPLIT``
        - ``BONUS``

        The input DataFrame must contain:
        - ``ex_date``: effective date of the action
        - ``action_type``: split/bonus/etc
        - ``pre_event_shares``: number of shares before the action
        - ``post_event_shares``: number of shares after the action

        Unsupported actions raise ``UnsupportedCorporateActionError`` so the
        caller does not silently compute an invalid adjusted series.
        """
        import pandas as pd

        required = {
            "ex_date",
            "action_type",
            "pre_event_shares",
            "post_event_shares",
        }
        missing = sorted(required - set(actions.columns))
        if missing:
            msg = (
                "Corporate action records missing required columns: "
                + ", ".join(missing)
            )
            raise ValueError(msg)

        index = pd.to_datetime(pd.Series(trading_dates)).sort_values()
        index = index.drop_duplicates().reset_index(drop=True)
        if index.empty:
            return pd.DataFrame(columns=["date", "factor"])

        factor_series = pd.Series(1.0, index=index)

        normalized = actions.copy()
        normalized["ex_date"] = pd.to_datetime(normalized["ex_date"])
        normalized["action_type"] = (
            normalized["action_type"].astype(str).str.upper().str.strip()
        )
        normalized = normalized.sort_values("ex_date").reset_index(drop=True)

        for row in normalized.to_dict(orient="records"):
            action_type = str(row["action_type"])
            if action_type not in SUPPORTED_FACTOR_ACTIONS:
                msg = (
                    f"Unsupported corporate action type: {action_type}. "
                    "Only SPLIT and BONUS are currently supported for "
                    "automatic factor building."
                )
                raise UnsupportedCorporateActionError(msg)

            pre_event = float(row["pre_event_shares"])
            post_event = float(row["post_event_shares"])
            ex_date = pd.Timestamp(row["ex_date"])
            if pre_event <= 0 or post_event <= 0:
                msg = (
                    f"Corporate action ratios must be positive for "
                    f"{action_type} on {ex_date.date()}"
                )
                raise ValueError(msg)

            ratio = pre_event / post_event
            factor_series.loc[factor_series.index < ex_date] *= ratio

        return pd.DataFrame(
            {"date": factor_series.index, "factor": factor_series.to_numpy()}
        )

    def _load_adjustment_factors(
        self, isin: str, adjustment_dir: Path
    ) -> pd.DataFrame | None:
        """Load adjustment factors for a symbol."""
        import pandas as pd

        path = adjustment_dir / f"{isin}.parquet"
        if not path.exists():
            return None
        return self._prepare_factor_frame(pd.read_parquet(path))

    @staticmethod
    def _apply_adjustments(
        ohlcv: pd.DataFrame,
        factors: pd.DataFrame,
    ) -> pd.DataFrame:
        """Apply backward adjustment factors to OHLCV data.

        The adjustment factor at each date is a cumulative multiplier.
        Prices before a corporate action are multiplied by the factor.
        """
        import pandas as pd

        df = ohlcv.copy()

        # Ensure date columns are comparable
        df["date"] = pd.to_datetime(df["date"])
        factors = factors.copy()
        factors["date"] = pd.to_datetime(factors["date"])

        # Merge sparse or dense factor history into the requested date range.
        df = df.sort_values("date").reset_index(drop=True)
        factors = factors.sort_values("date").drop_duplicates(
            subset=["date"], keep="last"
        )
        df = df.merge(factors[["date", "factor"]], on="date", how="left")
        df["factor"] = df["factor"].ffill().bfill().fillna(1.0)

        # Apply to price columns
        for col in ["open", "high", "low", "close"]:
            df[col] = df[col] * df["factor"]

        # Volume inverse-adjusted (more shares after split)
        df["volume"] = (df["volume"] / df["factor"]).astype(int)

        # Set adjusted_close
        base_close = (
            df["adjusted_close"] if "adjusted_close" in df.columns else df["close"]
        )
        df["adjusted_close"] = base_close * df["factor"]

        df = df.drop(columns=["factor"])
        return df

    @staticmethod
    def _prepare_factor_frame(factors: pd.DataFrame) -> pd.DataFrame:
        """Validate and normalize an adjustment-factor DataFrame."""
        import pandas as pd

        required = {"date", "factor"}
        missing = sorted(required - set(factors.columns))
        if missing:
            msg = (
                "Adjustment factors missing required columns: "
                + ", ".join(missing)
            )
            raise ValueError(msg)

        prepared = factors.copy()
        prepared["date"] = pd.to_datetime(prepared["date"])
        prepared["factor"] = prepared["factor"].astype(float)
        if (prepared["factor"] <= 0).any():
            msg = "Adjustment factors must be strictly positive"
            raise ValueError(msg)

        return prepared.sort_values("date").drop_duplicates(
            subset=["date"], keep="last"
        )

    @staticmethod
    def _resolve_adjustment_dir(
        adjustment_dir: Path | str | None,
    ) -> Path | None:
        """Normalize adjustment directory input.

        ``None`` means no factor store is configured.
        """
        if adjustment_dir is None:
            return None
        return Path(adjustment_dir)
