# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for SymbolMaster (M-02)."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from light.core.errors import (
    SymbolNotFoundError,
    UnsupportedCorporateActionError,
)
from light.core.types import Symbol
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from pathlib import Path

# ── Fixtures ─────────────────────────────────────────────────────────────────


def _make_master_json(path: Path, entries: list[dict]) -> Path:  # type: ignore[type-arg]
    """Write a symbol master JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2) + "\n")
    return path


SAMPLE_SYMBOLS = [
    {
        "nse_symbol": "RELIANCE",
        "isin": "INE002A01018",
        "name": "Reliance Industries Limited",
        "sector": "Energy",
        "listing_date": "2000-01-01",
    },
    {
        "nse_symbol": "INFY",
        "isin": "INE009A01021",
        "name": "Infosys Limited",
        "sector": "IT",
        "listing_date": "1993-06-01",
    },
    {
        "nse_symbol": "HDFCBANK",
        "isin": "INE040A01034",
        "name": "HDFC Bank Limited",
        "sector": "Banking",
        "listing_date": "1998-01-01",
        "previous_symbols": ["HDFC"],
    },
    {
        "nse_symbol": "OLDSTOCK",
        "isin": "INE999Z01010",
        "name": "Old Delisted Company",
        "sector": "Manufacturing",
        "listing_date": "1995-01-01",
        "delisting_date": "2020-06-15",
    },
]


@pytest.fixture()
def master(tmp_path: Path) -> SymbolMaster:
    """SymbolMaster loaded with sample data."""
    master_file = tmp_path / "symbol_master.json"
    _make_master_json(master_file, SAMPLE_SYMBOLS)
    return SymbolMaster(master_file)


# ── Lookup Tests ─────────────────────────────────────────────────────────────


class TestLookup:
    def test_lookup_by_nse_symbol(self, master: SymbolMaster) -> None:
        sym = master.lookup("RELIANCE")
        assert sym.isin == "INE002A01018"
        assert sym.name == "Reliance Industries Limited"

    def test_lookup_by_historical_name(
        self, master: SymbolMaster
    ) -> None:
        sym = master.lookup("HDFC")
        assert sym.nse_symbol == "HDFCBANK"
        assert sym.isin == "INE040A01034"

    def test_lookup_by_isin(self, master: SymbolMaster) -> None:
        sym = master.lookup("INE009A01021")
        assert sym.nse_symbol == "INFY"

    def test_lookup_not_found(self, master: SymbolMaster) -> None:
        with pytest.raises(SymbolNotFoundError):
            master.lookup("NONEXISTENT")

    def test_lookup_as_of_before_listing(
        self, master: SymbolMaster
    ) -> None:
        with pytest.raises(SymbolNotFoundError, match="not listed"):
            master.lookup("RELIANCE", as_of=date(1999, 1, 1))

    def test_lookup_as_of_after_delisting(
        self, master: SymbolMaster
    ) -> None:
        with pytest.raises(SymbolNotFoundError, match="delisted"):
            master.lookup("OLDSTOCK", as_of=date(2021, 1, 1))

    def test_lookup_as_of_while_active(
        self, master: SymbolMaster
    ) -> None:
        sym = master.lookup("OLDSTOCK", as_of=date(2015, 1, 1))
        assert sym.isin == "INE999Z01010"

    def test_returns_symbol_dataclass(
        self, master: SymbolMaster
    ) -> None:
        sym = master.lookup("RELIANCE")
        assert isinstance(sym, Symbol)
        assert sym.sector == "Energy"


# ── All Symbols ──────────────────────────────────────────────────────────────


class TestAllSymbols:
    def test_returns_all(self, master: SymbolMaster) -> None:
        syms = master.all_symbols()
        assert len(syms) == 4

    def test_filtered_by_date_excludes_delisted(
        self, master: SymbolMaster
    ) -> None:
        syms = master.all_symbols(as_of=date(2025, 1, 1))
        names = [s.nse_symbol for s in syms]
        assert "OLDSTOCK" not in names
        assert "RELIANCE" in names

    def test_filtered_by_date_excludes_not_yet_listed(
        self, master: SymbolMaster
    ) -> None:
        syms = master.all_symbols(as_of=date(1990, 1, 1))
        assert len(syms) == 0


# ── Add & Save ───────────────────────────────────────────────────────────────


class TestAddAndSave:
    def test_add_symbol(self, tmp_path: Path) -> None:
        master = SymbolMaster(tmp_path / "empty.json")
        sym = Symbol(
            nse_symbol="TCS",
            isin="INE467B01029",
            name="Tata Consultancy Services",
            sector="IT",
        )
        master.add_symbol(sym)
        result = master.lookup("TCS")
        assert result.isin == "INE467B01029"

    def test_save_and_reload(self, tmp_path: Path) -> None:
        master_file = tmp_path / "master.json"
        master = SymbolMaster(master_file)
        master.add_symbol(
            Symbol(
                nse_symbol="WIPRO",
                isin="INE075A01022",
                name="Wipro Limited",
                sector="IT",
                listing_date=date(2000, 1, 1),
            )
        )
        master.save()

        # Reload
        master2 = SymbolMaster(master_file)
        sym = master2.lookup("WIPRO")
        assert sym.isin == "INE075A01022"
        assert sym.listing_date == date(2000, 1, 1)

    def test_save_with_previous_symbols(
        self, tmp_path: Path
    ) -> None:
        master_file = tmp_path / "master.json"
        master = SymbolMaster(master_file)
        master.add_symbol(
            Symbol(
                nse_symbol="HDFCBANK",
                isin="INE040A01034",
                name="HDFC Bank",
                previous_symbols=("HDFC",),
            )
        )
        master.save()

        data = json.loads(master_file.read_text())
        assert data[0]["previous_symbols"] == ["HDFC"]


# ── Adjustment Factors ───────────────────────────────────────────────────────


class TestAdjustments:
    def test_save_and_load_factors(
        self, master: SymbolMaster, tmp_path: Path
    ) -> None:
        adj_dir = tmp_path / "adjustments"
        factors = pd.DataFrame(
            {
                "date": [date(2024, 6, 1), date(2024, 6, 2)],
                "factor": [0.5, 1.0],
            }
        )
        path = master.save_adjustment_factors(
            "INE002A01018", factors, adj_dir
        )
        assert path.exists()

        loaded = pd.read_parquet(path)
        assert len(loaded) == 2

    def test_apply_adjustments_splits_prices(
        self, master: SymbolMaster
    ) -> None:
        ohlcv = pd.DataFrame(
            {
                "symbol": ["RELIANCE"] * 3,
                "date": pd.to_datetime(
                    [
                        date(2024, 5, 30),
                        date(2024, 5, 31),
                        date(2024, 6, 1),
                    ]
                ),
                "open": [2000.0, 2020.0, 1010.0],
                "high": [2050.0, 2060.0, 1030.0],
                "low": [1980.0, 2000.0, 990.0],
                "close": [2010.0, 2040.0, 1020.0],
                "volume": [1_000_000, 1_100_000, 2_200_000],
                "adjusted_close": [2010.0, 2040.0, 1020.0],
            }
        )

        # 2:1 split on June 1 — pre-split prices halved
        factors = pd.DataFrame(
            {
                "date": pd.to_datetime(
                    [
                        date(2024, 5, 30),
                        date(2024, 5, 31),
                        date(2024, 6, 1),
                    ]
                ),
                "factor": [0.5, 0.5, 1.0],
            }
        )

        result = SymbolMaster._apply_adjustments(ohlcv, factors)

        # Pre-split prices should be halved
        assert result.iloc[0]["close"] == pytest.approx(1005.0)
        assert result.iloc[1]["close"] == pytest.approx(1020.0)
        # Post-split price unchanged (factor = 1.0)
        assert result.iloc[2]["close"] == pytest.approx(1020.0)

        # Volume inverse-adjusted (doubled for pre-split)
        assert result.iloc[0]["volume"] == 2_000_000
        assert result.iloc[2]["volume"] == 2_200_000

    def test_no_adjustment_file_returns_raw(
        self, master: SymbolMaster, tmp_path: Path
    ) -> None:
        """When no adjustment factors exist, returns unadjusted data."""
        from light.data.store import DataStore

        # Create data store with sample data
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)

        import pyarrow as pa
        import pyarrow.parquet as pq

        records = pd.DataFrame(
            {
                "symbol": ["RELIANCE"] * 3,
                "date": pd.to_datetime(
                    [
                        date(2025, 1, 1),
                        date(2025, 1, 2),
                        date(2025, 1, 3),
                    ]
                ),
                "open": [2500.0, 2510.0, 2520.0],
                "high": [2520.0, 2530.0, 2540.0],
                "low": [2490.0, 2500.0, 2510.0],
                "close": [2510.0, 2520.0, 2530.0],
                "volume": [1_000_000, 1_100_000, 1_200_000],
                "adjusted_close": [2510.0, 2520.0, 2530.0],
            }
        )
        pq.write_table(
            pa.Table.from_pandas(records),
            ohlcv_dir / "2025.parquet",
        )

        store = DataStore(tmp_path / "clean")
        adj_dir = tmp_path / "empty_adj"
        adj_dir.mkdir()

        result = master.get_adjusted_prices(
            "RELIANCE",
            date(2025, 1, 1),
            date(2025, 1, 3),
            data_store=store,
            adjustment_dir=adj_dir,
        )
        store.close()

        # Should return raw data unmodified
        assert result.iloc[0]["close"] == pytest.approx(2510.0)

    def test_build_adjustment_factors_supports_split_and_bonus(
        self,
    ) -> None:
        factors = SymbolMaster.build_adjustment_factors(
            pd.DataFrame(
                {
                    "ex_date": [date(2024, 6, 1), date(2024, 8, 1)],
                    "action_type": ["SPLIT", "BONUS"],
                    "pre_event_shares": [1.0, 1.0],
                    "post_event_shares": [2.0, 2.0],
                }
            ),
            trading_dates=[
                date(2024, 5, 30),
                date(2024, 5, 31),
                date(2024, 6, 1),
                date(2024, 8, 1),
            ],
        )

        assert factors["factor"].tolist() == pytest.approx(
            [0.25, 0.25, 0.5, 1.0]
        )

    def test_build_adjustment_factors_rejects_unsupported_actions(
        self,
    ) -> None:
        with pytest.raises(
            UnsupportedCorporateActionError,
            match="DIVIDEND",
        ):
            SymbolMaster.build_adjustment_factors(
                pd.DataFrame(
                    {
                        "ex_date": [date(2024, 6, 1)],
                        "action_type": ["DIVIDEND"],
                        "pre_event_shares": [1.0],
                        "post_event_shares": [1.0],
                    }
                ),
                trading_dates=[date(2024, 5, 31), date(2024, 6, 1)],
            )
