# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for durable research trial and promotion evidence persistence."""

from __future__ import annotations

import pytest

from light.research.trial_ledger import (
    GENOME_SEARCH_PROMOTION_BLOCK_REASON,
    ExperimentTrialLedger,
    PromotionStage,
    TrialSource,
)


def _passing_gate_report() -> dict[str, object]:
    return {
        "all_passed": True,
        "deflated_sharpe": 0.98,
        "failure_reasons": [],
    }


def test_record_trial_persists_counts_and_gate_report(tmp_path) -> None:
    ledger = ExperimentTrialLedger(tmp_path / "registry")

    trial_id = ledger.record_trial(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 1.4, "n_strategies_tested": 3},
        gate_report=_passing_gate_report(),
    )

    trial = ledger.get_trial(trial_id)
    assert trial["candidate_id"] == "DSC-000001"
    assert trial["candidate_source"] == TrialSource.DISCOVERY.value
    assert trial["global_trial_number"] == 1
    assert trial["candidate_trial_number"] == 1
    assert trial["gate_report"]["all_passed"] is True


def test_record_trial_tracks_global_and_candidate_retries(tmp_path) -> None:
    ledger = ExperimentTrialLedger(tmp_path / "registry")

    first = ledger.record_trial(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 0.7},
        gate_report={"all_passed": False, "failure_reasons": ["weak"]},
    )
    second = ledger.record_trial(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 1.2},
        gate_report=_passing_gate_report(),
    )
    third = ledger.record_trial(
        candidate_id="DSC-000002",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 1.0},
        gate_report=_passing_gate_report(),
    )

    assert ledger.get_trial(first)["candidate_trial_number"] == 1
    assert ledger.get_trial(second)["candidate_trial_number"] == 2
    assert ledger.get_trial(third)["global_trial_number"] == 3
    assert ledger.count_trials() == 3


def test_record_promotion_evidence_copies_trial_summary(tmp_path) -> None:
    ledger = ExperimentTrialLedger(tmp_path / "registry")
    trial_id = ledger.record_trial(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 1.8, "n_strategies_tested": 4},
        gate_report=_passing_gate_report(),
    )

    evidence_id = ledger.record_promotion_evidence(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        trial_id=trial_id,
        target_stage=PromotionStage.PAPER,
        hypothesis_id="HYP-000001",
    )

    evidence = ledger.get_promotion_evidence(evidence_id)
    assert evidence["eligible"] is True
    assert evidence["metrics_summary"]["sharpe_after_costs"] == 1.8
    assert evidence["gate_report"]["all_passed"] is True
    assert evidence["global_trial_number"] == 1
    assert evidence["candidate_trial_number"] == 1


def test_validate_promotion_evidence_enforces_stage_and_hypothesis(tmp_path) -> None:
    ledger = ExperimentTrialLedger(tmp_path / "registry")
    trial_id = ledger.record_trial(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        metrics={"sharpe_after_costs": 1.8},
        gate_report=_passing_gate_report(),
    )
    evidence_id = ledger.record_promotion_evidence(
        candidate_id="DSC-000001",
        candidate_source=TrialSource.DISCOVERY,
        trial_id=trial_id,
        target_stage=PromotionStage.PAPER,
        hypothesis_id="HYP-000001",
    )

    ledger.validate_promotion_evidence(
        evidence_id,
        target_stage=PromotionStage.PAPER,
        hypothesis_id="HYP-000001",
    )

    with pytest.raises(ValueError, match="targets paper, not live"):
        ledger.validate_promotion_evidence(
            evidence_id,
            target_stage=PromotionStage.LIVE,
            hypothesis_id="HYP-000001",
        )

    with pytest.raises(ValueError, match="HYP-000001, not HYP-000999"):
        ledger.validate_promotion_evidence(
            evidence_id,
            target_stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000999",
        )


def test_genome_search_promotion_evidence_is_quarantined(tmp_path) -> None:
    ledger = ExperimentTrialLedger(tmp_path / "registry")
    trial_id = ledger.record_trial(
        candidate_id="genome-001",
        candidate_source=TrialSource.GENOME_SEARCH,
        metrics={"raw_fitness": 2.0, "oos_trades": 80},
        gate_report={"all_passed": True, "failure_reasons": []},
    )

    evidence_id = ledger.record_promotion_evidence(
        candidate_id="genome-001",
        candidate_source=TrialSource.GENOME_SEARCH,
        trial_id=trial_id,
        target_stage=PromotionStage.PAPER,
        hypothesis_id="HYP-000001",
    )

    evidence = ledger.get_promotion_evidence(evidence_id)
    assert evidence["eligible"] is False
    assert evidence["block_reason"] == GENOME_SEARCH_PROMOTION_BLOCK_REASON

    with pytest.raises(ValueError, match="quarantined"):
        ledger.validate_promotion_evidence(
            evidence_id,
            target_stage=PromotionStage.PAPER,
            hypothesis_id="HYP-000001",
        )
