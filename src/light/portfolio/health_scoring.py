"""Strategy health scoring — composite health metric per strategy.

Evaluates strategy fitness across multiple dimensions:
- Recent performance (rolling Sharpe, returns)
- Risk metrics (drawdown, volatility)
- Execution quality (slippage, fill rate)
- Stability (consistency of returns)

Produces a 0-100 composite score with per-dimension breakdown.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HealthDimension:
    """A single scored dimension of strategy health."""

    name: str
    score: float  # 0-100
    weight: float
    details: str


@dataclass(frozen=True)
class HealthReport:
    """Composite health report for a strategy."""

    strategy_id: str
    composite_score: float  # 0-100
    status: str  # HEALTHY, WARNING, CRITICAL
    dimensions: tuple[HealthDimension, ...]


@dataclass(frozen=True)
class HealthConfig:
    """Configuration for health scoring thresholds."""

    # Weights (must sum to 1.0)
    performance_weight: float = 0.30
    risk_weight: float = 0.25
    stability_weight: float = 0.25
    execution_weight: float = 0.20

    # Thresholds
    healthy_threshold: float = 70.0
    warning_threshold: float = 40.0

    # Performance scoring params
    target_sharpe: float = 1.0
    max_sharpe_score: float = 3.0

    # Risk scoring params
    max_acceptable_drawdown: float = 0.20
    max_acceptable_volatility: float = 0.25

    # Stability scoring params
    min_positive_months_pct: float = 0.55

    # Execution scoring params
    max_acceptable_slippage_bps: float = 20.0


class HealthScorer:
    """Compute composite health score for a strategy.

    Usage:
        scorer = HealthScorer()
        report = scorer.score(
            strategy_id="momentum",
            daily_returns=[0.01, -0.005, ...],
            monthly_returns={"2024-01": 0.05, ...},
            max_drawdown=-0.08,
            avg_slippage_bps=5.0,
            fill_rate=0.98,
        )
    """

    def __init__(self, config: HealthConfig | None = None) -> None:
        self.config = config or HealthConfig()

    def score(
        self,
        strategy_id: str,
        daily_returns: list[float],
        monthly_returns: dict[str, float] | None = None,
        max_drawdown: float = 0.0,
        avg_slippage_bps: float = 0.0,
        fill_rate: float = 1.0,
    ) -> HealthReport:
        """Compute composite health score."""
        dimensions: list[HealthDimension] = []

        # 1. Performance dimension
        perf = self._score_performance(daily_returns)
        dimensions.append(perf)

        # 2. Risk dimension
        risk = self._score_risk(daily_returns, max_drawdown)
        dimensions.append(risk)

        # 3. Stability dimension
        stab = self._score_stability(daily_returns, monthly_returns)
        dimensions.append(stab)

        # 4. Execution dimension
        exe = self._score_execution(avg_slippage_bps, fill_rate)
        dimensions.append(exe)

        # Weighted composite
        composite = sum(d.score * d.weight for d in dimensions)
        composite = max(0.0, min(100.0, composite))

        # Status
        if composite >= self.config.healthy_threshold:
            status = "HEALTHY"
        elif composite >= self.config.warning_threshold:
            status = "WARNING"
        else:
            status = "CRITICAL"

        return HealthReport(
            strategy_id=strategy_id,
            composite_score=round(composite, 1),
            status=status,
            dimensions=tuple(dimensions),
        )

    def _score_performance(
        self, daily_returns: list[float]
    ) -> HealthDimension:
        """Score based on rolling Sharpe ratio."""
        cfg = self.config
        if len(daily_returns) < 5:
            return HealthDimension(
                name="performance",
                score=50.0,
                weight=cfg.performance_weight,
                details="Insufficient data",
            )

        arr = np.array(daily_returns, dtype=np.float64)
        std = float(np.std(arr))
        sharpe = 0.0 if std == 0 else float(np.mean(arr)) / std * np.sqrt(252)

        # Map Sharpe to 0-100 score
        # 0 Sharpe → 25, target Sharpe → 75, max → 100
        if sharpe <= 0:
            raw_score = max(0.0, 25.0 + sharpe * 25.0)
        elif sharpe <= cfg.target_sharpe:
            raw_score = 25.0 + (sharpe / cfg.target_sharpe) * 50.0
        else:
            extra = (sharpe - cfg.target_sharpe) / (
                cfg.max_sharpe_score - cfg.target_sharpe
            )
            raw_score = 75.0 + min(extra, 1.0) * 25.0

        return HealthDimension(
            name="performance",
            score=max(0.0, min(100.0, raw_score)),
            weight=cfg.performance_weight,
            details=f"Sharpe={sharpe:.2f}",
        )

    def _score_risk(
        self, daily_returns: list[float], max_drawdown: float
    ) -> HealthDimension:
        """Score based on drawdown and volatility."""
        cfg = self.config

        if len(daily_returns) < 5:
            return HealthDimension(
                name="risk",
                score=50.0,
                weight=cfg.risk_weight,
                details="Insufficient data",
            )

        arr = np.array(daily_returns, dtype=np.float64)
        vol = float(np.std(arr)) * np.sqrt(252)

        # Drawdown score: 0% DD → 100, max_acceptable → 50, 2x max → 0
        dd_abs = abs(max_drawdown)
        dd_ratio = dd_abs / cfg.max_acceptable_drawdown
        dd_score = max(0.0, 100.0 - dd_ratio * 50.0)

        # Volatility score: 0 vol → 100, max_acceptable → 50, 2x → 0
        vol_ratio = vol / cfg.max_acceptable_volatility
        vol_score = max(0.0, 100.0 - vol_ratio * 50.0)

        combined = (dd_score + vol_score) / 2.0

        return HealthDimension(
            name="risk",
            score=max(0.0, min(100.0, combined)),
            weight=cfg.risk_weight,
            details=f"DD={max_drawdown:.2%}, Vol={vol:.2%}",
        )

    def _score_stability(
        self,
        daily_returns: list[float],
        monthly_returns: dict[str, float] | None,
    ) -> HealthDimension:
        """Score based on consistency of returns."""
        cfg = self.config

        if monthly_returns and len(monthly_returns) >= 3:
            vals = list(monthly_returns.values())
            positive_pct = sum(1 for v in vals if v > 0) / len(vals)

            # Score: min_positive → 50, 80% positive → 90, 100% → 100
            if positive_pct >= cfg.min_positive_months_pct:
                ratio = (positive_pct - cfg.min_positive_months_pct) / (
                    1.0 - cfg.min_positive_months_pct
                )
                raw_score = 50.0 + ratio * 50.0
            else:
                ratio = positive_pct / cfg.min_positive_months_pct
                raw_score = ratio * 50.0

            return HealthDimension(
                name="stability",
                score=max(0.0, min(100.0, raw_score)),
                weight=cfg.stability_weight,
                details=f"{positive_pct:.0%} months profitable",
            )

        # Fall back to daily return consistency
        if len(daily_returns) < 10:
            return HealthDimension(
                name="stability",
                score=50.0,
                weight=cfg.stability_weight,
                details="Insufficient data",
            )

        arr = np.array(daily_returns, dtype=np.float64)
        positive_pct = float(np.mean(arr > 0))
        raw_score = positive_pct * 100.0

        return HealthDimension(
            name="stability",
            score=max(0.0, min(100.0, raw_score)),
            weight=cfg.stability_weight,
            details=f"{positive_pct:.0%} days positive",
        )

    def _score_execution(
        self, avg_slippage_bps: float, fill_rate: float
    ) -> HealthDimension:
        """Score based on execution quality."""
        cfg = self.config

        # Slippage score: 0 bps → 100, max → 50, 2x max → 0
        slip_ratio = avg_slippage_bps / cfg.max_acceptable_slippage_bps
        slip_score = max(0.0, 100.0 - slip_ratio * 50.0)

        # Fill rate score: 100% → 100, 90% → 50, 80% → 0
        fill_score = max(0.0, (fill_rate - 0.8) / 0.2 * 100.0)

        combined = (slip_score + fill_score) / 2.0

        return HealthDimension(
            name="execution",
            score=max(0.0, min(100.0, combined)),
            weight=cfg.execution_weight,
            details=f"Slippage={avg_slippage_bps:.1f}bps, Fill={fill_rate:.0%}",
        )
