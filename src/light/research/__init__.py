"""Research module — hypothesis lifecycle, strategy registry, feature store."""

from __future__ import annotations

from light.research.feature_store import FeatureStore
from light.research.postmortem import PostmortemRegistry
from light.research.registry import VALID_TRANSITIONS, HypothesisRegistry
from light.research.strategy_registry import (
    VALID_TRANSITIONS as STRATEGY_VALID_TRANSITIONS,
)
from light.research.strategy_registry import StrategyRegistry

__all__ = [
    "STRATEGY_VALID_TRANSITIONS",
    "VALID_TRANSITIONS",
    "FeatureStore",
    "HypothesisRegistry",
    "PostmortemRegistry",
    "StrategyRegistry",
]
