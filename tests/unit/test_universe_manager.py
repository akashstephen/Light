# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for UniverseManager (M-03)."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from light.core.errors import DataNotFoundError
from light.data.symbol_master import SymbolMaster
from light.data.universe_manager import UniverseManager

if TYPE_CHECKING:
    from pathlib import Path

# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def um(tmp_path: Path) -> UniverseManager:
    """UniverseManager with temporary data directory."""
    return UniverseManager(tmp_path)


@pytest.fixture()
def master(tmp_path: Path) -> SymbolMaster:
    """SymbolMaster with historical-name continuity for universe tests."""
    master_file = tmp_path / "symbol_master.json"
    master_file.write_text(
        json.dumps(
            [
                {
                    "nse_symbol": "RELIANCE",
                    "isin": "INE002A01018",
                    "name": "Reliance Industries Limited",
                    "listing_date": "2000-01-01",
                },
                {
                    "nse_symbol": "INFY",
                    "isin": "INE009A01021",
                    "name": "Infosys Limited",
                    "listing_date": "1993-06-01",
                },
                {
                    "nse_symbol": "HDFCBANK",
                    "isin": "INE040A01034",
                    "name": "HDFC Bank Limited",
                    "listing_date": "1998-01-01",
                    "previous_symbols": ["HDFC"],
                },
                {
                    "nse_symbol": "WIPRO",
                    "isin": "INE075A01022",
                    "name": "Wipro Limited",
                    "listing_date": "2000-01-01",
                },
            ],
            indent=2,
        )
        + "\n"
    )
    return SymbolMaster(master_file)


@pytest.fixture()
def um_with_master(tmp_path: Path, master: SymbolMaster) -> UniverseManager:
    """UniverseManager wired to a SymbolMaster for ISIN-backed PIT history."""
    return UniverseManager(tmp_path, symbol_master=master)


def _setup_nifty50(um: UniverseManager) -> None:
    """Bootstrap a small Nifty 50 universe for testing."""
    initial = ["RELIANCE", "INFY", "TCS", "HDFC", "ICICIBANK"]
    um.set_initial_members("nifty50", initial, date(2020, 1, 1))

    # HDFC removed, HDFCBANK added (merger) on 2023-07-01
    um.add_change("nifty50", date(2023, 7, 1), "HDFC", "REMOVE")
    um.add_change("nifty50", date(2023, 7, 1), "HDFCBANK", "ADD")

    # WIPRO added on 2024-03-01
    um.add_change("nifty50", date(2024, 3, 1), "WIPRO", "ADD")


# ── get_members Tests ────────────────────────────────────────────────────────


class TestGetMembers:
    def test_initial_members(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2020, 6, 15))
        assert set(members) == {
            "RELIANCE",
            "INFY",
            "TCS",
            "HDFC",
            "ICICIBANK",
        }

    def test_after_removal(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2023, 7, 15))
        assert "HDFC" not in members
        assert "HDFCBANK" in members

    def test_after_addition(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2024, 6, 1))
        assert "WIPRO" in members

    def test_before_addition(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2024, 2, 28))
        assert "WIPRO" not in members

    def test_point_in_time_no_survivorship_bias(
        self, um: UniverseManager
    ) -> None:
        """Delisted stocks appear in historical membership."""
        _setup_nifty50(um)
        # HDFC should appear in 2022 even though removed in 2023
        members_2022 = um.get_members("nifty50", date(2022, 12, 31))
        assert "HDFC" in members_2022

    def test_returns_sorted(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2020, 6, 15))
        assert members == sorted(members)

    def test_unknown_index_raises(self, um: UniverseManager) -> None:
        with pytest.raises(DataNotFoundError):
            um.get_members("nonexistent_index", date(2024, 1, 1))

    def test_empty_before_initial_date(
        self, um: UniverseManager
    ) -> None:
        _setup_nifty50(um)
        members = um.get_members("nifty50", date(2019, 12, 31))
        assert members == []


