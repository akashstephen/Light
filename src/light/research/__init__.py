# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Research module — hypothesis lifecycle, strategy registry, feature store."""

from __future__ import annotations

from light.research.feature_store import FeatureStore
from light.research.postmortem import PostmortemRegistry
from light.research.registry import VALID_TRANSITIONS, HypothesisRegistry
from light.research.strategy_registry import (
    VALID_TRANSITIONS as STRATEGY_VALID_TRANSITIONS,
)
from light.research.strategy_registry import StrategyRegistry
from light.research.trial_ledger import (
    GENOME_SEARCH_PROMOTION_BLOCK_REASON,
    ExperimentTrialLedger,
    PromotionStage,
    TrialSource,
)

__all__ = [
    "GENOME_SEARCH_PROMOTION_BLOCK_REASON",
    "STRATEGY_VALID_TRANSITIONS",
    "VALID_TRANSITIONS",
    "ExperimentTrialLedger",
    "FeatureStore",
    "HypothesisRegistry",
    "PostmortemRegistry",
    "PromotionStage",
    "StrategyRegistry",
    "TrialSource",
]
