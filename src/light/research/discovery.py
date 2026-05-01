# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Hypothesis discovery engine — autonomous hypothesis generation.

Adapts the Karpathy autoresearch pattern: propose hypothesis, run
fixed-budget experiment against immutable evaluation harness, keep or
discard.  Seven generators produce candidates; a priority ranker
determines the testing order.

Architecture reference: Section 5 — Hypothesis Discovery Engine.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from light.backtest.walk_forward import deflated_sharpe_ratio
from light.research.trial_ledger import (
    ExperimentTrialLedger,
    PromotionStage,
    TrialSource,
)

if TYPE_CHECKING:
    from pathlib import Path


# ── Enums ────────────────────────────────────────────────────────────────────


class HypothesisSource(Enum):
    """Which generator created the hypothesis."""

    HUMAN = "human"
    RECOMBINATOR = "recombinator"
    MUTATION_ENGINE = "mutation_engine"
    ANOMALY_SCANNER = "anomaly_scanner"
    POSTMORTEM_ANALYZER = "postmortem_analyzer"
    REGIME_DETECTOR = "regime_detector"
    LLM_AGENT = "llm_agent"


class Mechanism(Enum):
    """Hypothesised economic mechanism."""

    RISK_PREMIUM = "risk_premium"
    BEHAVIORAL = "behavioral"
    STRUCTURAL = "structural"
    MICROSTRUCTURE = "microstructure"
    FLOW = "flow"
    STATISTICAL = "statistical"
    UNKNOWN = "unknown"


class DiscoveryStatus(Enum):
    """Lifecycle status for a discovered hypothesis."""

    REGISTERED = "registered"
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    PROMOTED_PAPER = "promoted_paper"
    PROMOTED_LIVE = "promoted_live"
    PAUSED = "paused"
    RETIRED = "retired"
    ARCHIVED = "archived"


VALID_TRANSITIONS: dict[DiscoveryStatus, list[DiscoveryStatus]] = {
    DiscoveryStatus.REGISTERED: [DiscoveryStatus.QUEUED],
    DiscoveryStatus.QUEUED: [DiscoveryStatus.RUNNING],
    DiscoveryStatus.RUNNING: [
        DiscoveryStatus.PASSED,
        DiscoveryStatus.FAILED,
    ],
    DiscoveryStatus.PASSED: [DiscoveryStatus.PROMOTED_PAPER],
    DiscoveryStatus.FAILED: [DiscoveryStatus.ARCHIVED],
    DiscoveryStatus.PROMOTED_PAPER: [
        DiscoveryStatus.PROMOTED_LIVE,
        DiscoveryStatus.FAILED,
    ],
    DiscoveryStatus.PROMOTED_LIVE: [
        DiscoveryStatus.PAUSED,
        DiscoveryStatus.RETIRED,
    ],
    DiscoveryStatus.PAUSED: [
        DiscoveryStatus.PROMOTED_LIVE,
        DiscoveryStatus.RETIRED,
    ],
    DiscoveryStatus.RETIRED: [DiscoveryStatus.ARCHIVED],
    DiscoveryStatus.ARCHIVED: [DiscoveryStatus.QUEUED],  # resurrection
}


# ── Data Structures ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GateThresholds:
    """Immutable gate thresholds for hypothesis evaluation."""

    min_sharpe_after_costs: float = 0.5
    max_drawdown: float = 0.20
    min_profit_factor: float = 1.2
    min_worst_regime_sharpe: float = 0.3
    max_param_sensitivity_cv: float = 0.30
    min_trades_for_significance: int = 100
    min_effective_oos_windows: int = 3
    min_deflated_sharpe: float = 0.95