# ── is_member Tests ──────────────────────────────────────────────────────────


class TestIsMember:
    def test_member_true(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        assert um.is_member("RELIANCE", "nifty50", date(2024, 1, 1))

    def test_member_false(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        assert not um.is_member("WIPRO", "nifty50", date(2023, 1, 1))

    def test_removed_member(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        assert not um.is_member("HDFC", "nifty50", date(2024, 1, 1))


# ── get_changes Tests ────────────────────────────────────────────────────────


class TestGetChanges:
    def test_returns_changes_in_range(
        self, um: UniverseManager
    ) -> None:
        _setup_nifty50(um)
        changes = um.get_changes(
            "nifty50", date(2023, 1, 1), date(2023, 12, 31)
        )
        assert len(changes) == 2  # HDFC removed, HDFCBANK added
        symbols = set(changes["symbol"])
        assert symbols == {"HDFC", "HDFCBANK"}

    def test_no_changes_in_range(
        self, um: UniverseManager
    ) -> None:
        _setup_nifty50(um)
        changes = um.get_changes(
            "nifty50", date(2021, 1, 1), date(2021, 12, 31)
        )
        assert len(changes) == 0


# ── available_indices Tests ──────────────────────────────────────────────────


class TestAvailableIndices:
    def test_lists_indices(self, um: UniverseManager) -> None:
        _setup_nifty50(um)
        um.set_initial_members(
            "nifty200", ["A", "B"], date(2020, 1, 1)
        )
        indices = um.available_indices()
        assert set(indices) == {"nifty50", "nifty200"}

    def test_empty_when_no_data(self, um: UniverseManager) -> None:
        assert um.available_indices() == []


# ── load_membership_csv Tests ────────────────────────────────────────────────


class TestLoadCSV:
    def test_load_from_csv(
        self, um: UniverseManager, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "changes.csv"
        csv_path.write_text(
            "date,symbol,action\n"
            "2020-01-01,RELIANCE,ADD\n"
            "2020-01-01,INFY,ADD\n"
            "2021-06-01,RELIANCE,REMOVE\n"
        )
        count = um.load_membership_csv("test_index", csv_path)
        assert count == 3

        members = um.get_members("test_index", date(2020, 6, 1))
        assert set(members) == {"RELIANCE", "INFY"}

        members_after = um.get_members("test_index", date(2022, 1, 1))
        assert "RELIANCE" not in members_after

    def test_csv_missing_columns_raises(
        self, um: UniverseManager, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "bad.csv"
        csv_path.write_text("name,value\nA,1\n")
        with pytest.raises(ValueError, match="columns"):
            um.load_membership_csv("test", csv_path)


class TestSnapshotHistory:
    def test_snapshot_loader_preserves_pit_symbols(
        self, um_with_master: UniverseManager
    ) -> None:
        snapshots = pd.DataFrame(
            {
                "date": [
                    date(2023, 6, 30),
                    date(2023, 6, 30),
                    date(2023, 7, 1),
                    date(2023, 7, 1),
                    date(2024, 3, 1),
                    date(2024, 3, 1),
                    date(2024, 3, 1),
                ],
                "symbol": [
                    "RELIANCE",
                    "HDFC",
                    "RELIANCE",
                    "HDFCBANK",
                    "RELIANCE",
                    "HDFCBANK",
                    "WIPRO",
                ],
            }
        )

        count = um_with_master.load_membership_snapshots(
            "nifty50", snapshots
        )
        assert count == 7

        members_before = um_with_master.get_members(
            "nifty50", date(2023, 6, 30)
        )
        assert "HDFC" in members_before
        assert "HDFCBANK" not in members_before

        members_after = um_with_master.get_members(
            "nifty50", date(2023, 7, 1)
        )
        assert "HDFC" not in members_after
        assert "HDFCBANK" in members_after
        assert um_with_master.is_member(
            "INE040A01034", "nifty50", date(2023, 7, 1)
        )

        records_before = um_with_master.get_member_records(
            "nifty50", date(2023, 6, 30)
        )
        hdfc_before = records_before.loc[
            records_before["symbol"] == "HDFC"
        ].iloc[0]
        assert hdfc_before["isin"] == "INE040A01034"

        records_after = um_with_master.get_member_records(
            "nifty50", date(2024, 3, 1)
        )
        assert set(records_after["symbol"]) == {
            "RELIANCE",
            "HDFCBANK",
            "WIPRO",
        }

    def test_snapshot_history_changes_ignore_identity_rename(
        self, um_with_master: UniverseManager
    ) -> None:
        snapshots = pd.DataFrame(
            {
                "date": [
                    date(2023, 6, 30),
                    date(2023, 6, 30),
                    date(2023, 7, 1),
                    date(2023, 7, 1),
                ],
                "symbol": [
                    "RELIANCE",
                    "HDFC",
                    "RELIANCE",
                    "HDFCBANK",
                ],
            }
        )
        um_with_master.load_membership_snapshots("nifty50", snapshots)

        changes = um_with_master.get_changes(
            "nifty50", date(2023, 7, 1), date(2023, 7, 31)
        )
        assert changes.empty

    def test_history_changes_prefer_canonical_history_over_legacy_log(
        self, um_with_master: UniverseManager, tmp_path: Path
    ) -> None:
        snapshots = pd.DataFrame(
            {
                "date": [date(2023, 6, 30), date(2023, 6, 30)],
                "symbol": ["RELIANCE", "HDFC"],
            }
        )
        um_with_master.load_membership_snapshots("nifty50", snapshots)

        stale_changes_csv = tmp_path / "stale_changes.csv"
        stale_changes_csv.write_text(
            "date,symbol,action\n"
            "2023-07-01,INFY,ADD\n"
        )
        um_with_master.load_membership_csv("nifty50", stale_changes_csv)

        changes = um_with_master.get_changes(
            "nifty50", date(2023, 7, 1), date(2023, 7, 31)
        )
        assert changes.empty

    def test_snapshot_loader_rejects_duplicate_identity(
        self, um_with_master: UniverseManager
    ) -> None:
        snapshots = pd.DataFrame(
            {
                "date": [date(2023, 7, 1), date(2023, 7, 1)],
                "symbol": ["HDFC", "HDFCBANK"],
            }
        )

        with pytest.raises(ValueError, match="Duplicate membership identity"):
            um_with_master.load_membership_snapshots("nifty50", snapshots)

    def test_load_snapshot_csv(
        self, um_with_master: UniverseManager, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "snapshots.csv"
        csv_path.write_text(
            "date,symbol\n"
            "2020-01-01,RELIANCE\n"
            "2020-01-01,INFY\n"
            "2021-01-01,INFY\n"
        )

        count = um_with_master.load_snapshot_csv("snapshot_index", csv_path)
        assert count == 3
        assert um_with_master.available_indices() == ["snapshot_index"]
        assert set(
            um_with_master.get_members(
                "snapshot_index", date(2020, 6, 1)
            )
        ) == {"RELIANCE", "INFY"}
        assert um_with_master.get_members(
            "snapshot_index", date(2021, 6, 1)
        ) == ["INFY"]


# ── add_change Tests ─────────────────────────────────────────────────────────


class TestAddChange:
    def test_invalid_action_raises(
        self, um: UniverseManager
    ) -> None:
        with pytest.raises(ValueError, match="ADD or REMOVE"):
            um.add_change("nifty50", date(2024, 1, 1), "X", "INVALID")

    def test_add_to_new_index(self, um: UniverseManager) -> None:
        um.add_change(
            "new_index", date(2024, 1, 1), "RELIANCE", "ADD"
        )
        members = um.get_members("new_index", date(2024, 1, 1))
        assert members == ["RELIANCE"]
