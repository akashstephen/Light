# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Strategy cemetery and resurrection engine.

Archives failed strategies with structured failure metadata.
Periodically scans for resurrection candidates when market conditions
change.  Mines failure patterns for meta-learning.

Architecture reference: Section 13.9 — Strategy Cemetery.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path


# ── Death Categories ─────────────────────────────────────────────────────────


class DeathCategory(Enum):
    """Structured reasons why a strategy died."""

    COST_KILLED = "cost_killed"
    REGIME_DEPENDENT = "regime_dependent"
    OVERFITTING = "overfitting"
    CAPACITY_LIMITED = "capacity_limited"
    CROWDED_OUT = "crowded_out"
    STRUCTURAL_CHANGE = "structural_change"
    DATA_QUALITY = "data_quality"
    INSUFFICIENT_LIQUIDITY = "insufficient_liquidity"
    OPERATIONAL_FAIL = "operational_fail"
    PERMANENTLY_DEAD = "permanently_dead"


class CemeteryStatus(Enum):
    """Status of a cemetery entry."""

    BURIED = "buried"
    RESURRECTED = "resurrected"
    PERMANENTLY_DEAD = "permanently_dead"


# ── Data Structures ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DeathReason:
    """Structured death reason with category-specific fields."""

    category: DeathCategory
    description: str
    gross_sharpe: float | None = None
    net_sharpe: float | None = None
    cost_breakeven_reduction_pct: float | None = None
    profitable_regime: str | None = None
    fatal_regime: str | None = None
    min_adv_required: float | None = None
    actual_adv: float | None = None
    data_issue: str | None = None


@dataclass(frozen=True)
class StrategyMetricsAtDeath:
    """Quantitative metrics captured at time of death."""

    gross_sharpe: float = 0.0
    net_sharpe: float = 0.0
    max_drawdown: float = 0.0
    profit_factor: float = 0.0
    avg_holding_period: float = 0.0
    annual_turnover: float = 0.0
    n_parameters: int = 0
    n_trades: int = 0


@dataclass(frozen=True)
class ResurrectionCondition:
    """A condition that, if met, may justify resurrecting a strategy."""

    condition_type: str
    description: str
    check_expression: str
    trigger_data: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResurrectionCandidate:
    """A strategy eligible for resurrection with confidence score."""

    cemetery_id: str
    strategy_id: str
    strategy_name: str
    death_category: str
    conditions_met: tuple[str, ...]
    confidence: float
    recommended_action: str


@dataclass(frozen=True)
class FailurePatternReport:
    """Results of mining the cemetery for failure patterns."""

    sufficient_data: bool
    total_buried: int = 0
    death_category_distribution: dict[str, int] = field(default_factory=dict)
    family_death_rates: dict[str, int] = field(default_factory=dict)
    avg_cost_drag: float = 0.0
    most_common_death: str | None = None
    recommendations: tuple[str, ...] = ()


# ── Cemetery Engine ──────────────────────────────────────────────────────────

MAX_RESURRECTION_ATTEMPTS = 3
MIN_ENTRIES_FOR_PATTERN_MINING = 10


