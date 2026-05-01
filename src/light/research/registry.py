# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Hypothesis registry — manages pre-registration lifecycle.

Stores hypothesis, experiment, and pre-registration records as JSON files
under the registry/ directory.  Enforces a directed status graph so that
hypotheses can only move forward (or to CEMETERY from any state).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from light.core.types import HypothesisStatus

if TYPE_CHECKING:
    from pathlib import Path

# Valid status transitions (directed graph — can only move forward, plus any → CEMETERY)
VALID_TRANSITIONS: dict[HypothesisStatus, list[HypothesisStatus]] = {
    HypothesisStatus.DRAFT: [HypothesisStatus.SUBMITTED],
    HypothesisStatus.SUBMITTED: [HypothesisStatus.PRE_REGISTERED],
    HypothesisStatus.PRE_REGISTERED: [HypothesisStatus.TESTING],
    HypothesisStatus.TESTING: [HypothesisStatus.TEST_COMPLETE],
    HypothesisStatus.TEST_COMPLETE: [HypothesisStatus.PROMOTED_TO_PAPER],
    HypothesisStatus.PROMOTED_TO_PAPER: [HypothesisStatus.PROMOTED_TO_LIVE],
    HypothesisStatus.PROMOTED_TO_LIVE: [],
    HypothesisStatus.CEMETERY: [],
}

_REQUIRED_FIELDS: set[str] = {
    "hypothesis_statement",
    "mechanism",
    "null_hypothesis",
    "signal_definition",
    "instrument_universe",
    "entry_rule",
    "exit_rule",
    "test_plan",
    "kill_criteria",
    "author",
    "tags",
}


