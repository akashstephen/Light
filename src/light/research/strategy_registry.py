# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Strategy registry — tracks strategy lifecycle from research to live.

Each strategy links to a promoted hypothesis and has its own lifecycle:
research → paper → live → scaling → degrading → retired
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from light.core.types import StrategyLifecycle
from light.research.trial_ledger import ExperimentTrialLedger, PromotionStage

if TYPE_CHECKING:
    from pathlib import Path

# Valid lifecycle transitions
VALID_TRANSITIONS: dict[StrategyLifecycle, list[StrategyLifecycle]] = {
    StrategyLifecycle.RESEARCH: [StrategyLifecycle.PAPER],
    StrategyLifecycle.PAPER: [StrategyLifecycle.LIVE],
    StrategyLifecycle.LIVE: [StrategyLifecycle.SCALING, StrategyLifecycle.DEGRADING],
    StrategyLifecycle.SCALING: [StrategyLifecycle.DEGRADING],
    StrategyLifecycle.DEGRADING: [StrategyLifecycle.RETIRED, StrategyLifecycle.LIVE],
    StrategyLifecycle.RETIRED: [],  # Terminal
}


class StrategyRegistry:
    """Manages strategy JSON files in registry/strategies/."""

    def __init__(self, registry_dir: Path | str = "registry") -> None:
        from pathlib import Path as _Path

        self.registry_dir = _Path(registry_dir)
        self.strategies_dir = self.registry_dir / "strategies"
        self.strategies_dir.mkdir(parents=True, exist_ok=True)
        self.trial_ledger = ExperimentTrialLedger(self.registry_dir)

    def create_strategy(
        self,
        hypothesis_id: str,
        strategy_class: str,
        config: dict[str, Any],
        author: str = "system",
        capital_allocation: float = 0.0,
    ) -> str:
        """Create a new strategy entry.

        Args:
            hypothesis_id: ID of the promoted hypothesis (e.g. "HYP-000001")
            strategy_class: Python class path
            config: Strategy-specific configuration parameters
            author: Who created this strategy
            capital_allocation: Initial capital allocation (INR)

        Returns:
            strategy_id (e.g. ``"STR-000001"``)

        Raises:
            ValueError: If *hypothesis_id* does not start with ``"HYP-"``.
        """
        if not hypothesis_id.startswith("HYP-"):
            raise ValueError(
                f"hypothesis_id must start with 'HYP-', got '{hypothesis_id}'"
            )

        strategy_id = self._next_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "strategy_id": strategy_id,
            "hypothesis_id": hypothesis_id,
            "lifecycle": StrategyLifecycle.RESEARCH.value,
            "strategy_class": strategy_class,
            "config": config,
            "capital_allocation": capital_allocation,
            "promotion_evidence": {"paper": None, "live": None},
            "deployment_date": None,
            "created_at": now,
            "updated_at": now,
            "author": author,
            "notes": "",
        }

        path = self.strategies_dir / f"{strategy_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return strategy_id

    def get_strategy(self, strategy_id: str) -> dict[str, Any]:
        """Load strategy by ID.

        Raises:
            FileNotFoundError: If no file matches *strategy_id*.
        """
        path = self.strategies_dir / f"{strategy_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Strategy not found: {strategy_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_strategies(
        self, lifecycle: StrategyLifecycle | None = None
    ) -> list[dict[str, Any]]:
        """List all strategies, optionally filtered by lifecycle stage."""
        results: list[dict[str, Any]] = []
        for path in sorted(self.strategies_dir.glob("STR-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if lifecycle is None or data.get("lifecycle") == lifecycle.value:
                results.append(data)
        return results

    def transition_lifecycle(
        self,
        strategy_id: str,
        new_stage: StrategyLifecycle,
        *,
        promotion_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        """Move strategy to new lifecycle stage.  Validates transition.

        Sets ``deployment_date`` when transitioning to LIVE.

        Raises:
            ValueError: If transition is not allowed.
        """
        data = self.get_strategy(strategy_id)
        current = StrategyLifecycle(data["lifecycle"])

        if not self._can_transition(current, new_stage):
            raise ValueError(
                f"Cannot transition from {current.value} to {new_stage.value}"
            )

        if new_stage == StrategyLifecycle.PAPER:
            promotion_evidence_id = self._validate_promotion(
                data,
                stage=PromotionStage.PAPER,
                promotion_evidence_id=promotion_evidence_id,
            )
            data["promotion_evidence"]["paper"] = promotion_evidence_id
        elif new_stage == StrategyLifecycle.LIVE:
            promotion_evidence_id = self._validate_promotion(
                data,
                stage=PromotionStage.LIVE,
                promotion_evidence_id=promotion_evidence_id,
            )
            data["promotion_evidence"]["live"] = promotion_evidence_id

        data["lifecycle"] = new_stage.value
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        data["updated_at"] = now

        if new_stage == StrategyLifecycle.LIVE and data.get("deployment_date") is None:
            data["deployment_date"] = now

        path = self.strategies_dir / f"{strategy_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data

    def update_capital(
        self, strategy_id: str, new_allocation: float
    ) -> dict[str, Any]:
        """Update capital allocation for a strategy."""
        data = self.get_strategy(strategy_id)
        data["capital_allocation"] = new_allocation
        data["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        path = self.strategies_dir / f"{strategy_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data

    def _can_transition(
        self, current: StrategyLifecycle, target: StrategyLifecycle
    ) -> bool:
        """Check if a lifecycle transition is valid."""
        return target in VALID_TRANSITIONS.get(current, [])

    def _validate_promotion(
        self,
        data: dict[str, Any],
        *,
        stage: PromotionStage,
        promotion_evidence_id: str | None,
    ) -> str:
        stage_key = stage.value
        promotion_evidence = data.get("promotion_evidence")
        if not isinstance(promotion_evidence, dict):
            promotion_evidence = {"paper": None, "live": None}
            data["promotion_evidence"] = promotion_evidence

        selected_evidence_id = promotion_evidence_id or promotion_evidence.get(stage_key)
        if not isinstance(selected_evidence_id, str) or not selected_evidence_id:
            raise ValueError(
                f"Transition to {stage.value} requires promotion evidence"
            )

        self.trial_ledger.validate_promotion_evidence(
            selected_evidence_id,
            target_stage=stage,
            hypothesis_id=str(data["hypothesis_id"]),
        )
        return selected_evidence_id

    def _next_id(self) -> str:
        """Auto-increment: STR-000001, STR-000002, …"""
        existing = sorted(self.strategies_dir.glob("STR-*.json"))
        if not existing:
            return "STR-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"STR-{num:06d}"
