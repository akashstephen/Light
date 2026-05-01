# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Durable experiment trial ledger for research promotion evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

GENOME_SEARCH_PROMOTION_BLOCK_REASON = (
    "Genome-search candidates are quarantined from paper/live promotion until "
    "they are re-registered through the governed discovery path with durable "
    "gate evidence."
)


class TrialSource(Enum):
    """Governed sources that can emit trial records."""

    DISCOVERY = "discovery"
    GENOME_SEARCH = "genome_search"


class PromotionStage(Enum):
    """Lifecycle stages that require durable promotion evidence."""

    PAPER = "paper"
    LIVE = "live"


@dataclass(frozen=True)
class TrialRecord:
    """Immutable record of one evaluated candidate trial."""

    trial_id: str
    candidate_id: str
    candidate_source: str
    global_trial_number: int
    candidate_trial_number: int
    evaluated_at: str
    metrics: dict[str, Any]
    gate_report: dict[str, Any]
    gate_thresholds: dict[str, Any] | None = None
    fingerprint: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class PromotionEvidenceRecord:
    """Immutable record of a promotion decision and its supporting evidence."""

    evidence_id: str
    candidate_id: str
    candidate_source: str
    trial_id: str
    target_stage: str
    hypothesis_id: str
    eligible: bool
    approved_at: str
    approved_by: str
    notes: str
    block_reason: str | None
    metrics_summary: dict[str, Any]
    gate_report: dict[str, Any]
    global_trial_number: int
    candidate_trial_number: int


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_source(candidate_source: TrialSource | str) -> str:
    return candidate_source.value if isinstance(candidate_source, TrialSource) else candidate_source


def _normalize_stage(target_stage: PromotionStage | str) -> str:
    return target_stage.value if isinstance(target_stage, PromotionStage) else target_stage