class HypothesisRegistry:
    """Manages hypothesis JSON files in registry/ directory."""

    def __init__(self, registry_dir: Path) -> None:
        """Initialise the registry, creating sub-directories if needed.

        Args:
            registry_dir: Path to registry/ directory
                (contains hypotheses/, experiments/, pre_registrations/)
        """
        self.registry_dir = registry_dir
        self.hypotheses_dir = registry_dir / "hypotheses"
        self.experiments_dir = registry_dir / "experiments"
        self.pre_reg_dir = registry_dir / "pre_registrations"

        for d in [self.hypotheses_dir, self.experiments_dir, self.pre_reg_dir]:
            d.mkdir(parents=True, exist_ok=True)

    # ── Hypothesis CRUD ──────────────────────────────────────────────────

    def create_hypothesis(self, hypothesis: dict[str, Any]) -> str:
        """Create a new hypothesis.  Auto-assigns ID (HYP-NNNNNN).

        Required fields: hypothesis_statement, mechanism, null_hypothesis,
        signal_definition, instrument_universe, entry_rule, exit_rule,
        test_plan, kill_criteria, author, tags.

        Returns:
            hypothesis_id (e.g. ``"HYP-000001"``)

        Raises:
            ValueError: If any required field is missing.
        """
        missing = _REQUIRED_FIELDS - set(hypothesis.keys())
        if missing:
            raise ValueError(f"Missing required fields: {', '.join(sorted(missing))}")

        hypothesis_id = self._next_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "hypothesis_id": hypothesis_id,
            "status": HypothesisStatus.DRAFT.value,
            **{k: v for k, v in hypothesis.items() if k not in ("hypothesis_id", "status")},
            "created_at": now,
            "updated_at": now,
        }

        path = self.hypotheses_dir / f"{hypothesis_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return hypothesis_id

    def get_hypothesis(self, hypothesis_id: str) -> dict[str, Any]:
        """Load hypothesis by ID.

        Raises:
            FileNotFoundError: If no file matches *hypothesis_id*.
        """
        path = self.hypotheses_dir / f"{hypothesis_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Hypothesis not found: {hypothesis_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_hypotheses(
        self, status: HypothesisStatus | None = None
    ) -> list[dict[str, Any]]:
        """List all hypotheses, optionally filtered by status."""
        results: list[dict[str, Any]] = []
        for path in sorted(self.hypotheses_dir.glob("HYP-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if status is None or data.get("status") == status.value:
                results.append(data)
        return results

    # ── Status transitions ───────────────────────────────────────────────

    def transition_status(
        self, hypothesis_id: str, new_status: HypothesisStatus
    ) -> dict[str, Any]:
        """Transition hypothesis to *new_status*.

        Validates that the transition is legal according to ``VALID_TRANSITIONS``.

        Raises:
            ValueError: If the transition is not allowed.
        """
        data = self.get_hypothesis(hypothesis_id)
        current = HypothesisStatus(data["status"])

        if not self._can_transition(current, new_status):
            raise ValueError(
                f"Cannot transition from {current.value} to {new_status.value}"
            )

        data["status"] = new_status.value
        data["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        path = self.hypotheses_dir / f"{hypothesis_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data

    def _can_transition(
        self, current: HypothesisStatus, target: HypothesisStatus
    ) -> bool:
        """Check if a status transition is valid."""
        if target == HypothesisStatus.CEMETERY:
            return current != HypothesisStatus.CEMETERY
        return target in VALID_TRANSITIONS.get(current, [])

    # ── ID generation ────────────────────────────────────────────────────

    def _next_id(self) -> str:
        """Auto-increment: HYP-000001, HYP-000002, …"""
        existing = sorted(self.hypotheses_dir.glob("HYP-*.json"))
        if not existing:
            return "HYP-000001"
        last = existing[-1].stem  # e.g. "HYP-000003"
        num = int(last.split("-")[1]) + 1
        return f"HYP-{num:06d}"

    # ── Experiments ──────────────────────────────────────────────────────

    def create_experiment(
        self,
        hypothesis_id: str,
        backtest_config: dict[str, Any],
        walk_forward_config: dict[str, Any],
    ) -> str:
        """Create an experiment config linked to a hypothesis.

        Returns:
            experiment_id (e.g. ``"EXP-000001"``)

        Raises:
            FileNotFoundError: If *hypothesis_id* does not exist.
        """
        # Verify hypothesis exists
        self.get_hypothesis(hypothesis_id)

        experiment_id = self._next_experiment_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "experiment_id": experiment_id,
            "hypothesis_id": hypothesis_id,
            "backtest_config": backtest_config,
            "walk_forward_config": walk_forward_config,
            "created_at": now,
        }

        path = self.experiments_dir / f"{experiment_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return experiment_id

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        """Load experiment by ID.

        Raises:
            FileNotFoundError: If no file matches *experiment_id*.
        """
        path = self.experiments_dir / f"{experiment_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Experiment not found: {experiment_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def _next_experiment_id(self) -> str:
        existing = sorted(self.experiments_dir.glob("EXP-*.json"))
        if not existing:
            return "EXP-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"EXP-{num:06d}"

    # ── Pre-registration ─────────────────────────────────────────────────

    def pre_register(self, hypothesis_id: str) -> str:
        """Pre-register a hypothesis (locks it, transitions to PRE_REGISTERED).

        Creates a pre-registration record with a content hash for integrity.

        Returns:
            pre_registration_id (e.g. ``"PRE-000001"``)

        Raises:
            ValueError: If the hypothesis is not in SUBMITTED status.
        """
        data = self.get_hypothesis(hypothesis_id)
        current = HypothesisStatus(data["status"])

        if not self._can_transition(current, HypothesisStatus.PRE_REGISTERED):
            raise ValueError(
                f"Cannot pre-register hypothesis in status {current.value} "
                "(must be submitted)"
            )

        # Transition to PRE_REGISTERED
        self.transition_status(hypothesis_id, HypothesisStatus.PRE_REGISTERED)

        # Compute content hash of the locked hypothesis
        hyp_path = self.hypotheses_dir / f"{hypothesis_id}.json"
        content_hash = self.compute_file_hash(hyp_path)

        pre_reg_id = self._next_pre_reg_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "pre_registration_id": pre_reg_id,
            "hypothesis_id": hypothesis_id,
            "locked_at": now,
            "content_hash": content_hash,
        }

        path = self.pre_reg_dir / f"{pre_reg_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return pre_reg_id

    def _next_pre_reg_id(self) -> str:
        existing = sorted(self.pre_reg_dir.glob("PRE-*.json"))
        if not existing:
            return "PRE-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"PRE-{num:06d}"

    # ── Utilities ────────────────────────────────────────────────────────

    def compute_file_hash(self, path: Path) -> str:
        """SHA-256 hash of file contents for integrity verification."""
        content = path.read_bytes()
        return hashlib.sha256(content).hexdigest()