class StrategyCemetery:
    """Archives failed strategies with structured failure metadata.

    Stores entries as JSON files in ``registry/cemetery/``.
    Provides resurrection scanning and failure pattern mining.
    """

    def __init__(self, registry_dir: Path | str = "registry") -> None:
        from pathlib import Path as _Path

        self.registry_dir = _Path(registry_dir)
        self.cemetery_dir = self.registry_dir / "cemetery"
        self.cemetery_dir.mkdir(parents=True, exist_ok=True)

    # ── Burial ───────────────────────────────────────────────────────────

    def bury(
        self,
        strategy_id: str,
        strategy_name: str,
        strategy_family: str,
        hypothesis_id: str,
        death_reason: DeathReason,
        metrics_at_death: StrategyMetricsAtDeath,
        postmortem: str,
        genome: dict[str, Any] | None = None,
    ) -> str:
        """Archive a strategy that has been retired or rejected.

        Returns:
            cemetery_id (e.g. ``"CEM-000001"``)

        Raises:
            ValueError: If *strategy_id* is empty.
        """
        if not strategy_id:
            raise ValueError("strategy_id must not be empty")

        cemetery_id = self._next_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        conditions = self._compute_resurrection_conditions(death_reason)

        record: dict[str, Any] = {
            "cemetery_id": cemetery_id,
            "strategy_id": strategy_id,
            "strategy_name": strategy_name,
            "strategy_family": strategy_family,
            "hypothesis_id": hypothesis_id,
            "genome": genome,
            "death_date": now,
            "death_reason": {
                "category": death_reason.category.value,
                "description": death_reason.description,
                "gross_sharpe": death_reason.gross_sharpe,
                "net_sharpe": death_reason.net_sharpe,
                "cost_breakeven_reduction_pct": death_reason.cost_breakeven_reduction_pct,
                "profitable_regime": death_reason.profitable_regime,
                "fatal_regime": death_reason.fatal_regime,
                "min_adv_required": death_reason.min_adv_required,
                "actual_adv": death_reason.actual_adv,
                "data_issue": death_reason.data_issue,
            },
            "metrics_at_death": {
                "gross_sharpe": metrics_at_death.gross_sharpe,
                "net_sharpe": metrics_at_death.net_sharpe,
                "max_drawdown": metrics_at_death.max_drawdown,
                "profit_factor": metrics_at_death.profit_factor,
                "avg_holding_period": metrics_at_death.avg_holding_period,
                "annual_turnover": metrics_at_death.annual_turnover,
                "n_parameters": metrics_at_death.n_parameters,
                "n_trades": metrics_at_death.n_trades,
            },
            "postmortem": postmortem,
            "resurrection_conditions": [
                {
                    "condition_type": c.condition_type,
                    "description": c.description,
                    "check_expression": c.check_expression,
                    "trigger_data": list(c.trigger_data),
                }
                for c in conditions
            ],
            "last_resurrection_check": None,
            "resurrection_attempts": 0,
            "status": CemeteryStatus.BURIED.value,
        }

        path = self.cemetery_dir / f"{cemetery_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return cemetery_id

    # ── Read ─────────────────────────────────────────────────────────────

    def get_entry(self, cemetery_id: str) -> dict[str, Any]:
        """Load a cemetery entry by ID.

        Raises:
            FileNotFoundError: If *cemetery_id* does not exist.
        """
        path = self.cemetery_dir / f"{cemetery_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Cemetery entry not found: {cemetery_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_entries(
        self, status: CemeteryStatus | None = None
    ) -> list[dict[str, Any]]:
        """List all cemetery entries, optionally filtered by status."""
        results: list[dict[str, Any]] = []
        for path in sorted(self.cemetery_dir.glob("CEM-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if status is None or data.get("status") == status.value:
                results.append(data)
        return results

    # ── Resurrection Scanning ────────────────────────────────────────────

    def scan_for_resurrection(
        self,
        current_conditions: dict[str, Any],
    ) -> list[ResurrectionCandidate]:
        """Scan the cemetery for strategies whose conditions may now be met.

        Args:
            current_conditions: Dict describing current market state.
                Keys checked: ``cost_reduction_pct``, ``current_regime``,
                ``instrument_adv``, ``data_quality_score``.

        Returns:
            Sorted list of candidates (highest confidence first).
        """
        candidates: list[ResurrectionCandidate] = []

        for entry in self.list_entries(status=CemeteryStatus.BURIED):
            if entry["resurrection_attempts"] >= MAX_RESURRECTION_ATTEMPTS:
                continue

            met_conditions: list[str] = []
            death_cat = entry["death_reason"]["category"]

            for cond in entry.get("resurrection_conditions", []):
                if self._check_condition(cond, current_conditions, entry):
                    met_conditions.append(cond["condition_type"])

            if met_conditions:
                confidence = self._compute_confidence(
                    met_conditions, entry, current_conditions
                )
                candidates.append(
                    ResurrectionCandidate(
                        cemetery_id=entry["cemetery_id"],
                        strategy_id=entry["strategy_id"],
                        strategy_name=entry["strategy_name"],
                        death_category=death_cat,
                        conditions_met=tuple(met_conditions),
                        confidence=confidence,
                        recommended_action="RE-BACKTEST with current data and cost model",
                    )
                )

        # Update last_resurrection_check for all scanned entries
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for entry in self.list_entries(status=CemeteryStatus.BURIED):
            entry["last_resurrection_check"] = now
            path = self.cemetery_dir / f"{entry['cemetery_id']}.json"
            path.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")

        candidates.sort(key=lambda c: c.confidence, reverse=True)
        return candidates

    def record_resurrection_attempt(
        self, cemetery_id: str, *, success: bool
    ) -> dict[str, Any]:
        """Record a resurrection attempt outcome.

        If successful, status becomes RESURRECTED.
        If failed and attempts >= 3, status becomes PERMANENTLY_DEAD.

        Raises:
            FileNotFoundError: If *cemetery_id* does not exist.
            ValueError: If entry is not in BURIED status.
        """
        entry = self.get_entry(cemetery_id)

        if entry["status"] != CemeteryStatus.BURIED.value:
            raise ValueError(
                f"Can only attempt resurrection on BURIED entries, "
                f"got {entry['status']}"
            )

        entry["resurrection_attempts"] += 1

        if success:
            entry["status"] = CemeteryStatus.RESURRECTED.value
        elif entry["resurrection_attempts"] >= MAX_RESURRECTION_ATTEMPTS:
            entry["status"] = CemeteryStatus.PERMANENTLY_DEAD.value

        path = self.cemetery_dir / f"{cemetery_id}.json"
        path.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")
        return entry

    # ── Pattern Mining ───────────────────────────────────────────────────

    def mine_failure_patterns(self) -> FailurePatternReport:
        """Analyse the cemetery for systematic failure patterns.

        Requires at least 10 entries to produce meaningful results.
        """
        entries = self.list_entries()
        if len(entries) < MIN_ENTRIES_FOR_PATTERN_MINING:
            return FailurePatternReport(
                sufficient_data=False, total_buried=len(entries)
            )

        death_cats: list[str] = []
        families: list[str] = []
        cost_drags: list[float] = []

        for e in entries:
            cat = e["death_reason"]["category"]
            death_cats.append(cat)
            families.append(e.get("strategy_family", "unknown"))

            metrics = e.get("metrics_at_death", {})
            gross = metrics.get("gross_sharpe", 0)
            net = metrics.get("net_sharpe", 0)
            cost_drags.append(gross - net)

        cat_dist = dict(Counter(death_cats))
        fam_dist = dict(Counter(families))
        avg_drag = sum(cost_drags) / len(cost_drags) if cost_drags else 0.0

        cat_counter = Counter(death_cats)
        most_common = cat_counter.most_common(1)[0][0] if cat_counter else None

        recommendations = self._generate_recommendations(
            cat_dist, fam_dist, avg_drag, entries
        )

        return FailurePatternReport(
            sufficient_data=True,
            total_buried=len(entries),
            death_category_distribution=cat_dist,
            family_death_rates=fam_dist,
            avg_cost_drag=round(avg_drag, 4),
            most_common_death=most_common,
            recommendations=tuple(recommendations),
        )

    # ── Internal ─────────────────────────────────────────────────────────

    def _next_id(self) -> str:
        """Auto-increment: CEM-000001, CEM-000002, ..."""
        existing = sorted(self.cemetery_dir.glob("CEM-*.json"))
        if not existing:
            return "CEM-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"CEM-{num:06d}"

    def _compute_resurrection_conditions(
        self, death_reason: DeathReason
    ) -> list[ResurrectionCondition]:
        conditions: list[ResurrectionCondition] = []
        cat = death_reason.category

        if cat == DeathCategory.COST_KILLED:
            pct = death_reason.cost_breakeven_reduction_pct or 20.0
            conditions.append(
                ResurrectionCondition(
                    condition_type="COST_REDUCTION",
                    description=(
                        f"Needs {pct:.0f}% cost reduction to be viable"
                    ),
                    check_expression=f"cost_reduction_pct >= {pct}",
                    trigger_data=("cost_model_update", "stt_rate_change"),
                )
            )
        elif cat == DeathCategory.REGIME_DEPENDENT:
            regime = death_reason.profitable_regime or "unknown"
            conditions.append(
                ResurrectionCondition(
                    condition_type="REGIME_RETURN",
                    description=(
                        f"Strategy worked in regime '{regime}'. "
                        f"Check if regime has returned."
                    ),
                    check_expression=f"current_regime == '{regime}'",
                    trigger_data=("regime_classifier_output",),
                )
            )
        elif cat == DeathCategory.INSUFFICIENT_LIQUIDITY:
            min_adv = death_reason.min_adv_required or 0
            conditions.append(
                ResurrectionCondition(
                    condition_type="LIQUIDITY_IMPROVEMENT",
                    description=f"Needs ADV > {min_adv}",
                    check_expression=f"instrument_adv > {min_adv}",
                    trigger_data=("instrument_adv_update",),
                )
            )
        elif cat == DeathCategory.DATA_QUALITY:
            conditions.append(
                ResurrectionCondition(
                    condition_type="DATA_FIX",
                    description="Strategy failed due to data issue. Retry with clean data.",
                    check_expression="data_quality_score > 0.95",
                    trigger_data=("data_quality_report",),
                )
            )
        elif cat == DeathCategory.OVERFITTING:
            conditions.append(
                ResurrectionCondition(
                    condition_type="SIMPLIFICATION",
                    description="Was overfit. May work with fewer parameters.",
                    check_expression="simplified_variant_available",
                    trigger_data=("manual_review",),
                )
            )
        elif cat == DeathCategory.OPERATIONAL_FAIL:
            conditions.append(
                ResurrectionCondition(
                    condition_type="INFRA_FIX",
                    description="Failed due to infrastructure. Retry after fix.",
                    check_expression="infra_issue_resolved",
                    trigger_data=("infra_status",),
                )
            )

        return conditions

    def _check_condition(
        self,
        cond: dict[str, Any],
        current: dict[str, Any],
        entry: dict[str, Any],
    ) -> bool:
        cond_type = cond.get("condition_type", "")

        if cond_type == "COST_REDUCTION":
            threshold = entry["death_reason"].get("cost_breakeven_reduction_pct")
            if threshold is None:
                threshold = 20.0
            return bool(current.get("cost_reduction_pct", 0) >= threshold)
        if cond_type == "REGIME_RETURN":
            return bool(
                current.get("current_regime") == entry["death_reason"].get(
                    "profitable_regime"
                )
            )
        if cond_type == "LIQUIDITY_IMPROVEMENT":
            return bool(
                current.get("instrument_adv", 0) > (
                    entry["death_reason"].get("min_adv_required", float("inf"))
                )
            )
        if cond_type == "DATA_FIX":
            return bool(current.get("data_quality_score", 0) > 0.95)
        if cond_type == "SIMPLIFICATION":
            return bool(current.get("simplified_variant_available", False))
        if cond_type == "INFRA_FIX":
            return bool(current.get("infra_issue_resolved", False))

        return False

    def _compute_confidence(
        self,
        met_conditions: list[str],
        entry: dict[str, Any],
        current: dict[str, Any],
    ) -> float:
        """Bayesian resurrection confidence.

        Uses death-category-specific base rates as prior, then updates
        with likelihood ratios for each met condition.
        """
        base_rates: dict[str, float] = {
            "cost_killed": 0.40,
            "regime_dependent": 0.30,
            "crowded_out": 0.25,
            "capacity_limited": 0.20,
            "overfitting": 0.05,
            "structural_change": 0.10,
            "data_quality": 0.15,
            "insufficient_liquidity": 0.15,
            "operational_fail": 0.20,
            "permanently_dead": 0.01,
        }
        condition_lr: dict[str, float] = {
            "COST_REDUCTION": 3.0,
            "REGIME_RETURN": 2.5,
            "CORRELATION_CHANGE": 2.0,
            "VOLATILITY_CHANGE": 1.5,
            "LIQUIDITY_IMPROVEMENT": 2.0,
            "DATA_FIX": 1.8,
        }

        death_cat = entry.get("death_reason", {}).get("category", "")
        prior = base_rates.get(death_cat, 0.15)
        odds = prior / (1.0 - prior)

        for cond in met_conditions:
            lr = condition_lr.get(cond, 1.2)
            odds *= lr

        # Penalty for failed resurrection attempts
        attempts = entry.get("resurrection_attempts", 0)
        odds *= 0.7 ** attempts

        # Sharpe evidence as likelihood ratio
        metrics = entry.get("metrics_at_death", {})
        gross_sharpe = float(metrics.get("gross_sharpe", 0))
        if gross_sharpe > 1.0:
            odds *= 2.0
        elif gross_sharpe > 0.5:
            odds *= 1.3

        confidence = odds / (1.0 + odds)
        return float(max(0.0, min(1.0, confidence)))

    def _generate_recommendations(
        self,
        cat_dist: dict[str, int],
        fam_dist: dict[str, int],
        avg_drag: float,
        entries: list[dict[str, Any]],
    ) -> list[str]:
        recs: list[str] = []
        total = sum(cat_dist.values())

        cost_pct = cat_dist.get(DeathCategory.COST_KILLED.value, 0) / max(total, 1)
        if cost_pct > 0.5:
            recs.append(
                f"{cost_pct:.0%} of deaths are cost-killed. "
                "Review cost assumptions or focus on lower-frequency strategies."
            )

        if avg_drag > 0.5:
            recs.append(
                f"Average cost drag at death is {avg_drag:.2f} Sharpe units. "
                "Cost model may be too optimistic."
            )

        # Check for over-represented families
        for family, count in fam_dist.items():
            if count >= 5 and count / max(total, 1) > 0.4:
                recs.append(
                    f"'{family}' strategies die frequently ({count}/{total}). "
                    "Consider reducing hypothesis generation for this family."
                )

        # Check parameter complexity
        high_param = sum(
            1
            for e in entries
            if e.get("metrics_at_death", {}).get("n_parameters", 0) > 6
        )
        if high_param / max(len(entries), 1) > 0.5:
            recs.append(
                "Over 50% of dead strategies have >6 parameters. "
                "Enforce simpler hypothesis designs."
            )

        return recs
