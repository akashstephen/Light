# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-30: Hypothesis Discovery Engine."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from light.research.discovery import (
    BacktestMetricsSummary,
    DiscoveryStatus,
    GateResult,
    GateThresholds,
    HypothesisDiscoveryEngine,
    HypothesisSource,
    Mechanism,
    ResearchBudget,
)

if TYPE_CHECKING:
    from pathlib import Path


# ── Helpers ──────────────────────────────────────────────────────────────────


def _manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "hypothesis_text": "Momentum reversal after 20-day drawdown",
        "signal_definition": {"formula": "return_20d < -0.15"},
        "entry_rule": {"condition": "return_20d < -0.15", "order_type": "market"},
        "exit_rule": {"condition": "return_5d > 0.05", "max_holding_days": 10},
        "instrument_universe": {"type": "equity", "universe": "nifty_200"},
    }
    base.update(overrides)
    return base


def _passing_metrics() -> BacktestMetricsSummary:
    return BacktestMetricsSummary(
        sharpe_after_costs=2.0,
        max_drawdown=0.10,
        profit_factor=1.8,
        worst_regime_sharpe=0.6,
        param_sensitivity_cv=0.15,
        n_trades=200,
        passes_walk_forward=True,
        effective_oos_windows=4,
        n_strategies_tested=3,
        n_observations=252,
    )


def _failing_metrics() -> BacktestMetricsSummary:
    return BacktestMetricsSummary(
        sharpe_after_costs=0.2,
        max_drawdown=0.35,
        profit_factor=0.8,
        worst_regime_sharpe=-0.1,
        param_sensitivity_cv=0.5,
        n_trades=20,
        passes_walk_forward=False,
        effective_oos_windows=1,
        n_strategies_tested=50,
        n_observations=60,
    )


# ── Registration ─────────────────────────────────────────────────────────────


