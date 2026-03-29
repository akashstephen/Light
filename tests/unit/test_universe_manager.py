"""Tests for UniverseManager (M-03)."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pytest

from light.core.errors import DataNotFoundError
from light.data.universe_manager import UniverseManager

if TYPE_CHECKING:
    from pathlib import Path

# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def um(tmp_path: Path) -> UniverseManager:
    """UniverseManager with temporary data directory."""
    return UniverseManager(tmp_path)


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
