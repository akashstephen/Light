# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for hypothesis registry lifecycle management."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from light.core.types import HypothesisStatus
from light.research.registry import HypothesisRegistry


def _sample_hypothesis(**overrides: object) -> dict:
    """Return a minimal valid hypothesis dict, with optional overrides."""
    base: dict = {
        "hypothesis_statement": "Test hypothesis statement",
        "mechanism": "Test mechanism",
        "null_hypothesis": "No effect",
        "signal_definition": {"type": "test", "formula": "x > 0"},
        "instrument_universe": "nifty50",
        "entry_rule": "Buy when signal fires",
        "exit_rule": "Sell after 5 days",
        "test_plan": "Walk-forward 5yr train, 1yr test",
        "kill_criteria": "Sharpe < 0.3",
        "author": "tester",
        "tags": ["test"],
    }
    base.update(overrides)
    return base


@pytest.fixture()
def registry(tmp_path: Path) -> HypothesisRegistry:
    """Create a fresh registry in a temp directory."""
    return HypothesisRegistry(tmp_path / "registry")


# ── Create ───────────────────────────────────────────────────────────────


class TestCreateHypothesis:
    def test_create_hypothesis_assigns_id(self, registry: HypothesisRegistry) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        assert hyp_id == "HYP-000001"

    def test_create_hypothesis_validates_required_fields(
        self, registry: HypothesisRegistry
    ) -> None:
        incomplete = {"hypothesis_statement": "Only one field"}
        with pytest.raises(ValueError, match="Missing required fields"):
            registry.create_hypothesis(incomplete)

    def test_create_sets_draft_status(self, registry: HypothesisRegistry) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        data = registry.get_hypothesis(hyp_id)
        assert data["status"] == "draft"


# ── Read ─────────────────────────────────────────────────────────────────


class TestGetHypothesis:
    def test_get_hypothesis_returns_data(self, registry: HypothesisRegistry) -> None:
        hyp_id = registry.create_hypothesis(
            _sample_hypothesis(hypothesis_statement="Specific statement")
        )
        data = registry.get_hypothesis(hyp_id)
        assert data["hypothesis_id"] == hyp_id
        assert data["hypothesis_statement"] == "Specific statement"

    def test_get_hypothesis_not_found(self, registry: HypothesisRegistry) -> None:
        with pytest.raises(FileNotFoundError, match="HYP-999999"):
            registry.get_hypothesis("HYP-999999")


# ── List ─────────────────────────────────────────────────────────────────


class TestListHypotheses:
    def test_list_hypotheses_all(self, registry: HypothesisRegistry) -> None:
        registry.create_hypothesis(_sample_hypothesis())
        registry.create_hypothesis(_sample_hypothesis())
        assert len(registry.list_hypotheses()) == 2

    def test_list_hypotheses_by_status(self, registry: HypothesisRegistry) -> None:
        h1 = registry.create_hypothesis(_sample_hypothesis())
        registry.create_hypothesis(_sample_hypothesis())

        # Transition h1 to submitted
        registry.transition_status(h1, HypothesisStatus.SUBMITTED)

        drafts = registry.list_hypotheses(status=HypothesisStatus.DRAFT)
        submitted = registry.list_hypotheses(status=HypothesisStatus.SUBMITTED)
        assert len(drafts) == 1
        assert len(submitted) == 1
        assert submitted[0]["hypothesis_id"] == h1


# ── Status transitions ──────────────────────────────────────────────────