class TestRegistration:
    def test_register_returns_dsc_id(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        assert dsc_id == "DSC-000001"

    def test_register_auto_increments(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        id1 = engine.register_hypothesis(_manifest())
        id2 = engine.register_hypothesis(_manifest())
        assert id1 == "DSC-000001"
        assert id2 == "DSC-000002"

    def test_register_creates_json_file(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        assert (tmp_path / "discovery" / f"{dsc_id}.json").exists()

    def test_register_missing_fields_raises(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        with pytest.raises(ValueError, match="Missing required"):
            engine.register_hypothesis({"hypothesis_text": "incomplete"})

    def test_register_sets_status_registered(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        data = engine.get_hypothesis(dsc_id)
        assert data["status"] == DiscoveryStatus.REGISTERED.value


# ── Retrieval ────────────────────────────────────────────────────────────────


class TestRetrieval:
    def test_get_hypothesis(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        data = engine.get_hypothesis(dsc_id)
        assert data["discovery_id"] == dsc_id

    def test_get_missing_raises(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        with pytest.raises(FileNotFoundError, match="not found"):
            engine.get_hypothesis("DSC-999999")

    def test_list_hypotheses_all(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        engine.register_hypothesis(_manifest())
        engine.register_hypothesis(_manifest())
        assert len(engine.list_hypotheses()) == 2

    def test_list_hypotheses_by_status(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        engine.register_hypothesis(_manifest())
        registered = engine.list_hypotheses(status=DiscoveryStatus.REGISTERED)
        queued = engine.list_hypotheses(status=DiscoveryStatus.QUEUED)
        assert len(registered) == 1
        assert len(queued) == 0


# ── Status Transitions ──────────────────────────────────────────────────────


class TestTransitions:
    def test_valid_transition(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)
        data = engine.get_hypothesis(dsc_id)
        assert data["status"] == DiscoveryStatus.QUEUED.value

    def test_invalid_transition_raises(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        with pytest.raises(ValueError, match="Cannot transition"):
            engine.transition_status(dsc_id, DiscoveryStatus.PASSED)

    def test_full_lifecycle_happy_path(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)
        engine.transition_status(dsc_id, DiscoveryStatus.RUNNING)
        engine.transition_status(dsc_id, DiscoveryStatus.PASSED)
        engine.transition_status(dsc_id, DiscoveryStatus.PROMOTED_PAPER)
        data = engine.get_hypothesis(dsc_id)
        assert data["status"] == DiscoveryStatus.PROMOTED_PAPER.value


# ── Priority Ranking ─────────────────────────────────────────────────────────


class TestPriority:
    def test_human_higher_than_recombinator(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        # When source is a string (not dict), it's used directly for weight
        human_score = engine.compute_priority(
            _manifest(source="human", novelty_score=0.5)
        )
        recom_score = engine.compute_priority(
            _manifest(source="recombinator", novelty_score=0.5)
        )
        assert human_score > recom_score

    def test_mutation_of_winner_gets_bonus(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        winner_child = engine.compute_priority(
            _manifest(
                source={
                    "type": "mutation",
                    "parent_status": "passed",
                    "parent_sharpe": 1.5,
                }
            )
        )
        plain = engine.compute_priority(
            _manifest(source={"type": "manual"}, author="unknown")
        )
        assert winner_child > plain

    def test_cost_infeasible_penalised(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        feasible = engine.compute_priority(
            _manifest(cost_feasible=True, author="human")
        )
        infeasible = engine.compute_priority(
            _manifest(cost_feasible=False, author="human")
        )
        assert feasible > infeasible

    def test_rank_queue_returns_sorted(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        id1 = engine.register_hypothesis(
            _manifest(author="recombinator", novelty_score=0.1)
        )
        id2 = engine.register_hypothesis(
            _manifest(author="human", novelty_score=0.9)
        )
        engine.transition_status(id1, DiscoveryStatus.QUEUED)
        engine.transition_status(id2, DiscoveryStatus.QUEUED)

        ranked = engine.rank_queue()
        assert len(ranked) == 2
        # Human with high novelty should rank higher
        assert ranked[0]["discovery_id"] == id2


# ── Deduplication ────────────────────────────────────────────────────────────


class TestDeduplication:
    def test_identical_signals_detected(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        engine.register_hypothesis(
            _manifest(signal_definition="return_20d < -0.15")
        )
        similar = engine.find_similar("return_20d < -0.15")
        assert len(similar) >= 1

    def test_different_signals_not_matched(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        engine.register_hypothesis(
            _manifest(signal_definition="return_20d < -0.15")
        )
        similar = engine.find_similar(
            "volume_ratio_50d > 2.0 AND rsi_14d < 30", threshold=0.9
        )
        assert len(similar) == 0

    def test_custom_threshold(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        engine.register_hypothesis(
            _manifest(signal_definition="sma > 1.0 AND rsi < 30")
        )
        # Shares tokens: sma, rsi, 1, 30
        similar = engine.find_similar("sma > 1.5 AND rsi < 30", threshold=0.3)
        assert len(similar) >= 1


# ── Gate Evaluation ──────────────────────────────────────────────────────────


class TestGates:
    def test_passing_metrics_all_gates_pass(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.evaluate_gates(_passing_metrics())
        assert result.all_passed is True

    def test_failing_metrics_all_gates_fail(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.evaluate_gates(_failing_metrics())
        assert result.all_passed is False

    def test_individual_gate_values(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.evaluate_gates(_passing_metrics())
        assert result.sharpe_gate is True
        assert result.drawdown_gate is True
        assert result.profit_factor_gate is True
        assert result.regime_gate is True
        assert result.stability_gate is True
        assert result.significance_gate is True
        assert result.walk_forward_gate is True

    def test_custom_thresholds(self, tmp_path: Path) -> None:
        gates = GateThresholds(min_sharpe_after_costs=2.0)
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path, gates=gates)
        result = engine.evaluate_gates(_passing_metrics())
        assert result.sharpe_gate is True

    def test_many_trials_fail_deflated_sharpe_gate(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.evaluate_gates(
            BacktestMetricsSummary(
                sharpe_after_costs=2.0,
                max_drawdown=0.10,
                profit_factor=1.8,
                worst_regime_sharpe=0.6,
                param_sensitivity_cv=0.10,
                n_trades=200,
                passes_walk_forward=True,
                effective_oos_windows=4,
                n_strategies_tested=50,
                n_observations=252,
            )
        )
        assert result.significance_gate is False
        assert result.deflated_sharpe < 0.95
        assert any(
            "Deflated Sharpe" in reason for reason in result.failure_reasons
        )

    def test_walk_forward_evidence_is_required(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.evaluate_gates(
            BacktestMetricsSummary(
                sharpe_after_costs=2.0,
                max_drawdown=0.10,
                profit_factor=1.8,
                worst_regime_sharpe=0.6,
                param_sensitivity_cv=0.10,
                n_trades=200,
                passes_walk_forward=False,
                effective_oos_windows=0,
                n_strategies_tested=3,
                n_observations=252,
            )
        )
        assert result.walk_forward_gate is False
        assert result.all_passed is False
        assert any("Walk-forward" in reason for reason in result.failure_reasons)


# ── Generators ───────────────────────────────────────────────────────────────


class TestGenerators:
    def test_generate_from_human(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.generate_from_human(_manifest())
        data = engine.get_hypothesis(dsc_id)
        assert "human" in str(data.get("author", ""))

    def test_generate_from_recombinator(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.generate_from_recombinator(
            factors=["return_Nd", "sma_ratio"]
        )
        data = engine.get_hypothesis(dsc_id)
        assert data["author"] == HypothesisSource.RECOMBINATOR.value

    def test_recombinator_rejects_single_factor(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        with pytest.raises(ValueError, match="2-3 factors"):
            engine.generate_from_recombinator(factors=["return_Nd"])

    def test_recombinator_rejects_four_factors(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        with pytest.raises(ValueError, match="2-3 factors"):
            engine.generate_from_recombinator(
                factors=["a", "b", "c", "d"]
            )

    def test_generate_from_mutation(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        parent_id = engine.register_hypothesis(_manifest())
        child_id = engine.generate_from_mutation(parent_id)
        child = engine.get_hypothesis(child_id)
        assert parent_id in child.get("parent_ids", [])

    def test_generate_from_anomaly(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.generate_from_anomaly(
            anomaly_description="Volume spike on expiry days",
            signal_formula="volume_ratio_5d > 3.0",
        )
        data = engine.get_hypothesis(dsc_id)
        assert data["author"] == HypothesisSource.ANOMALY_SCANNER.value

    def test_generate_from_postmortem(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        parent_id = engine.register_hypothesis(_manifest())
        dsc_id = engine.generate_from_postmortem(
            original_id=parent_id,
            lesson="Simplify signal — too many parameters",
            simplified_signal="return_5d < -0.10",
        )
        data = engine.get_hypothesis(dsc_id)
        assert data["author"] == HypothesisSource.POSTMORTEM_ANALYZER.value

    def test_generate_from_regime_change(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.generate_from_regime_change(
            archived_id="DSC-000099",
            new_regime="bull_market",
        )
        data = engine.get_hypothesis(dsc_id)
        assert data["author"] == HypothesisSource.REGIME_DETECTOR.value


# ── Autonomous Research Loop ─────────────────────────────────────────────────


class TestRunCycle:
    def test_cycle_empty_queue(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        result = engine.run_cycle()
        assert result["status"] == "queue_empty"

    def test_cycle_keep_on_passing(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)

        result = engine.run_cycle(
            evaluate_fn=lambda _h: _passing_metrics()
        )
        assert result["status"] == "keep"
        trial = engine.trial_ledger.get_trial(result["trial_id"])
        assert trial["candidate_id"] == dsc_id
        assert trial["gate_report"]["all_passed"] is True
        stored = engine.get_hypothesis(dsc_id)
        assert stored["trial_count"] == 1
        assert stored["latest_trial_id"] == result["trial_id"]
        assert stored["latest_passing_trial_id"] == result["trial_id"]

    def test_cycle_discard_on_failing(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)

        result = engine.run_cycle(
            evaluate_fn=lambda _h: _failing_metrics()
        )
        assert result["status"] == "discard"
        stored = engine.get_hypothesis(dsc_id)
        assert stored["trial_count"] == 1
        assert stored["latest_passing_trial_id"] is None

    def test_cycle_no_evaluator(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)

        result = engine.run_cycle(evaluate_fn=None)
        assert result["status"] == "no_evaluator"

    def test_cycle_uses_global_trial_counts_for_recorded_metrics(
        self, tmp_path: Path
    ) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)

        first = engine.register_hypothesis(_manifest())
        second = engine.register_hypothesis(_manifest(hypothesis_text="Second"))
        engine.transition_status(first, DiscoveryStatus.QUEUED)
        engine.transition_status(second, DiscoveryStatus.QUEUED)

        tight_metrics = BacktestMetricsSummary(
            sharpe_after_costs=2.0,
            max_drawdown=0.10,
            profit_factor=1.8,
            worst_regime_sharpe=0.6,
            param_sensitivity_cv=0.10,
            n_trades=200,
            passes_walk_forward=True,
            effective_oos_windows=4,
            n_strategies_tested=1,
            n_observations=252,
        )

        engine.run_cycle(evaluate_fn=lambda _h: tight_metrics)
        result = engine.run_cycle(evaluate_fn=lambda _h: tight_metrics)
        trial = engine.trial_ledger.get_trial(result["trial_id"])
        assert trial["metrics"]["n_strategies_tested"] == 2

    def test_create_promotion_evidence_requires_passing_trial(
        self, tmp_path: Path
    ) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)
        engine.run_cycle(evaluate_fn=lambda _h: _failing_metrics())

        with pytest.raises(ValueError, match="no passing trial evidence"):
            engine.create_promotion_evidence(
                dsc_id,
                hypothesis_id="HYP-000001",
            )

    def test_create_promotion_evidence_persists_and_transitions(
        self, tmp_path: Path
    ) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        dsc_id = engine.register_hypothesis(_manifest())
        engine.transition_status(dsc_id, DiscoveryStatus.QUEUED)
        engine.run_cycle(evaluate_fn=lambda _h: _passing_metrics())

        evidence_id = engine.create_promotion_evidence(
            dsc_id,
            hypothesis_id="HYP-000001",
        )

        stored = engine.get_hypothesis(dsc_id)
        assert stored["status"] == DiscoveryStatus.PROMOTED_PAPER.value
        assert stored["latest_promotion_evidence_id"] == evidence_id
        evidence = engine.trial_ledger.get_promotion_evidence(evidence_id)
        assert evidence["target_stage"] == "paper"
        assert evidence["hypothesis_id"] == "HYP-000001"


# ── Research Budget ──────────────────────────────────────────────────────────


class TestResearchBudget:
    def test_default_values(self) -> None:
        budget = ResearchBudget()
        assert budget.max_candidates_per_cycle == 500
        assert budget.dedup_similarity_threshold == 0.85

    def test_custom_values(self) -> None:
        budget = ResearchBudget(max_candidates_per_cycle=100)
        assert budget.max_candidates_per_cycle == 100


# ── Data Structures ──────────────────────────────────────────────────────────


class TestDataStructures:
    def test_gate_result_all_passed(self) -> None:
        result = GateResult(
            sharpe_gate=True,
            drawdown_gate=True,
            profit_factor_gate=True,
            regime_gate=True,
            stability_gate=True,
            significance_gate=True,
            walk_forward_gate=True,
            deflated_sharpe=0.99,
        )
        assert result.all_passed is True

    def test_gate_result_one_failed(self) -> None:
        result = GateResult(
            sharpe_gate=False,
            drawdown_gate=True,
            profit_factor_gate=True,
            regime_gate=True,
            stability_gate=True,
            significance_gate=True,
            walk_forward_gate=True,
            deflated_sharpe=0.99,
        )
        assert result.all_passed is False

    def test_hypothesis_source_enum(self) -> None:
        assert HypothesisSource.HUMAN.value == "human"
        assert HypothesisSource.LLM_AGENT.value == "llm_agent"
        assert len(HypothesisSource) == 7

    def test_mechanism_enum(self) -> None:
        assert Mechanism.RISK_PREMIUM.value == "risk_premium"
        assert len(Mechanism) >= 7