@dataclass(frozen=True)
class GateResult:
    """Outcome of evaluating one hypothesis against all gates."""

    sharpe_gate: bool
    drawdown_gate: bool
    profit_factor_gate: bool
    regime_gate: bool
    stability_gate: bool
    significance_gate: bool
    walk_forward_gate: bool
    deflated_sharpe: float
    failure_reasons: tuple[str, ...] = ()

    @property
    def all_passed(self) -> bool:
        return (
            self.sharpe_gate
            and self.drawdown_gate
            and self.profit_factor_gate
            and self.regime_gate
            and self.stability_gate
            and self.significance_gate
            and self.walk_forward_gate
        )


@dataclass(frozen=True)
class ExperimentFingerprint:
    """Deterministic fingerprint for exact reproducibility."""

    hypothesis_id: str
    hypothesis_version: int
    git_commit: str
    data_version: str
    cost_model_version: str
    gate_thresholds_version: str
    random_seed: int

    def to_hash(self) -> str:
        content = json.dumps(
            {
                "hypothesis_id": self.hypothesis_id,
                "hypothesis_version": self.hypothesis_version,
                "git_commit": self.git_commit,
                "data_version": self.data_version,
                "cost_model_version": self.cost_model_version,
                "gate_thresholds_version": self.gate_thresholds_version,
                "random_seed": self.random_seed,
            },
            sort_keys=True,
        )
        return hashlib.sha256(content.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class BacktestMetricsSummary:
    """Lightweight metrics summary for gate evaluation."""

    sharpe_after_costs: float = 0.0
    max_drawdown: float = 0.0
    profit_factor: float = 0.0
    worst_regime_sharpe: float = 0.0
    param_sensitivity_cv: float = 0.0
    n_trades: int = 0
    passes_walk_forward: bool = False
    effective_oos_windows: int = 0
    n_strategies_tested: int = 1
    n_observations: int = 0
    return_skewness: float = 0.0
    return_kurtosis: float = 3.0
    deflated_sharpe: float | None = None


# ── Anti-Garbage Controls ────────────────────────────────────────────────────


@dataclass(frozen=True)
class ResearchBudget:
    """Controls to prevent combinatorial hypothesis explosion."""

    max_candidates_per_cycle: int = 500
    max_queued_after_filter: int = 50
    max_queue_size: int = 200
    max_parameters: int = 8
    max_mutation_depth: int = 5
    max_new_per_day: int = 50
    max_oos_tests_per_month: int = 10
    staleness_expiry_days: int = 90
    dedup_similarity_threshold: float = 0.85


# ── Factor Library ───────────────────────────────────────────────────────────

FACTOR_LIBRARY: dict[str, str] = {
    "return_Nd": "close / close.shift(N) - 1",
    "sma_ratio": "close / close.rolling(N).mean()",
    "volatility_Nd": "close.pct_change().rolling(N).std()",
    "rsi_Nd": "rsi(close, N)",
    "atr_Nd": "atr(high, low, close, N)",
    "volume_ratio_Nd": "volume / volume.rolling(N).mean()",
    "obv_slope_Nd": "obv(close, volume).diff(N)",
    "rank_return_Nd": "rank(return_Nd)",
    "rank_volatility_Nd": "rank(volatility_Nd)",
    "sector_relative_return_Nd": "return_Nd - sector_return_Nd",
    "basis_annualized": "futures_basis_annualized",
    "india_vix": "india_vix",
    "put_call_ratio": "nifty_pcr_oi",
    "fii_net_position": "fii_index_futures_net",
    "pct_above_sma_Nd": "pct_stocks_above_sma(N)",
    "advance_decline_ratio": "advance_decline_ratio",
    "new_highs_lows": "new_52w_highs - new_52w_lows",
}

PARAMETER_GRID: dict[str, list[int]] = {
    "N": [5, 10, 20, 50, 100, 200],
}

# ── Source Credibility Weights ───────────────────────────────────────────────

SOURCE_WEIGHTS: dict[str, float] = {
    "human": 1.0,
    "postmortem_analyzer": 0.85,
    "mutation_engine": 0.70,
    "regime_detector": 0.70,
    "anomaly_scanner": 0.50,
    "llm_agent": 0.40,
    "recombinator": 0.25,
}

MECHANISM_BONUS: dict[str, float] = {
    "risk_premium": 1.0,
    "structural": 1.0,
    "behavioral": 0.9,
    "microstructure": 0.6,
    "flow": 0.5,
    "statistical": 0.2,
    "unknown": 0.1,
}

_DIM_WEIGHTS: dict[str, float] = {
    "source": 2.0,
    "mechanism": 1.0,
    "novelty": 3.0,
    "parsimony": 2.0,
    "cost_ok": 1.0,
    "exploitation": 1.0,
}


# ── Discovery Engine ─────────────────────────────────────────────────────────


_REQUIRED_MANIFEST_FIELDS: set[str] = {
    "hypothesis_text",
    "signal_definition",
    "entry_rule",
    "exit_rule",
    "instrument_universe",
}


def _serialize_gate_result(gate_result: GateResult) -> dict[str, Any]:
    payload = asdict(gate_result)
    payload["all_passed"] = gate_result.all_passed
    return payload


def _serialize_fingerprint(
    fingerprint: ExperimentFingerprint | None,
) -> dict[str, Any] | None:
    if fingerprint is None:
        return None
    payload = asdict(fingerprint)
    payload["fingerprint_hash"] = fingerprint.to_hash()
    return payload


class HypothesisDiscoveryEngine:
    """Autonomous hypothesis generation and evaluation pipeline.

    Manages discovery manifests as JSON files in ``registry/discovery/``.
    Provides 7 generator methods, priority ranking, deduplication,
    and gate evaluation.
    """

    def __init__(
        self,
        registry_dir: Path | str = "registry",
        gates: GateThresholds | None = None,
        budget: ResearchBudget | None = None,
        trial_ledger: ExperimentTrialLedger | None = None,
    ) -> None:
        from pathlib import Path as _Path

        self.registry_dir = _Path(registry_dir)
        self.discovery_dir = self.registry_dir / "discovery"
        self.discovery_dir.mkdir(parents=True, exist_ok=True)
        self.gates = gates or GateThresholds()
        self.budget = budget or ResearchBudget()
        self.trial_ledger = trial_ledger or ExperimentTrialLedger(self.registry_dir)

    # ── Registration ─────────────────────────────────────────────────────

    def register_hypothesis(self, manifest: dict[str, Any]) -> str:
        """Register a new hypothesis manifest.

        Returns:
            discovery_id (e.g. ``"DSC-000001"``)

        Raises:
            ValueError: If required fields are missing.
        """
        missing = _REQUIRED_MANIFEST_FIELDS - set(manifest.keys())
        if missing:
            raise ValueError(f"Missing required fields: {', '.join(sorted(missing))}")

        discovery_id = self._next_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "discovery_id": discovery_id,
            "status": DiscoveryStatus.REGISTERED.value,
            "created_at": now,
            "updated_at": now,
            "priority_score": 0.0,
            "trial_count": 0,
            "latest_trial_id": None,
            "latest_passing_trial_id": None,
            "latest_trialed_at": None,
            "latest_gate_report": None,
            "latest_metrics": None,
            "promotion_evidence_ids": [],
            "latest_promotion_evidence_id": None,
            "parent_ids": manifest.get("parent_ids", []),
            **{
                k: v
                for k, v in manifest.items()
                if k not in ("discovery_id", "status", "created_at", "updated_at")
            },
        }

        path = self.discovery_dir / f"{discovery_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return discovery_id

    def get_hypothesis(self, discovery_id: str) -> dict[str, Any]:
        """Load a discovery hypothesis by ID.

        Raises:
            FileNotFoundError: If *discovery_id* does not exist.
        """
        path = self.discovery_dir / f"{discovery_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Discovery hypothesis not found: {discovery_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_hypotheses(
        self, status: DiscoveryStatus | None = None
    ) -> list[dict[str, Any]]:
        """List all discovery hypotheses, optionally filtered by status."""
        results: list[dict[str, Any]] = []
        for path in sorted(self.discovery_dir.glob("DSC-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if status is None or data.get("status") == status.value:
                results.append(data)
        return results

    # ── Status Transitions ───────────────────────────────────────────────

    def transition_status(
        self, discovery_id: str, new_status: DiscoveryStatus
    ) -> dict[str, Any]:
        """Transition hypothesis to new status.

        Raises:
            ValueError: If the transition is not valid.
        """
        data = self.get_hypothesis(discovery_id)
        current = DiscoveryStatus(data["status"])

        allowed = VALID_TRANSITIONS.get(current, [])
        if new_status not in allowed:
            raise ValueError(
                f"Cannot transition from {current.value} to {new_status.value}"
            )

        data["status"] = new_status.value
        data["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        path = self.discovery_dir / f"{discovery_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data

    # ── Priority Ranking ─────────────────────────────────────────────────

    def compute_priority(self, manifest: dict[str, Any]) -> float:
        """Compute priority score using weighted geometric mean.

        All dimensions normalized to [0,1], then combined via geometric mean
        so weakness in ANY dimension reduces the overall score (non-compensatory).
        """
        source = manifest.get("source", manifest.get("author", "unknown"))
        if isinstance(source, dict):
            source = source.get("type", "unknown")
        source_dim = max(SOURCE_WEIGHTS.get(source, 0.1), 0.01)

        mechanism = manifest.get("mechanism", "unknown")
        mechanism_dim = max(MECHANISM_BONUS.get(mechanism, 0.1), 0.01)

        novelty_dim = max(min(float(manifest.get("novelty_score", 0.5)), 1.0), 0.01)

        n_params = float(manifest.get("n_parameters", 5))
        parsimony_dim = max(min(1.0 - n_params / 20.0, 1.0), 0.01)

        cost_dim = 1.0 if manifest.get("cost_feasible", True) else 0.1

        # Exploitation dimension
        exploit_dim = 0.5
        source_info = manifest.get("source", {})
        if isinstance(source_info, dict) and source_info.get("type") == "mutation":
            parent_status = source_info.get("parent_status", "")
            if parent_status in ("passed", "promoted_paper", "promoted_live"):
                exploit_dim = 1.0
            elif parent_status == "failed":
                parent_sharpe = float(source_info.get("parent_sharpe", 0))
                exploit_dim = 0.8 if parent_sharpe > 0.3 else 0.3

        dims = {
            "source": source_dim,
            "mechanism": mechanism_dim,
            "novelty": novelty_dim,
            "parsimony": parsimony_dim,
            "cost_ok": cost_dim,
            "exploitation": exploit_dim,
        }

        # Weighted geometric mean: exp(sum(w_i * log(d_i)) / sum(w_i))
        log_sum = sum(
            _DIM_WEIGHTS[k] * math.log(v) for k, v in dims.items()
        )
        total_w = sum(_DIM_WEIGHTS.values())
        geo_mean = math.exp(log_sum / total_w)

        return round(geo_mean * 100, 2)

    def rank_queue(self) -> list[dict[str, Any]]:
        """Rank all QUEUED hypotheses by priority score, highest first."""
        queued = self.list_hypotheses(status=DiscoveryStatus.QUEUED)
        for h in queued:
            h["priority_score"] = self.compute_priority(h)
        queued.sort(key=lambda h: h.get("priority_score", 0), reverse=True)
        return queued

    # ── Deduplication ────────────────────────────────────────────────────

    def find_similar(
        self, signal_formula: str, threshold: float | None = None
    ) -> list[dict[str, Any]]:
        """Find existing hypotheses with similar signal definitions.

        Uses Jaccard similarity on tokenised signal formula.
        """
        if threshold is None:
            threshold = self.budget.dedup_similarity_threshold

        tokens_new = self._tokenise(signal_formula)
        if not tokens_new:
            return []

        similar: list[dict[str, Any]] = []
        for hyp in self.list_hypotheses():
            sig = hyp.get("signal_definition", {})
            formula = sig if isinstance(sig, str) else sig.get("formula", "")
            tokens_existing = self._tokenise(formula)
            if not tokens_existing:
                continue

            sim = self._jaccard(tokens_new, tokens_existing)
            if sim >= threshold:
                similar.append(hyp)

        return similar

    # ── Gate Evaluation ──────────────────────────────────────────────────

    def evaluate_gates(self, metrics: BacktestMetricsSummary) -> GateResult:
        """Evaluate backtest metrics against immutable gates."""
        sharpe_gate = (
            metrics.sharpe_after_costs >= self.gates.min_sharpe_after_costs
        )
        drawdown_gate = metrics.max_drawdown <= self.gates.max_drawdown
        profit_factor_gate = (
            metrics.profit_factor >= self.gates.min_profit_factor
        )
        regime_gate = (
            metrics.worst_regime_sharpe >= self.gates.min_worst_regime_sharpe
        )
        stability_gate = (
            metrics.param_sensitivity_cv <= self.gates.max_param_sensitivity_cv
        )
        dsr = (
            metrics.deflated_sharpe
            if metrics.deflated_sharpe is not None
            else deflated_sharpe_ratio(
                observed_sr=metrics.sharpe_after_costs,
                n_strategies_tested=metrics.n_strategies_tested,
                n_observations=metrics.n_observations,
                skewness=metrics.return_skewness,
                kurtosis=metrics.return_kurtosis,
            )
        )
        significance_gate = (
            metrics.n_trades >= self.gates.min_trades_for_significance
            and dsr >= self.gates.min_deflated_sharpe
        )
        walk_forward_gate = (
            metrics.passes_walk_forward
            and metrics.effective_oos_windows
            >= self.gates.min_effective_oos_windows
        )
        failure_reasons: list[str] = []
        if not sharpe_gate:
            failure_reasons.append(
                "Sharpe after costs below immutable threshold"
            )
        if not drawdown_gate:
            failure_reasons.append("Max drawdown exceeds immutable threshold")
        if not profit_factor_gate:
            failure_reasons.append("Profit factor below immutable threshold")
        if not regime_gate:
            failure_reasons.append(
                "Worst-regime Sharpe below immutable threshold"
            )
        if not stability_gate:
            failure_reasons.append(
                "Parameter sensitivity exceeds immutable threshold"
            )
        if metrics.n_trades < self.gates.min_trades_for_significance:
            failure_reasons.append(
                "Insufficient trades for statistical significance"
            )
        if dsr < self.gates.min_deflated_sharpe:
            failure_reasons.append(
                f"Deflated Sharpe {dsr:.2%} below required "
                f"{self.gates.min_deflated_sharpe:.0%}"
            )
        if not metrics.passes_walk_forward:
            failure_reasons.append("Walk-forward validation did not pass")
        elif (
            metrics.effective_oos_windows
            < self.gates.min_effective_oos_windows
        ):
            failure_reasons.append(
                "Insufficient independent walk-forward windows"
            )

        return GateResult(
            sharpe_gate=sharpe_gate,
            drawdown_gate=drawdown_gate,
            profit_factor_gate=profit_factor_gate,
            regime_gate=regime_gate,
            stability_gate=stability_gate,
            significance_gate=significance_gate,
            walk_forward_gate=walk_forward_gate,
            deflated_sharpe=dsr,
            failure_reasons=tuple(failure_reasons),
        )

    # ── Generators ───────────────────────────────────────────────────────

    def generate_from_human(self, manifest: dict[str, Any]) -> str:
        """Generator 1: Human researcher submits a hypothesis."""
        manifest.setdefault("author", HypothesisSource.HUMAN.value)
        manifest.setdefault("source", {"type": "manual"})
        return self.register_hypothesis(manifest)

    def generate_from_recombinator(
        self,
        factors: list[str],
        operator: str = "AND",
        universe: str = "nifty_200",
    ) -> str:
        """Generator 2: Factor library recombinator.

        Combines 2-3 factors with a logical operator.

        Raises:
            ValueError: If more than 3 factors or fewer than 2.
        """
        if len(factors) < 2 or len(factors) > 3:
            raise ValueError("Recombinator requires 2-3 factors")

        formulas = []
        for f in factors:
            if f in FACTOR_LIBRARY:
                formulas.append(FACTOR_LIBRARY[f])
            else:
                formulas.append(f)

        signal = f" {operator} ".join(formulas)
        manifest: dict[str, Any] = {
            "hypothesis_text": f"Combined signal: {signal}",
            "author": HypothesisSource.RECOMBINATOR.value,
            "source": {"type": "recombination", "factors": factors},
            "mechanism": Mechanism.STATISTICAL.value,
            "signal_definition": {"formula": signal, "factors": factors},
            "entry_rule": {"condition": signal, "order_type": "market"},
            "exit_rule": {"condition": "signal_reversal", "max_holding_days": 20},
            "instrument_universe": {"type": "equity", "universe": universe},
        }
        return self.register_hypothesis(manifest)

    def generate_from_mutation(
        self,
        parent_id: str,
        mutation_type: str = "parameter_perturbation",
        overrides: dict[str, Any] | None = None,
    ) -> str:
        """Generator 3: Mutation engine — perturbs a parent hypothesis."""
        parent = self.get_hypothesis(parent_id)

        child_manifest: dict[str, Any] = {
            k: v
            for k, v in parent.items()
            if k
            not in (
                "discovery_id",
                "status",
                "created_at",
                "updated_at",
                "priority_score",
            )
        }

        child_manifest["author"] = HypothesisSource.MUTATION_ENGINE.value
        child_manifest["source"] = {
            "type": "mutation",
            "parent_hypothesis_id": parent_id,
            "mutation_type": mutation_type,
            "parent_status": parent.get("status", ""),
        }
        child_manifest["parent_ids"] = [parent_id]

        if overrides:
            child_manifest.update(overrides)

        return self.register_hypothesis(child_manifest)

    def generate_from_anomaly(
        self,
        anomaly_description: str,
        signal_formula: str,
        instrument_universe: str = "nifty_200",
    ) -> str:
        """Generator 4: Anomaly scanner — converts detected anomaly to hypothesis."""
        manifest: dict[str, Any] = {
            "hypothesis_text": f"Anomaly detected: {anomaly_description}",
            "author": HypothesisSource.ANOMALY_SCANNER.value,
            "source": {"type": "anomaly_scan", "description": anomaly_description},
            "mechanism": Mechanism.STATISTICAL.value,
            "signal_definition": {"formula": signal_formula},
            "entry_rule": {"condition": signal_formula, "order_type": "market"},
            "exit_rule": {"condition": "time_based", "max_holding_days": 10},
            "instrument_universe": {"type": "equity", "universe": instrument_universe},
        }
        return self.register_hypothesis(manifest)

    def generate_from_postmortem(
        self,
        original_id: str,
        lesson: str,
        simplified_signal: str,
    ) -> str:
        """Generator 5: Postmortem analyser — learns from failures."""
        manifest: dict[str, Any] = {
            "hypothesis_text": f"Postmortem insight: {lesson}",
            "author": HypothesisSource.POSTMORTEM_ANALYZER.value,
            "source": {
                "type": "postmortem",
                "original_hypothesis_id": original_id,
                "lesson": lesson,
            },
            "mechanism": Mechanism.UNKNOWN.value,
            "signal_definition": {"formula": simplified_signal},
            "entry_rule": {"condition": simplified_signal, "order_type": "market"},
            "exit_rule": {"condition": "signal_reversal", "max_holding_days": 15},
            "instrument_universe": {"type": "equity", "universe": "nifty_200"},
            "parent_ids": [original_id],
        }
        return self.register_hypothesis(manifest)

    def generate_from_regime_change(
        self,
        archived_id: str,
        new_regime: str,
    ) -> str:
        """Generator 6: Regime change detector — re-evaluate archived hypothesis."""
        try:
            archived = self.get_hypothesis(archived_id)
        except FileNotFoundError:
            archived = {}

        manifest: dict[str, Any] = {
            "hypothesis_text": (
                f"Regime changed to '{new_regime}'. Re-evaluating archived hypothesis."
            ),
            "author": HypothesisSource.REGIME_DETECTOR.value,
            "source": {
                "type": "regime_change",
                "archived_hypothesis_id": archived_id,
                "new_regime": new_regime,
            },
            "mechanism": archived.get("mechanism", Mechanism.UNKNOWN.value),
            "signal_definition": archived.get(
                "signal_definition", {"formula": "re_evaluate"}
            ),
            "entry_rule": archived.get(
                "entry_rule", {"condition": "re_evaluate", "order_type": "market"}
            ),
            "exit_rule": archived.get(
                "exit_rule", {"condition": "re_evaluate", "max_holding_days": 20}
            ),
            "instrument_universe": archived.get(
                "instrument_universe", {"type": "equity", "universe": "nifty_200"}
            ),
            "parent_ids": [archived_id],
        }
        return self.register_hypothesis(manifest)

    # ── Autonomous Research Loop ─────────────────────────────────────────

    def run_cycle(
        self,
        evaluate_fn: Any | None = None,
        *,
        fingerprint: ExperimentFingerprint | None = None,
        evaluation_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run one hypothesis evaluation cycle.

        Dequeues highest-priority hypothesis, evaluates, keeps or discards.

        Args:
            evaluate_fn: Callable that takes a hypothesis dict and returns
                a BacktestMetricsSummary.  If None, returns queue-empty.

        Returns:
            Cycle result dict with status, hypothesis_id, gate_result.
        """
        queue = self.rank_queue()
        if not queue:
            return {"status": "queue_empty"}

        hyp = queue[0]
        discovery_id = hyp["discovery_id"]

        self.transition_status(discovery_id, DiscoveryStatus.RUNNING)

        if evaluate_fn is None:
            return {"status": "no_evaluator", "discovery_id": discovery_id}

        metrics = self._apply_trial_counts(evaluate_fn(hyp))
        gate_result = self.evaluate_gates(metrics)
        trial_id = self.trial_ledger.record_trial(
            candidate_id=discovery_id,
            candidate_source=TrialSource.DISCOVERY,
            metrics=asdict(metrics),
            gate_report=_serialize_gate_result(gate_result),
            gate_thresholds=asdict(self.gates),
            fingerprint=_serialize_fingerprint(fingerprint),
            metadata=evaluation_metadata,
        )

        if gate_result.all_passed:
            self.transition_status(discovery_id, DiscoveryStatus.PASSED)
            self._update_trial_summary(discovery_id, trial_id, mark_as_passing=True)
            return {
                "status": "keep",
                "discovery_id": discovery_id,
                "gate_result": gate_result,
                "trial_id": trial_id,
            }

        self.transition_status(discovery_id, DiscoveryStatus.FAILED)
        self._update_trial_summary(discovery_id, trial_id, mark_as_passing=False)
        return {
            "status": "discard",
            "discovery_id": discovery_id,
            "gate_result": gate_result,
            "trial_id": trial_id,
        }

    def create_promotion_evidence(
        self,
        discovery_id: str,
        *,
        hypothesis_id: str,
        target_stage: PromotionStage = PromotionStage.PAPER,
        trial_id: str | None = None,
        approved_by: str = "system",
        notes: str = "",
    ) -> str:
        """Persist promotion evidence for a passed discovery candidate."""

        data = self.get_hypothesis(discovery_id)
        selected_trial_id = trial_id or data.get("latest_passing_trial_id")
        if not isinstance(selected_trial_id, str) or not selected_trial_id:
            raise ValueError(
                f"Discovery candidate {discovery_id} has no passing trial evidence"
            )

        target_status = (
            DiscoveryStatus.PROMOTED_PAPER
            if target_stage == PromotionStage.PAPER
            else DiscoveryStatus.PROMOTED_LIVE
        )
        current = DiscoveryStatus(data["status"])
        allowed = VALID_TRANSITIONS.get(current, [])
        if target_status not in allowed:
            raise ValueError(
                f"Cannot create {target_stage.value} promotion evidence from "
                f"{current.value}"
            )

        evidence_id = self.trial_ledger.record_promotion_evidence(
            candidate_id=discovery_id,
            candidate_source=TrialSource.DISCOVERY,
            trial_id=selected_trial_id,
            target_stage=target_stage,
            hypothesis_id=hypothesis_id,
            approved_by=approved_by,
            notes=notes,
        )
        evidence = self.trial_ledger.get_promotion_evidence(evidence_id)
        if not bool(evidence.get("eligible")):
            raise ValueError(
                evidence.get("block_reason")
                or f"Discovery candidate {discovery_id} is not promotion eligible"
            )

        promoted = self.transition_status(discovery_id, target_status)
        promotion_evidence_ids = list(promoted.get("promotion_evidence_ids", []))
        promotion_evidence_ids.append(evidence_id)
        promoted["promotion_evidence_ids"] = promotion_evidence_ids
        promoted["latest_promotion_evidence_id"] = evidence_id
        promoted["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        path = self.discovery_dir / f"{discovery_id}.json"
        path.write_text(json.dumps(promoted, indent=2) + "\n", encoding="utf-8")
        return evidence_id

    # ── Internal ─────────────────────────────────────────────────────────

    def _apply_trial_counts(
        self, metrics: BacktestMetricsSummary
    ) -> BacktestMetricsSummary:
        next_global_trial = self.trial_ledger.count_trials() + 1
        required_trial_count = max(metrics.n_strategies_tested, next_global_trial)
        if required_trial_count == metrics.n_strategies_tested:
            return metrics
        return replace(
            metrics,
            n_strategies_tested=required_trial_count,
            deflated_sharpe=None,
        )

    def _update_trial_summary(
        self,
        discovery_id: str,
        trial_id: str,
        *,
        mark_as_passing: bool,
    ) -> None:
        data = self.get_hypothesis(discovery_id)
        trial = self.trial_ledger.get_trial(trial_id)

        data["trial_count"] = trial["candidate_trial_number"]
        data["latest_trial_id"] = trial_id
        data["latest_trialed_at"] = trial["evaluated_at"]
        data["latest_gate_report"] = trial["gate_report"]
        data["latest_metrics"] = trial["metrics"]
        if mark_as_passing:
            data["latest_passing_trial_id"] = trial_id
        data["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        path = self.discovery_dir / f"{discovery_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def _next_id(self) -> str:
        """Auto-increment: DSC-000001, DSC-000002, …"""
        existing = sorted(self.discovery_dir.glob("DSC-*.json"))
        if not existing:
            return "DSC-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"DSC-{num:06d}"

    def _tokenise(self, formula: str) -> set[str]:
        """Tokenise a signal formula for similarity comparison."""
        if not formula:
            return set()
        import re

        tokens = re.findall(r"[a-zA-Z_]\w*|\d+\.?\d*", formula)
        return set(t.lower() for t in tokens)

    def _jaccard(self, a: set[str], b: set[str]) -> float:
        if not a and not b:
            return 1.0
        intersection = len(a & b)
        union = len(a | b)
        return intersection / union if union > 0 else 0.0
