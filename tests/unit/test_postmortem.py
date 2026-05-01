# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for postmortem registry — CRUD, search, filtering."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from light.core.errors import DataNotFoundError
from light.research.postmortem import PostmortemRegistry

if TYPE_CHECKING:
    from pathlib import Path


def _sample_trades(**overrides: Any) -> list[dict[str, Any]]:
    """Return a minimal trade list, with optional overrides on the first entry."""
    base: dict[str, Any] = {"symbol": "RELIANCE", "side": "BUY", "pnl": -5000}
    base.update(overrides)
    return [base]


@pytest.fixture()
def registry(tmp_path: Path) -> PostmortemRegistry:
    """Create a fresh postmortem registry in a temp directory."""
    return PostmortemRegistry(tmp_path / "registry")


# ── Create ───────────────────────────────────────────────────────────────


class TestCreatePostmortem:
    def test_create_assigns_id(self, registry: PostmortemRegistry) -> None:
        pm_id = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Momentum crash",
            summary="Lost money during budget week",
            trades=_sample_trades(),
        )
        assert pm_id == "PM-000001"

    def test_create_validates_strategy_id(self, registry: PostmortemRegistry) -> None:
        with pytest.raises(ValueError, match="must start with 'STR-'"):
            registry.create_postmortem(
                strategy_id="INVALID-001",
                title="Bad id",
                summary="Should fail",
                trades=_sample_trades(),
            )

    def test_create_persists_all_fields(self, registry: PostmortemRegistry) -> None:
        pm_id = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Budget crash",
            summary="Momentum failed during budget week",
            trades=_sample_trades(),
            lessons_learned=["Don't hold through budget"],
            metrics={"max_drawdown": -0.05, "sharpe": -1.2},
            tags=["momentum", "event-risk"],
        )
        data = registry.get_postmortem(pm_id)
        assert data["strategy_id"] == "STR-000001"
        assert data["title"] == "Budget crash"
        assert data["summary"] == "Momentum failed during budget week"
        assert data["trades"] == [{"symbol": "RELIANCE", "side": "BUY", "pnl": -5000}]
        assert data["lessons_learned"] == ["Don't hold through budget"]
        assert data["metrics"] == {"max_drawdown": -0.05, "sharpe": -1.2}
        assert data["tags"] == ["momentum", "event-risk"]
        assert "created_at" in data

    def test_create_defaults_optional_fields(self, registry: PostmortemRegistry) -> None:
        pm_id = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Minimal",
            summary="No extras",
            trades=_sample_trades(),
        )
        data = registry.get_postmortem(pm_id)
        assert data["lessons_learned"] == []
        assert data["metrics"] == {}
        assert data["tags"] == []


# ── Read ─────────────────────────────────────────────────────────────────


class TestGetPostmortem:
    def test_get_returns_data(self, registry: PostmortemRegistry) -> None:
        pm_id = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Test PM",
            summary="A test postmortem",
            trades=_sample_trades(),
        )
        data = registry.get_postmortem(pm_id)
        assert data["postmortem_id"] == pm_id

    def test_get_not_found_raises(self, registry: PostmortemRegistry) -> None:
        with pytest.raises(DataNotFoundError, match="PM-999999"):
            registry.get_postmortem("PM-999999")


# ── List ─────────────────────────────────────────────────────────────────


class TestListPostmortems:
    def test_list_all(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="PM1",
            summary="First",
            trades=_sample_trades(),
        )
        registry.create_postmortem(
            strategy_id="STR-000002",
            title="PM2",
            summary="Second",
            trades=_sample_trades(),
        )
        assert len(registry.list_postmortems()) == 2

    def test_list_filtered_by_strategy(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="PM1",
            summary="First",
            trades=_sample_trades(),
        )
        registry.create_postmortem(
            strategy_id="STR-000002",
            title="PM2",
            summary="Second",
            trades=_sample_trades(),
        )
        results = registry.list_postmortems(strategy_id="STR-000001")
        assert len(results) == 1
        assert results[0]["strategy_id"] == "STR-000001"

    def test_list_empty_registry(self, registry: PostmortemRegistry) -> None:
        assert registry.list_postmortems() == []


# ── Add lesson ───────────────────────────────────────────────────────────


class TestAddLesson:
    def test_add_lesson_appends(self, registry: PostmortemRegistry) -> None:
        pm_id = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Lesson test",
            summary="Testing lesson addition",
            trades=_sample_trades(),
            lessons_learned=["First lesson"],
        )
        data = registry.add_lesson(pm_id, "Second lesson")
        assert data["lessons_learned"] == ["First lesson", "Second lesson"]

        # Verify persisted
        reloaded = registry.get_postmortem(pm_id)
        assert reloaded["lessons_learned"] == ["First lesson", "Second lesson"]

    def test_add_lesson_not_found_raises(self, registry: PostmortemRegistry) -> None:
        with pytest.raises(DataNotFoundError, match="PM-999999"):
            registry.add_lesson("PM-999999", "Ghost lesson")


# ── Search ───────────────────────────────────────────────────────────────


class TestSearch:
    def test_search_by_title(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="Momentum crash during budget week",
            summary="Lost money",
            trades=_sample_trades(),
        )
        registry.create_postmortem(
            strategy_id="STR-000002",
            title="Mean reversion spike",
            summary="Unexpected spike",
            trades=_sample_trades(),
        )
        results = registry.search("momentum")
        assert len(results) == 1
        assert results[0]["title"] == "Momentum crash during budget week"

    def test_search_by_summary(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="Some title",
            summary="Drawdown exceeded limit during RBI policy announcement",
            trades=_sample_trades(),
        )
        results = registry.search("rbi policy")
        assert len(results) == 1

    def test_search_case_insensitive(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="BUDGET CRASH",
            summary="Details",
            trades=_sample_trades(),
        )
        assert len(registry.search("budget crash")) == 1
        assert len(registry.search("BUDGET CRASH")) == 1
        assert len(registry.search("Budget Crash")) == 1

    def test_search_no_results(self, registry: PostmortemRegistry) -> None:
        registry.create_postmortem(
            strategy_id="STR-000001",
            title="Some title",
            summary="Some summary",
            trades=_sample_trades(),
        )
        assert registry.search("nonexistent query xyz") == []


# ── ID generation ────────────────────────────────────────────────────────


class TestIdGeneration:
    def test_auto_increment(self, registry: PostmortemRegistry) -> None:
        id1 = registry.create_postmortem(
            strategy_id="STR-000001",
            title="First",
            summary="First PM",
            trades=_sample_trades(),
        )
        id2 = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Second",
            summary="Second PM",
            trades=_sample_trades(),
        )
        id3 = registry.create_postmortem(
            strategy_id="STR-000001",
            title="Third",
            summary="Third PM",
            trades=_sample_trades(),
        )
        assert id1 == "PM-000001"
        assert id2 == "PM-000002"
        assert id3 == "PM-000003"