def _json_copy(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    normalized = json.loads(json.dumps(payload))
    if not isinstance(normalized, dict):
        raise ValueError("Expected a JSON object payload")
    return {str(key): value for key, value in normalized.items()}


class ExperimentTrialLedger:
    """File-backed ledger for trials and promotion evidence."""

    def __init__(self, registry_dir: Path | str = "registry") -> None:
        self.registry_dir = Path(registry_dir)
        self.ledger_dir = self.registry_dir / "trial_ledger"
        self.trials_dir = self.ledger_dir / "trials"
        self.promotions_dir = self.ledger_dir / "promotions"

        for directory in (self.ledger_dir, self.trials_dir, self.promotions_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def record_trial(
        self,
        *,
        candidate_id: str,
        candidate_source: TrialSource | str,
        metrics: dict[str, Any],
        gate_report: dict[str, Any],
        gate_thresholds: dict[str, Any] | None = None,
        fingerprint: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Persist one evaluated trial and return its durable ID."""

        trial_id = self._next_id(self.trials_dir, "TRL")
        source_value = _normalize_source(candidate_source)
        global_trial_number = self.count_trials() + 1
        candidate_trial_number = len(self.list_trials(candidate_id=candidate_id)) + 1

        record = TrialRecord(
            trial_id=trial_id,
            candidate_id=candidate_id,
            candidate_source=source_value,
            global_trial_number=global_trial_number,
            candidate_trial_number=candidate_trial_number,
            evaluated_at=_utc_now(),
            metrics=_json_copy(metrics) or {},
            gate_report=_json_copy(gate_report) or {},
            gate_thresholds=_json_copy(gate_thresholds),
            fingerprint=_json_copy(fingerprint),
            metadata=_json_copy(metadata),
        )
        self._write_record(self.trials_dir / f"{trial_id}.json", record.__dict__)
        return trial_id

    def get_trial(self, trial_id: str) -> dict[str, Any]:
        """Load a trial record by durable ID."""

        path = self.trials_dir / f"{trial_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Trial record not found: {trial_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_trials(
        self,
        *,
        candidate_id: str | None = None,
        candidate_source: TrialSource | str | None = None,
    ) -> list[dict[str, Any]]:
        """List persisted trial records, optionally filtered."""

        source_value = (
            _normalize_source(candidate_source)
            if candidate_source is not None
            else None
        )
        results: list[dict[str, Any]] = []
        for path in sorted(self.trials_dir.glob("TRL-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if candidate_id is not None and data.get("candidate_id") != candidate_id:
                continue
            if source_value is not None and data.get("candidate_source") != source_value:
                continue
            results.append(data)
        return results

    def count_trials(
        self,
        *,
        candidate_source: TrialSource | str | None = None,
    ) -> int:
        """Return the total durable trial count."""

        return len(self.list_trials(candidate_source=candidate_source))

    def record_promotion_evidence(
        self,
        *,
        candidate_id: str,
        candidate_source: TrialSource | str,
        trial_id: str,
        target_stage: PromotionStage | str,
        hypothesis_id: str,
        approved_by: str = "system",
        notes: str = "",
        block_reason: str | None = None,
    ) -> str:
        """Persist a promotion decision tied to a specific durable trial."""

        if not hypothesis_id:
            raise ValueError("Promotion evidence requires a hypothesis_id")

        source_value = _normalize_source(candidate_source)
        target_stage_value = _normalize_stage(target_stage)
        trial = self.get_trial(trial_id)

        if trial.get("candidate_id") != candidate_id:
            raise ValueError(
                f"Trial {trial_id} belongs to {trial.get('candidate_id')}, not {candidate_id}"
            )
        if trial.get("candidate_source") != source_value:
            raise ValueError(
                f"Trial {trial_id} belongs to source {trial.get('candidate_source')}, "
                f"not {source_value}"
            )

        gate_report = _json_copy(trial.get("gate_report"))
        if gate_report is None:
            gate_report = {}

        eligible = bool(gate_report.get("all_passed"))
        effective_block_reason = block_reason
        if not eligible and effective_block_reason is None:
            effective_block_reason = "Candidate does not have passing gate evidence."
        if source_value == TrialSource.GENOME_SEARCH.value:
            eligible = False
            effective_block_reason = (
                effective_block_reason or GENOME_SEARCH_PROMOTION_BLOCK_REASON
            )

        evidence_id = self._next_id(self.promotions_dir, "PEV")
        record = PromotionEvidenceRecord(
            evidence_id=evidence_id,
            candidate_id=candidate_id,
            candidate_source=source_value,
            trial_id=trial_id,
            target_stage=target_stage_value,
            hypothesis_id=hypothesis_id,
            eligible=eligible,
            approved_at=_utc_now(),
            approved_by=approved_by,
            notes=notes,
            block_reason=effective_block_reason,
            metrics_summary=_json_copy(trial.get("metrics")) or {},
            gate_report=gate_report,
            global_trial_number=int(trial.get("global_trial_number", 0)),
            candidate_trial_number=int(trial.get("candidate_trial_number", 0)),
        )
        self._write_record(self.promotions_dir / f"{evidence_id}.json", record.__dict__)
        return evidence_id

    def get_promotion_evidence(self, evidence_id: str) -> dict[str, Any]:
        """Load a promotion evidence record by durable ID."""

        path = self.promotions_dir / f"{evidence_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Promotion evidence not found: {evidence_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_promotion_evidence(
        self,
        *,
        candidate_id: str | None = None,
        target_stage: PromotionStage | str | None = None,
        hypothesis_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List promotion evidence records, optionally filtered."""

        stage_value = _normalize_stage(target_stage) if target_stage is not None else None
        results: list[dict[str, Any]] = []
        for path in sorted(self.promotions_dir.glob("PEV-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if candidate_id is not None and data.get("candidate_id") != candidate_id:
                continue
            if stage_value is not None and data.get("target_stage") != stage_value:
                continue
            if hypothesis_id is not None and data.get("hypothesis_id") != hypothesis_id:
                continue
            results.append(data)
        return results

    def validate_promotion_evidence(
        self,
        evidence_id: str,
        *,
        target_stage: PromotionStage | str,
        hypothesis_id: str,
    ) -> dict[str, Any]:
        """Validate that evidence supports a specific promotion boundary."""

        evidence = self.get_promotion_evidence(evidence_id)
        target_stage_value = _normalize_stage(target_stage)

        if evidence.get("target_stage") != target_stage_value:
            raise ValueError(
                f"Promotion evidence {evidence_id} targets "
                f"{evidence.get('target_stage')}, not {target_stage_value}"
            )
        if evidence.get("hypothesis_id") != hypothesis_id:
            raise ValueError(
                f"Promotion evidence {evidence_id} is linked to "
                f"{evidence.get('hypothesis_id')}, not {hypothesis_id}"
            )
        if not bool(evidence.get("eligible")):
            block_reason = evidence.get("block_reason") or "Promotion evidence is blocked."
            raise ValueError(block_reason)
        return evidence

    def _next_id(self, directory: Path, prefix: str) -> str:
        existing = sorted(directory.glob(f"{prefix}-*.json"))
        if not existing:
            return f"{prefix}-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"{prefix}-{num:06d}"

    def _write_record(self, path: Path, record: dict[str, Any]) -> None:
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