class TestStatusTransitions:
    def test_valid_status_transitions(self, registry: HypothesisRegistry) -> None:
        """Walk the entire happy-path lifecycle."""
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        forward_path = [
            HypothesisStatus.SUBMITTED,
            HypothesisStatus.PRE_REGISTERED,
            HypothesisStatus.TESTING,
            HypothesisStatus.TEST_COMPLETE,
            HypothesisStatus.PROMOTED_TO_PAPER,
            HypothesisStatus.PROMOTED_TO_LIVE,
        ]
        for status in forward_path:
            data = registry.transition_status(hyp_id, status)
            assert data["status"] == status.value

    def test_invalid_status_transition_raises(
        self, registry: HypothesisRegistry
    ) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())

        # draft → testing (skipping submitted)
        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_status(hyp_id, HypothesisStatus.TESTING)

        # Move to testing, then try to go back to draft
        registry.transition_status(hyp_id, HypothesisStatus.SUBMITTED)
        registry.transition_status(hyp_id, HypothesisStatus.PRE_REGISTERED)
        registry.transition_status(hyp_id, HypothesisStatus.TESTING)

        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_status(hyp_id, HypothesisStatus.DRAFT)

    def test_any_status_can_go_to_cemetery(
        self, registry: HypothesisRegistry
    ) -> None:
        for start_status in [
            HypothesisStatus.DRAFT,
            HypothesisStatus.SUBMITTED,
            HypothesisStatus.TESTING,
            HypothesisStatus.PROMOTED_TO_LIVE,
        ]:
            hyp_id = registry.create_hypothesis(_sample_hypothesis())
            # Walk to the desired starting status
            path = _path_to(start_status)
            for s in path:
                registry.transition_status(hyp_id, s)
            # Now transition to cemetery
            data = registry.transition_status(hyp_id, HypothesisStatus.CEMETERY)
            assert data["status"] == "cemetery"

    def test_cemetery_is_terminal(self, registry: HypothesisRegistry) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        registry.transition_status(hyp_id, HypothesisStatus.CEMETERY)

        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_status(hyp_id, HypothesisStatus.DRAFT)

        with pytest.raises(ValueError, match="Cannot transition"):
            registry.transition_status(hyp_id, HypothesisStatus.CEMETERY)


# ── Pre-registration ────────────────────────────────────────────────────


class TestPreRegistration:
    def test_pre_registration_creates_record(
        self, registry: HypothesisRegistry
    ) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        registry.transition_status(hyp_id, HypothesisStatus.SUBMITTED)

        pre_reg_id = registry.pre_register(hyp_id)
        assert pre_reg_id == "PRE-000001"

        pre_reg_path = registry.pre_reg_dir / f"{pre_reg_id}.json"
        assert pre_reg_path.exists()

        record = json.loads(pre_reg_path.read_text())
        assert record["hypothesis_id"] == hyp_id
        assert "content_hash" in record
        assert "locked_at" in record

    def test_pre_registration_locks_hypothesis(
        self, registry: HypothesisRegistry
    ) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        registry.transition_status(hyp_id, HypothesisStatus.SUBMITTED)
        registry.pre_register(hyp_id)

        data = registry.get_hypothesis(hyp_id)
        assert data["status"] == HypothesisStatus.PRE_REGISTERED.value


# ── Experiments ──────────────────────────────────────────────────────────


class TestExperiments:
    def test_create_experiment_links_to_hypothesis(
        self, registry: HypothesisRegistry
    ) -> None:
        hyp_id = registry.create_hypothesis(_sample_hypothesis())
        exp_id = registry.create_experiment(
            hyp_id,
            backtest_config={"start": "2020-01-01", "end": "2024-01-01"},
            walk_forward_config={"train_years": 5, "test_years": 1},
        )
        assert exp_id == "EXP-000001"

        exp = registry.get_experiment(exp_id)
        assert exp["hypothesis_id"] == hyp_id
        assert exp["backtest_config"]["start"] == "2020-01-01"


# ── Utilities ────────────────────────────────────────────────────────────


class TestUtilities:
    def test_file_hash_reproducible(
        self, registry: HypothesisRegistry, tmp_path: Path
    ) -> None:
        test_file = tmp_path / "test.txt"
        test_file.write_text("deterministic content")

        hash1 = registry.compute_file_hash(test_file)
        hash2 = registry.compute_file_hash(test_file)
        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex digest

    def test_next_id_auto_increments(self, registry: HypothesisRegistry) -> None:
        id1 = registry.create_hypothesis(_sample_hypothesis())
        id2 = registry.create_hypothesis(_sample_hypothesis())
        id3 = registry.create_hypothesis(_sample_hypothesis())
        assert id1 == "HYP-000001"
        assert id2 == "HYP-000002"
        assert id3 == "HYP-000003"


# ── Helpers ──────────────────────────────────────────────────────────────

_FORWARD_PATH = [
    HypothesisStatus.SUBMITTED,
    HypothesisStatus.PRE_REGISTERED,
    HypothesisStatus.TESTING,
    HypothesisStatus.TEST_COMPLETE,
    HypothesisStatus.PROMOTED_TO_PAPER,
    HypothesisStatus.PROMOTED_TO_LIVE,
]


def _path_to(target: HypothesisStatus) -> list[HypothesisStatus]:
    """Return the sequence of transitions needed to reach *target* from DRAFT."""
    if target == HypothesisStatus.DRAFT:
        return []
    for i, s in enumerate(_FORWARD_PATH):
        if s == target:
            return _FORWARD_PATH[: i + 1]
    return []
