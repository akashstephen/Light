# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for strategy registry lifecycle management."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from light.core.types import StrategyLifecycle
from light.research.strategy_registry import StrategyRegistry
from light.research.trial_ledger import PromotionStage, TrialSource


def _sample_config(**overrides: Any) -> dict[str, Any]:
    """Return a minimal valid strategy config, with optional overrides."""
    base: dict[str, Any] = {
        "lookback_days": 252,
        "skip_days": 21,
        "rebalance_frequency": "monthly",
        "quintile": 1,
        "universe": "nifty200",
    }
    base.update(overrides)
    return base


def _promotion_evidence(
    registry: StrategyRegistry,
    *,
    stage: PromotionStage,
    hypothesis_id: str = "HYP-000001",
    candidate_id: str = "DSC-000001",
    candidate_source: TrialSource = TrialSource.DISCOVERY,
) -> str:
    trial_id = registry.trial_ledger.record_trial(
        candidate_id=candidate_id,
        candidate_source=candidate_source,
        metrics={"sharpe_after_costs": 1.8},
        gate_report={"all_passed": True, "failure_reasons": []},
    )
    return registry.trial_ledger.record_promotion_evidence(
        candidate_id=candidate_id,
        candidate_source=candidate_source,
        trial_id=trial_id,
        target_stage=stage,
        hypothesis_id=hypothesis_id,
    )


@pytest.fixture()
def registry(tmp_path: Path) -> StrategyRegistry:
    """Create a fresh strategy registry in a temp directory."""
    return StrategyRegistry(tmp_path / "registry")


# ── Create ───────────────────────────────────────────────────────────────


class TestCreateStrategy:
    def test_create_strategy_assigns_id(self, registry: StrategyRegistry) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.momentum.MomentumStrategy",
            config=_sample_config(),
            author="tester",
        )
        assert sid == "STR-000001"

    def test_create_strategy_validates_hypothesis_id(
        self, registry: StrategyRegistry
    ) -> None:
        with pytest.raises(ValueError, match="must start with 'HYP-'"):
            registry.create_strategy(
                hypothesis_id="INVALID-001",
                strategy_class="light.strategies.momentum.MomentumStrategy",
                config=_sample_config(),
            )


# ── Read ─────────────────────────────────────────────────────────────────


class TestGetStrategy:
    def test_get_strategy_returns_data(self, registry: StrategyRegistry) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.momentum.MomentumStrategy",
            config=_sample_config(),
            author="akash",
        )
        data = registry.get_strategy(sid)
        assert data["strategy_id"] == sid
        assert data["hypothesis_id"] == "HYP-000001"
        assert data["lifecycle"] == "research"
        assert data["author"] == "akash"
        assert data["promotion_evidence"] == {"paper": None, "live": None}

    def test_get_strategy_not_found_raises(self, registry: StrategyRegistry) -> None:
        with pytest.raises(FileNotFoundError, match="STR-999999"):
            registry.get_strategy("STR-999999")


# ── List ─────────────────────────────────────────────────────────────────


class TestListStrategies:
    def test_list_all_strategies(self, registry: StrategyRegistry) -> None:
        registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        registry.create_strategy(
            hypothesis_id="HYP-000002",
            strategy_class="light.strategies.b.B",
            config=_sample_config(),
        )
        assert len(registry.list_strategies()) == 2

    def test_list_by_lifecycle(self, registry: StrategyRegistry) -> None:
        s1 = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        registry.create_strategy(
            hypothesis_id="HYP-000002",
            strategy_class="light.strategies.b.B",
            config=_sample_config(),
        )
        # Transition s1 to PAPER
        registry.transition_lifecycle(
            s1,
            StrategyLifecycle.PAPER,
            promotion_evidence_id=_promotion_evidence(
                registry,
                stage=PromotionStage.PAPER,
            ),
        )

        research = registry.list_strategies(lifecycle=StrategyLifecycle.RESEARCH)
        paper = registry.list_strategies(lifecycle=StrategyLifecycle.PAPER)
        assert len(research) == 1
        assert len(paper) == 1
        assert paper[0]["strategy_id"] == s1


# ── Lifecycle transitions ────────────────────────────────────────────────


