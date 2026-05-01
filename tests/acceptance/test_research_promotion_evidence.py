# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Acceptance coverage for governed research promotion evidence."""

from __future__ import annotations

from light.core.types import StrategyLifecycle
from light.research.discovery import (
    BacktestMetricsSummary,
    DiscoveryStatus,
    HypothesisDiscoveryEngine,
)
from light.research.strategy_registry import StrategyRegistry
from light.research.trial_ledger import PromotionStage


def _passing_metrics() -> BacktestMetricsSummary:
    return BacktestMetricsSummary(
        sharpe_after_costs=2.0,
        max_drawdown=0.10,
        profit_factor=1.8,
        worst_regime_sharpe=0.6,
        param_sensitivity_cv=0.10,
        n_trades=200,
        passes_walk_forward=True,
        effective_oos_windows=4,
        n_strategies_tested=3,
        n_observations=252,
    )


def test_discovery_promotion_requires_durable_evidence(tmp_path) -> None:
    discovery = HypothesisDiscoveryEngine(registry_dir=tmp_path)
    registry = StrategyRegistry(tmp_path)

    discovery_id = discovery.register_hypothesis(
        {
            "hypothesis_text": "Momentum reversal after 20-day drawdown",
            "signal_definition": {"formula": "return_20d < -0.15"},
            "entry_rule": {
                "condition": "return_20d < -0.15",
                "order_type": "market",
            },
            "exit_rule": {
                "condition": "return_5d > 0.05",
                "max_holding_days": 10,
            },
            "instrument_universe": {"type": "equity", "universe": "nifty_200"},
        }
    )
    discovery.transition_status(discovery_id, DiscoveryStatus.QUEUED)
    discovery.run_cycle(evaluate_fn=lambda _hyp: _passing_metrics())

    paper_evidence_id = discovery.create_promotion_evidence(
        discovery_id,
        hypothesis_id="HYP-000001",
        target_stage=PromotionStage.PAPER,
    )
    live_trial_id = registry.trial_ledger.record_trial(
        candidate_id=discovery_id,
        candidate_source="discovery",
        metrics={"paper_sharpe_after_costs": 1.4},
        gate_report={"all_passed": True, "failure_reasons": []},
    )
    live_evidence_id = registry.trial_ledger.record_promotion_evidence(
        candidate_id=discovery_id,
        candidate_source="discovery",
        trial_id=live_trial_id,
        target_stage=PromotionStage.LIVE,
        hypothesis_id="HYP-000001",
    )

    strategy_id = registry.create_strategy(
        hypothesis_id="HYP-000001",
        strategy_class="light.strategies.momentum.MomentumStrategy",
        config={"lookback_days": 252},
        author="tester",
    )

    registry.transition_lifecycle(
        strategy_id,
        StrategyLifecycle.PAPER,
        promotion_evidence_id=paper_evidence_id,
    )
    strategy = registry.transition_lifecycle(
        strategy_id,
        StrategyLifecycle.LIVE,
        promotion_evidence_id=live_evidence_id,
    )

    assert strategy["lifecycle"] == StrategyLifecycle.LIVE.value
    assert strategy["promotion_evidence"]["paper"] == paper_evidence_id
    assert strategy["promotion_evidence"]["live"] == live_evidence_id
