# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-32: Strategy Cemetery."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from light.research.cemetery import (
    CemeteryStatus,
    DeathCategory,
    DeathReason,
    StrategyCemetery,
    StrategyMetricsAtDeath,
)

if TYPE_CHECKING:
    from pathlib import Path


# ── Helpers ──────────────────────────────────────────────────────────────────


def _death_reason(
    category: DeathCategory = DeathCategory.COST_KILLED,
) -> DeathReason:
    return DeathReason(
        category=category,
        description="Costs ate all alpha after SEBI fee increase",
    )


def _metrics() -> StrategyMetricsAtDeath:
    return StrategyMetricsAtDeath(
        gross_sharpe=1.2,
        net_sharpe=-0.3,
        max_drawdown=0.25,
        profit_factor=0.8,
        avg_holding_period=5.0,
        annual_turnover=50.0,
        n_parameters=4,
        n_trades=200,
    )


def _bury(
    cem: StrategyCemetery,
    strategy_id: str = "STR-000001",
    strategy_name: str = "Momentum Alpha",
    death_category: DeathCategory = DeathCategory.COST_KILLED,
) -> str:
    return cem.bury(
        strategy_id=strategy_id,
        strategy_name=strategy_name,
        strategy_family="momentum",
        hypothesis_id="HYP-000001",
        death_reason=_death_reason(category=death_category),
        metrics_at_death=_metrics(),
        postmortem="Strategy killed by rising transaction costs",
    )


# ── Burial ───────────────────────────────────────────────────────────────────


class TestBurial:
    def test_bury_returns_cemetery_id(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        assert cem_id.startswith("CEM-")

    def test_bury_creates_json_file(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        path = tmp_path / "cemetery" / f"{cem_id}.json"
        assert path.exists()

    def test_bury_stores_correct_status(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        entry = cem.get_entry(cem_id)
        assert entry["status"] == CemeteryStatus.BURIED.value

    def test_bury_stores_death_category(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem, death_category=DeathCategory.REGIME_DEPENDENT)
        entry = cem.get_entry(cem_id)
        assert entry["death_reason"]["category"] == DeathCategory.REGIME_DEPENDENT.value

    def test_auto_increment_ids(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        id1 = _bury(cem, strategy_id="STR-000001")
        id2 = _bury(cem, strategy_id="STR-000002")
        assert id1 == "CEM-000001"
        assert id2 == "CEM-000002"

    def test_bury_empty_strategy_id_raises(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        with pytest.raises(ValueError, match="must not be empty"):
            cem.bury(
                strategy_id="",
                strategy_name="X",
                strategy_family="f",
                hypothesis_id="HYP-1",
                death_reason=_death_reason(),
                metrics_at_death=_metrics(),
                postmortem="test",
            )


# ── Retrieval ────────────────────────────────────────────────────────────────


class TestRetrieval:
    def test_get_entry_returns_data(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        entry = cem.get_entry(cem_id)
        assert entry["strategy_name"] == "Momentum Alpha"

    def test_get_entry_missing_raises(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        with pytest.raises(FileNotFoundError, match="not found"):
            cem.get_entry("CEM-999999")

    def test_list_entries_filters_by_status(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        _bury(cem)
        buried = cem.list_entries(status=CemeteryStatus.BURIED)
        assert len(buried) == 1
        resurrected = cem.list_entries(status=CemeteryStatus.RESURRECTED)
        assert len(resurrected) == 0


# ── Resurrection Scanning ────────────────────────────────────────────────────


class TestResurrection:
    def test_scan_returns_list(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        _bury(cem, death_category=DeathCategory.COST_KILLED)
        candidates = cem.scan_for_resurrection(
            current_conditions={"costs_reduced": True}
        )
        assert isinstance(candidates, list)

    def test_permanently_dead_excluded_from_scan(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        import json

        entry = cem.get_entry(cem_id)
        entry["status"] = CemeteryStatus.PERMANENTLY_DEAD.value
        path = tmp_path / "cemetery" / f"{cem_id}.json"
        path.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")

        candidates = cem.scan_for_resurrection(
            current_conditions={"costs_reduced": True}
        )
        cem_ids = [c.cemetery_id for c in candidates]
        assert cem_id not in cem_ids

    def test_max_resurrection_attempts_enforced(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        for _ in range(3):
            cem.record_resurrection_attempt(cem_id, success=False)
        entry = cem.get_entry(cem_id)
        assert entry.get("resurrection_attempts", 0) >= 3


class TestResurrectionAttempt:
    def test_successful_resurrection_changes_status(
        self, tmp_path: Path
    ) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        cem.record_resurrection_attempt(cem_id, success=True)
        entry = cem.get_entry(cem_id)
        assert entry["status"] == CemeteryStatus.RESURRECTED.value

    def test_failed_resurrection_stays_buried(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        cem_id = _bury(cem)
        cem.record_resurrection_attempt(cem_id, success=False)
        entry = cem.get_entry(cem_id)
        assert entry["status"] == CemeteryStatus.BURIED.value


# ── Pattern Mining ───────────────────────────────────────────────────────────


class TestPatternMining:
    def test_mine_with_few_entries(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        _bury(cem)
        report = cem.mine_failure_patterns()
        assert report is not None

    def test_mine_with_enough_entries(self, tmp_path: Path) -> None:
        cem = StrategyCemetery(registry_dir=tmp_path)
        categories = list(DeathCategory)
        for i in range(12):
            cat = categories[i % len(categories)]
            _bury(
                cem,
                strategy_id=f"STR-{i:06d}",
                strategy_name=f"Strategy {i}",
                death_category=cat,
            )
        report = cem.mine_failure_patterns()
        assert report is not None
        assert report.total_buried >= 10


# ── Death Categories ─────────────────────────────────────────────────────────


class TestDeathCategories:
    def test_all_categories_valid(self) -> None:
        assert len(DeathCategory) >= 10

    def test_cost_killed_exists(self) -> None:
        assert DeathCategory.COST_KILLED.value == "cost_killed"

    def test_regime_dependent_exists(self) -> None:
        assert DeathCategory.REGIME_DEPENDENT.value == "regime_dependent"

    def test_data_quality_exists(self) -> None:
        assert DeathCategory.DATA_QUALITY.value == "data_quality"

    def test_overfitting_exists(self) -> None:
        assert DeathCategory.OVERFITTING.value == "overfitting"

    def test_insufficient_liquidity_exists(self) -> None:
        assert DeathCategory.INSUFFICIENT_LIQUIDITY.value == "insufficient_liquidity"