class TestLifecycleTransitions:
    def test_valid_transitions(self, registry: StrategyRegistry) -> None:
        """Walk the happy-path: research → paper → live → scaling."""
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000001",
        )
        live_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000001",
        )
        for stage in [
            StrategyLifecycle.PAPER,
            StrategyLifecycle.LIVE,
            StrategyLifecycle.SCALING,
        ]:
            kwargs: dict[str, Any] = {}
            if stage == StrategyLifecycle.PAPER:
                kwargs["promotion_evidence_id"] = paper_evidence
            elif stage == StrategyLifecycle.LIVE:
                kwargs["promotion_evidence_id"] = live_evidence
            data = registry.transition_lifecycle(sid, stage, **kwargs)
            assert data["lifecycle"] == stage.value

        # Also test live → degrading → retired
        sid2 = registry.create_strategy(
            hypothesis_id="HYP-000002",
            strategy_class="light.strategies.b.B",
            config=_sample_config(),
        )
        sid2_paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000002",
            candidate_id="DSC-000002",
        )
        sid2_live_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000002",
            candidate_id="DSC-000003",
        )
        for stage in [
            StrategyLifecycle.PAPER,
            StrategyLifecycle.LIVE,
            StrategyLifecycle.DEGRADING,
            StrategyLifecycle.RETIRED,
        ]:
            kwargs = {}
            if stage == StrategyLifecycle.PAPER:
                kwargs["promotion_evidence_id"] = sid2_paper_evidence
            elif stage == StrategyLifecycle.LIVE:
                kwargs["promotion_evidence_id"] = sid2_live_evidence
            data = registry.transition_lifecycle(sid2, stage, **kwargs)
            assert data["lifecycle"] == stage.value

        # Also test degrading → live (recovery)
        sid3 = registry.create_strategy(
            hypothesis_id="HYP-000003",
            strategy_class="light.strategies.c.C",
            config=_sample_config(),
        )
        sid3_paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000003",
            candidate_id="DSC-000004",
        )
        sid3_live_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000003",
            candidate_id="DSC-000005",
        )
        for stage in [
            StrategyLifecycle.PAPER,
            StrategyLifecycle.LIVE,
            StrategyLifecycle.DEGRADING,
            StrategyLifecycle.LIVE,  # recovery
        ]:
            kwargs = {}
            if stage == StrategyLifecycle.PAPER:
                kwargs["promotion_evidence_id"] = sid3_paper_evidence
            elif stage == StrategyLifecycle.LIVE:
                kwargs["promotion_evidence_id"] = sid3_live_evidence
            data = registry.transition_lifecycle(sid3, stage, **kwargs)
            assert data["lifecycle"] == stage.value

    def test_invalid_transition_raises(self, registry: StrategyRegistry) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        # research → live (skipping paper)
        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_lifecycle(sid, StrategyLifecycle.LIVE)

    def test_retired_is_terminal(self, registry: StrategyRegistry) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000001",
        )
        live_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000001",
            candidate_id="DSC-000002",
        )
        for stage in [
            StrategyLifecycle.PAPER,
            StrategyLifecycle.LIVE,
            StrategyLifecycle.DEGRADING,
            StrategyLifecycle.RETIRED,
        ]:
            kwargs = {}
            if stage == StrategyLifecycle.PAPER:
                kwargs["promotion_evidence_id"] = paper_evidence
            elif stage == StrategyLifecycle.LIVE:
                kwargs["promotion_evidence_id"] = live_evidence
            registry.transition_lifecycle(sid, stage, **kwargs)

        # retired → anything should fail
        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_lifecycle(sid, StrategyLifecycle.LIVE)

        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_lifecycle(sid, StrategyLifecycle.RESEARCH)

    def test_deployment_date_set_on_live_transition(
        self, registry: StrategyRegistry
    ) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        data = registry.get_strategy(sid)
        assert data["deployment_date"] is None

        paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000001",
        )
        live_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000001",
            candidate_id="DSC-000002",
        )
        registry.transition_lifecycle(
            sid,
            StrategyLifecycle.PAPER,
            promotion_evidence_id=paper_evidence,
        )
        data = registry.transition_lifecycle(
            sid,
            StrategyLifecycle.LIVE,
            promotion_evidence_id=live_evidence,
        )
        assert data["deployment_date"] is not None

    def test_transition_to_paper_requires_evidence(
        self, registry: StrategyRegistry
    ) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )

        with pytest.raises(ValueError, match="requires promotion evidence"):
            registry.transition_lifecycle(sid, StrategyLifecycle.PAPER)

    def test_transition_to_live_requires_live_stage_evidence(
        self, registry: StrategyRegistry
    ) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        paper_evidence = _promotion_evidence(
            registry,
            stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000001",
        )
        registry.transition_lifecycle(
            sid,
            StrategyLifecycle.PAPER,
            promotion_evidence_id=paper_evidence,
        )

        with pytest.raises(ValueError, match="targets paper, not live"):
            registry.transition_lifecycle(
                sid,
                StrategyLifecycle.LIVE,
                promotion_evidence_id=paper_evidence,
            )


# ── Capital ──────────────────────────────────────────────────────────────


class TestCapital:
    def test_update_capital(self, registry: StrategyRegistry) -> None:
        sid = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
            capital_allocation=0.0,
        )
        data = registry.update_capital(sid, 500_000.0)
        assert data["capital_allocation"] == 500_000.0

        # Verify persisted
        data = registry.get_strategy(sid)
        assert data["capital_allocation"] == 500_000.0


# ── ID generation ────────────────────────────────────────────────────────


class TestIdGeneration:
    def test_next_id_auto_increments(self, registry: StrategyRegistry) -> None:
        id1 = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.a.A",
            config=_sample_config(),
        )
        id2 = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.b.B",
            config=_sample_config(),
        )
        id3 = registry.create_strategy(
            hypothesis_id="HYP-000001",
            strategy_class="light.strategies.c.C",
            config=_sample_config(),
        )
        assert id1 == "STR-000001"
        assert id2 == "STR-000002"
        assert id3 == "STR-000003"
