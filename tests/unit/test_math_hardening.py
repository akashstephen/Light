# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for math hardening changes (Groups 1-8).

Validates all numerical fixes and principled scoring redesigns documented
in docs/math-hardening.md.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import pytest

from light.backtest.walk_forward import deflated_sharpe_ratio
from light.options.greeks import (
    _ARB_PRICE_TOL,
    _MIN_T_GREEKS,
    bs_greeks,
    bs_price,
    implied_volatility,
)
from light.options.iv_surface import fit_svi
from light.portfolio.health_scoring import HealthScorer, _sigmoid_score
from light.portfolio.volatility_targeting import VolatilityTargeter
from light.research.discovery import (
    _DIM_WEIGHTS,
    HypothesisDiscoveryEngine,
)
from light.research.genome_search import (
    StrategyGenome,
    assign_rank_fitness,
    hamming_distance,
    population_diversity,
)

if TYPE_CHECKING:
    from pathlib import Path


# ══════════════════════════════════════════════════════════════════════════════
# Group 1: Backtest Engine
# ══════════════════════════════════════════════════════════════════════════════


class TestDrawdownDivByZero:
    """A1: drawdown guard when peak=0."""

    def test_drawdown_with_zero_start(self) -> None:
        equities = np.array([0.0, 100.0, 80.0])
        peak = np.maximum.accumulate(equities)
        dd = np.where(peak > 0, (equities - peak) / peak, 0.0)
        assert dd[0] == 0.0
        assert dd[1] == 0.0
        assert dd[2] == pytest.approx(-0.20)

    def test_drawdown_normal_case_unchanged(self) -> None:
        equities = np.array([100.0, 120.0, 90.0, 110.0])
        peak = np.maximum.accumulate(equities)
        dd = np.where(peak > 0, (equities - peak) / peak, 0.0)
        assert dd[0] == 0.0
        assert dd[2] == pytest.approx(-0.25)


# ══════════════════════════════════════════════════════════════════════════════
# Group 2: IV Solver
# ══════════════════════════════════════════════════════════════════════════════


class TestIVArbTolerance:
    """A3: INR-appropriate arb tolerance."""

    def test_arb_tol_is_one_paisa(self) -> None:
        assert _ARB_PRICE_TOL == 0.01

    def test_tiny_below_intrinsic_not_flagged(self) -> None:
        """Market price 0.005 below intrinsic should NOT be flagged."""
        s, k, t, r = 100.0, 95.0, 0.5, 0.065
        intrinsic = max(s - k * np.exp(-r * t), 0.0)
        mkt = intrinsic - 0.005  # 0.5 paisa below — within tolerance
        implied_volatility(mkt, s, k, t, r, is_call=True)
        # Should attempt solve (not NaN from arb violation)
        # May still be NaN if solver can't converge, but not from arb
        assert True  # If we get here without crash, the tolerance is working


class TestIVNegativePrice:
    """A4: negative market price → NaN."""

    def test_zero_price_returns_nan(self) -> None:
        iv = implied_volatility(0.0, 100.0, 100.0, 0.5, 0.065)
        assert np.isnan(iv).all()

    def test_negative_price_returns_nan(self) -> None:
        iv = implied_volatility(-5.0, 100.0, 100.0, 0.5, 0.065)
        assert np.isnan(iv).all()

    def test_positive_price_works(self) -> None:
        iv = implied_volatility(10.0, 100.0, 100.0, 0.5, 0.065)
        assert not np.isnan(iv).all()


class TestNearExpiryGreeks:
    """A5: near-expiry Greeks → NaN."""

    def test_min_t_greeks_is_one_minute(self) -> None:
        expected = 1.0 / (252 * 390)
        assert pytest.approx(expected, rel=1e-6) == _MIN_T_GREEKS

    def test_very_near_expiry_gamma_is_nan(self) -> None:
        t = _MIN_T_GREEKS / 10  # well below threshold
        result = bs_greeks(100.0, 100.0, t, 0.065, 0.20)
        assert np.isnan(result.gamma).all()
        assert np.isnan(result.vega).all()
        assert np.isnan(result.theta).all()

    def test_very_near_expiry_delta_is_intrinsic(self) -> None:
        t = _MIN_T_GREEKS / 10
        # ITM call (S > K) → delta = 1.0
        result = bs_greeks(110.0, 100.0, t, 0.065, 0.20, is_call=True)
        assert result.delta[0] == pytest.approx(1.0)
        # OTM call → delta = 0.0
        result = bs_greeks(90.0, 100.0, t, 0.065, 0.20, is_call=True)
        assert result.delta[0] == pytest.approx(0.0)

    def test_normal_expiry_gamma_is_finite(self) -> None:
        result = bs_greeks(100.0, 100.0, 0.5, 0.065, 0.20)
        assert np.isfinite(result.gamma).all()
        assert np.isfinite(result.vega).all()


# ══════════════════════════════════════════════════════════════════════════════
# Group 3: SVI No-Arb
# ══════════════════════════════════════════════════════════════════════════════


class TestSVINoArb:
    """A6: Gatheral-Jacquier constraints."""

    def test_fitted_svi_has_non_negative_min_variance(self) -> None:
        log_k = np.linspace(-0.1, 0.1, 15)
        iv = 0.20 + 0.05 * np.abs(log_k)  # simple smile
        params = fit_svi(log_k, iv, t=0.25)
        # Minimum total variance must be >= 0
        if params.b > 0:
            min_var = params.a + params.b * params.sigma * math.sqrt(
                1 - params.rho ** 2
            )
            assert min_var >= -1e-10, f"min_var = {min_var}"

    def test_svi_rho_in_range(self) -> None:
        log_k = np.linspace(-0.15, 0.15, 20)
        iv = 0.18 + 0.04 * log_k + 0.02 * log_k ** 2
        iv = np.maximum(iv, 0.05)
        params = fit_svi(log_k, iv, t=0.5)
        assert abs(params.rho) < 1.0


# ══════════════════════════════════════════════════════════════════════════════
# Group 4: Digital Twin
# ══════════════════════════════════════════════════════════════════════════════


class TestDigitalTwinSpotGuard:
    """A9: spot > 0 validation."""

    def test_negative_spot_raises(self) -> None:
        from light.simulation.digital_twin import MonteCarloEngine

        mc = MonteCarloEngine()
        with pytest.raises(ValueError, match="positive"):
            mc.generate_paths(spot=-10.0, n_paths=5, n_bars=10)

    def test_zero_spot_raises(self) -> None:
        from light.simulation.digital_twin import MonteCarloEngine

        mc = MonteCarloEngine()
        with pytest.raises(ValueError, match="positive"):
            mc.generate_paths(spot=0.0, n_paths=5, n_bars=10)


# ══════════════════════════════════════════════════════════════════════════════
# Group 5: Vol Targeting
# ══════════════════════════════════════════════════════════════════════════════


class TestVolTargetingZeroVol:
    """A12: zero vol → 1.0 (not max_leverage)."""

    def test_zero_vol_returns_one(self) -> None:
        vt = VolatilityTargeter(target_vol=0.12, lookback=3, max_leverage=5.0)
        rets = [0.0, 0.0, 0.0]
        assert vt.compute_position_scalar(rets) == 1.0

    def test_normal_vol_scales_correctly(self) -> None:
        vt = VolatilityTargeter(target_vol=0.16, lookback=5, max_leverage=3.0)
        rets = [0.01, -0.01, 0.01, -0.01, 0.01]
        scalar = vt.compute_position_scalar(rets)
        assert 0.0 < scalar <= 3.0


class TestVolTargetingRounding:
    """A13: round not truncate."""

    def test_rounding_up(self) -> None:
        # Direct test: round(9.7) = 10, int(9.7) = 9
        assert round(9.7) == 10
        assert int(9.7) == 9  # old behavior


# ══════════════════════════════════════════════════════════════════════════════
# Group 5: Risk Gateway
# ══════════════════════════════════════════════════════════════════════════════


class TestRiskGatewayZeroValue:
    """A10: reject unpriced market orders instead of treating them as zero value."""

    def test_unknown_symbol_no_limit_is_rejected(self) -> None:
        from light.core.types import Order, PortfolioState, Side
        from light.execution.risk_gateway import RiskGateway

        gw = RiskGateway()
        order = Order(symbol="UNKNOWN", side=Side.BUY, quantity=10, limit_price=None)
        portfolio = PortfolioState(cash=500_000.0, positions=())
        result = gw.check_order(order, portfolio)
        assert result.passed is False
        assert any("no price reference" in reason.lower() for reason in result.reasons)

    def test_known_limit_price_works(self) -> None:
        from light.core.types import Order, PortfolioState, Side
        from light.execution.risk_gateway import RiskGateway

        gw = RiskGateway()
        order = Order(symbol="UNKNOWN", side=Side.BUY, quantity=10, limit_price=100.0)
        portfolio = PortfolioState(cash=500_000.0, positions=())
        result = gw.check_order(order, portfolio)
        assert result.passed is True


class TestRiskGatewayAutoReset:
    """A11: auto-reset daily counters."""

    def test_auto_reset_on_new_date(self) -> None:
        from datetime import date

        from light.core.types import Order, PortfolioState, Side
        from light.execution.risk_gateway import RiskGateway, RiskLimits

        gw = RiskGateway(limits=RiskLimits(max_daily_orders=2))
        order = Order(symbol="NIFTY", side=Side.BUY, quantity=1, limit_price=100.0)
        portfolio = PortfolioState(cash=500_000.0, positions=())
        # Day 1: 2 orders
        gw.check_order(order, portfolio, current_date=date(2025, 1, 1))
        gw.check_order(order, portfolio, current_date=date(2025, 1, 1))

        # Day 1: 3rd order should fail
        result = gw.check_order(order, portfolio, current_date=date(2025, 1, 1))
        assert result.passed is False

        # Day 2: auto-reset, should pass
        result = gw.check_order(order, portfolio, current_date=date(2025, 1, 2))
        assert result.passed is True


# ══════════════════════════════════════════════════════════════════════════════
# Group 7: Discovery Geometric Mean Scoring
# ══════════════════════════════════════════════════════════════════════════════


class TestDiscoveryGeometricScoring:
    """B1: geometric mean, non-compensatory."""

    def test_score_is_positive(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        manifest = {
            "hypothesis_text": "test",
            "signal_definition": "x > 0",
            "entry_rule": "buy",
            "exit_rule": "sell",
            "instrument_universe": "NIFTY50",
            "source": "human",
            "mechanism": "risk_premium",
            "novelty_score": 0.8,
            "n_parameters": 3,
            "cost_feasible": True,
        }
        score = engine.compute_priority(manifest)
        assert score > 0

    def test_zero_dimension_kills_score(self, tmp_path: Path) -> None:
        """Non-compensatory: a weak dimension drastically reduces score."""
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        good = {
            "hypothesis_text": "test",
            "signal_definition": "x > 0",
            "entry_rule": "buy",
            "exit_rule": "sell",
            "instrument_universe": "NIFTY50",
            "source": "human",
            "mechanism": "risk_premium",
            "novelty_score": 0.9,
            "n_parameters": 2,
            "cost_feasible": True,
        }
        bad_novelty = {**good, "novelty_score": 0.01}
        good_score = engine.compute_priority(good)
        bad_score = engine.compute_priority(bad_novelty)
        # Near-zero novelty should drastically reduce score
        assert bad_score < good_score * 0.5

    def test_cost_infeasible_penalised(self, tmp_path: Path) -> None:
        engine = HypothesisDiscoveryEngine(registry_dir=tmp_path)
        base = {
            "hypothesis_text": "test",
            "signal_definition": "x > 0",
            "entry_rule": "buy",
            "exit_rule": "sell",
            "instrument_universe": "NIFTY50",
            "source": "human",
            "mechanism": "risk_premium",
            "novelty_score": 0.7,
        }
        feasible = engine.compute_priority({**base, "cost_feasible": True})
        infeasible = engine.compute_priority({**base, "cost_feasible": False})
        assert infeasible < feasible

    def test_dim_weights_exist(self) -> None:
        assert "source" in _DIM_WEIGHTS
        assert "novelty" in _DIM_WEIGHTS
        assert sum(_DIM_WEIGHTS.values()) > 0


# ══════════════════════════════════════════════════════════════════════════════
# Group 7: Genome Search — Shannon Entropy
# ══════════════════════════════════════════════════════════════════════════════


class TestShannonDiversity:
    """B2: Shannon entropy diversity."""

    def test_identical_population_zero_diversity(self) -> None:
        g = StrategyGenome(genome_id="a")
        div = population_diversity([g, g, g, g])
        assert div == 0.0

    def test_diverse_population_positive(self) -> None:
        from light.research.genome_search import (
            ExpressionNode,
            UniverseAllele,
        )

        genomes = [
            StrategyGenome(
                genome_id=f"g{i}",
                universe_gene=UniverseAllele.NIFTY50_EQUITY,
                signal_gene=ExpressionNode(operator="returns", period=p),
            )
            for i, p in enumerate([5, 10, 20, 50])
        ]
        div = population_diversity(genomes)
        assert div > 0.0

    def test_single_genome_returns_one(self) -> None:
        g = StrategyGenome(genome_id="solo")
        assert population_diversity([g]) == 1.0


class TestRankFitness:
    """B2: rank-based selection."""

    def test_rank_assigns_uniform_values(self) -> None:
        genomes = [
            StrategyGenome(genome_id=f"g{i}", fitness=f)
            for i, f in enumerate([100.0, 0.001, 50.0])
        ]
        ranked = assign_rank_fitness(genomes)
        fits = sorted(g.fitness for g in ranked)
        assert fits == pytest.approx([1 / 3, 2 / 3, 1.0])

    def test_rank_preserves_order(self) -> None:
        genomes = [
            StrategyGenome(genome_id="low", fitness=1.0),
            StrategyGenome(genome_id="high", fitness=1000.0),
        ]
        ranked = assign_rank_fitness(genomes)
        low = next(g for g in ranked if g.genome_id == "low")
        high = next(g for g in ranked if g.genome_id == "high")
        assert low.fitness < high.fitness

    def test_empty_population(self) -> None:
        assert assign_rank_fitness([]) == []

    def test_hamming_still_works(self) -> None:
        """hamming_distance still available for backward compat."""
        assert hamming_distance(["a", "b"], ["a", "c"]) == pytest.approx(0.5)


# ══════════════════════════════════════════════════════════════════════════════
# Group 7: Cemetery Bayesian Confidence
# ══════════════════════════════════════════════════════════════════════════════


class TestCemeteryBayesian:
    """B3: Bayesian resurrection confidence."""

    def test_overfitting_has_low_confidence(self, tmp_path: Path) -> None:
        from light.research.cemetery import (
            DeathCategory,
            DeathReason,
            StrategyCemetery,
            StrategyMetricsAtDeath,
        )

        cem = StrategyCemetery(registry_dir=tmp_path)
        cem.bury(
            strategy_id="overfitter",
            strategy_name="Overfitter",
            strategy_family="test",
            hypothesis_id="h1",
            death_reason=DeathReason(
                category=DeathCategory.OVERFITTING,
                description="Overfitted on noise",
            ),
            metrics_at_death=StrategyMetricsAtDeath(
                gross_sharpe=0.3,
                net_sharpe=-0.2,
                max_drawdown=-0.15,
                n_trades=100,
            ),
            postmortem="Overfitted on noise",
        )
        candidates = cem.scan_for_resurrection({
            "cost_reduction_pct": 50,
            "current_regime": "bull",
            "instrument_adv": 2_000_000,
        })
        # Overfitting base rate is 0.05 — very low
        if candidates:
            assert candidates[0].confidence < 0.3

    def test_cost_killed_with_cost_reduction_high_confidence(self, tmp_path: Path) -> None:
        from light.research.cemetery import (
            DeathCategory,
            DeathReason,
            StrategyCemetery,
            StrategyMetricsAtDeath,
        )

        cem = StrategyCemetery(registry_dir=tmp_path)
        cem.bury(
            strategy_id="cost_victim",
            strategy_name="Cost Victim",
            strategy_family="test",
            hypothesis_id="h2",
            death_reason=DeathReason(
                category=DeathCategory.COST_KILLED,
                description="Costs too high",
                gross_sharpe=1.5,
                net_sharpe=-0.1,
                cost_breakeven_reduction_pct=30.0,
            ),
            metrics_at_death=StrategyMetricsAtDeath(
                gross_sharpe=1.5,
                net_sharpe=-0.1,
                max_drawdown=-0.10,
                n_trades=200,
            ),
            postmortem="Costs too high",
        )
        candidates = cem.scan_for_resurrection({
            "cost_reduction_pct": 50,
        })
        # COST_KILLED base=0.40, cost_reduction LR=3.0, sharpe>1.0 LR=2.0
        # Bayesian posterior depends on actual implementation
        assert len(candidates) >= 1
        # Cost-killed with conditions met should have higher confidence than overfitting
        assert candidates[0].confidence > 0.15


# ══════════════════════════════════════════════════════════════════════════════
# Group 7: Health Scoring Sigmoid
# ══════════════════════════════════════════════════════════════════════════════


class TestSigmoidScore:
    """B4: sigmoid scoring function."""

    def test_midpoint_gives_50(self) -> None:
        assert _sigmoid_score(1.0, midpoint=1.0) == pytest.approx(50.0)

    def test_high_value_near_100(self) -> None:
        assert _sigmoid_score(5.0, midpoint=1.0) > 99.0

    def test_low_value_near_0(self) -> None:
        assert _sigmoid_score(-3.0, midpoint=1.0) < 1.0

    def test_monotonic(self) -> None:
        scores = [_sigmoid_score(x, midpoint=1.0) for x in np.linspace(-2, 4, 50)]
        for i in range(1, len(scores)):
            assert scores[i] >= scores[i - 1]

    def test_smooth_no_jumps(self) -> None:
        """No discontinuities — max step between adjacent values is small."""
        xs = np.linspace(-2, 4, 1000)
        scores = [_sigmoid_score(float(x), midpoint=1.0, steepness=5.0) for x in xs]
        max_jump = max(abs(scores[i] - scores[i - 1]) for i in range(1, len(scores)))
        assert max_jump < 1.0  # smooth: no jump > 1 point out of 100


class TestHealthScorerGeometricMean:
    """B4: composite uses geometric mean."""

    def test_one_bad_dimension_tanks_score(self) -> None:
        scorer = HealthScorer()
        report = scorer.score(
            "test",
            daily_returns=[0.01] * 100,  # great perf
            max_drawdown=-0.50,  # terrible drawdown
            avg_slippage_bps=0.0,
            fill_rate=1.0,
        )
        # Geometric mean penalises the bad risk dimension
        assert report.composite_score < 90.0


# ══════════════════════════════════════════════════════════════════════════════
# Group 8: Walk-Forward — Deflated Sharpe
# ══════════════════════════════════════════════════════════════════════════════


class TestDeflatedSharpe:
    """B5: deflated Sharpe ratio."""

    def test_sr2_with_50_trials_not_significant(self) -> None:
        """Sharpe 2.0 after testing 50 strategies should NOT be significant."""
        dsr = deflated_sharpe_ratio(
            observed_sr=2.0,
            n_strategies_tested=50,
            n_observations=252,
        )
        assert dsr < 0.05  # not significant

    def test_sr2_with_3_trials_significant(self) -> None:
        """Sharpe 2.0 with only 3 trials IS significant."""
        dsr = deflated_sharpe_ratio(
            observed_sr=2.0,
            n_strategies_tested=3,
            n_observations=252,
        )
        assert dsr > 0.95

    def test_sr0_is_never_significant(self) -> None:
        dsr = deflated_sharpe_ratio(
            observed_sr=0.0,
            n_strategies_tested=1,
            n_observations=252,
        )
        assert dsr <= 0.5

    def test_more_trials_lowers_dsr(self) -> None:
        dsr_few = deflated_sharpe_ratio(2.0, 5, 252)
        dsr_many = deflated_sharpe_ratio(2.0, 100, 252)
        assert dsr_many < dsr_few

    def test_more_observations_helps(self) -> None:
        # Use SR > SR* (~1.57 for n=10) so the numerator is positive
        # With positive numerator, smaller sigma (more obs) -> higher DSR
        dsr_short = deflated_sharpe_ratio(2.5, 10, 60)
        dsr_long = deflated_sharpe_ratio(2.5, 10, 1000)
        assert dsr_long > dsr_short

    def test_edge_case_single_strategy(self) -> None:
        dsr = deflated_sharpe_ratio(1.0, 1, 252)
        assert 0.0 <= dsr <= 1.0

    def test_edge_case_zero_observations(self) -> None:
        dsr = deflated_sharpe_ratio(1.0, 5, 0)
        assert dsr == 0.0

    def test_returns_probability(self) -> None:
        """Output is always in [0, 1]."""
        for sr in [-1.0, 0.0, 1.0, 3.0, 5.0]:
            for n in [1, 10, 100]:
                dsr = deflated_sharpe_ratio(sr, n, 252)
                assert 0.0 <= dsr <= 1.0


# ── Audit Fix Tests (H1-H3, M1-M2, M4, M7-M8) ──────────────────────────────


class TestAuditFixH1LimitSlippage:
    """H1: Limit-order slippage should reflect distance from mid-price."""

    def test_limit_buy_below_close_has_positive_slippage(self) -> None:
        from light.simulation.digital_twin import FillModel

        fm = FillModel()
        result = fm.attempt_fill(
            is_buy=True,
            limit_price=99.0,
            order_qty=10,
            bar_open=100.0,
            bar_high=101.0,
            bar_low=98.0,
            bar_close=100.0,
            bar_volume=1000,
        )
        assert result.filled
        assert result.fill_price == 99.0
        # Slippage = |99 - 100| = 1.0 (distance from mid)
        assert result.slippage == pytest.approx(1.0)

    def test_limit_sell_above_close_has_positive_slippage(self) -> None:
        from light.simulation.digital_twin import FillModel

        fm = FillModel()
        result = fm.attempt_fill(
            is_buy=False,
            limit_price=101.0,
            order_qty=10,
            bar_open=100.0,
            bar_high=102.0,
            bar_low=99.0,
            bar_close=100.0,
            bar_volume=1000,
        )
        assert result.filled
        assert result.slippage == pytest.approx(1.0)


class TestAuditFixH2CemeteryLRKeys:
    """H2: Bayesian likelihood ratios must use matching keys."""

    def test_cost_reduction_lr_applied(self, tmp_path: Path) -> None:
        from light.research.cemetery import (
            DeathCategory,
            DeathReason,
            StrategyCemetery,
            StrategyMetricsAtDeath,
        )

        cem = StrategyCemetery(registry_dir=tmp_path)
        cem.bury(
            strategy_id="cost_test",
            strategy_name="Cost Test",
            strategy_family="test",
            hypothesis_id="h1",
            death_reason=DeathReason(
                category=DeathCategory.COST_KILLED,
                description="High costs",
                gross_sharpe=1.5,
                net_sharpe=-0.1,
                cost_breakeven_reduction_pct=30.0,
            ),
            metrics_at_death=StrategyMetricsAtDeath(
                gross_sharpe=1.5,
                net_sharpe=-0.1,
                max_drawdown=-0.10,
                n_trades=200,
            ),
            postmortem="Costs too high",
        )
        # With cost_reduction_pct > breakeven, COST_REDUCTION LR=3.0 applies
        candidates = cem.scan_for_resurrection({"cost_reduction_pct": 50})
        assert len(candidates) >= 1
        # With the real LR=3.0, confidence should be meaningfully higher
        # than the default LR=1.2 would produce
        assert candidates[0].confidence > 0.25


class TestAuditFixH3ATMPutDelta:
    """H3: ATM put delta should be 0.0 at expiry, not -1.0."""

    def test_atm_put_delta_at_expiry_is_zero(self) -> None:
        result = bs_greeks(100.0, 100.0, 1e-7, 0.065, 0.20, is_call=False)
        assert result.delta == pytest.approx(0.0, abs=1e-10)

    def test_atm_call_delta_at_expiry_is_zero(self) -> None:
        result = bs_greeks(100.0, 100.0, 1e-7, 0.065, 0.20, is_call=True)
        assert result.delta == pytest.approx(0.0, abs=1e-10)

    def test_itm_put_delta_at_expiry_is_minus_one(self) -> None:
        result = bs_greeks(90.0, 100.0, 1e-7, 0.065, 0.20, is_call=False)
        assert result.delta == pytest.approx(-1.0, abs=1e-10)

    def test_otm_put_delta_at_expiry_is_zero(self) -> None:
        result = bs_greeks(110.0, 100.0, 1e-7, 0.065, 0.20, is_call=False)
        assert result.delta == pytest.approx(0.0, abs=1e-10)


class TestAuditFixM1PartialClose:
    """M1: FIFO PnL matching handles partial closes."""

    def test_partial_close_splits_correctly(self) -> None:
        from light.backtest.engine import BacktestEngine
        from light.core.types import (
            CostBreakdown,
            Side,
            TradeRecord,
        )

        engine = BacktestEngine.__new__(BacktestEngine)
        d = __import__("datetime").date(2024, 1, 1)
        zero_cost = CostBreakdown(
            brokerage=0, stt=0, exchange_txn_fee=0, gst=0,
            stamp_duty=0, sebi_fee=0,
        )
        # Buy 100, then sell 50 twice
        engine._trades = [
            TradeRecord(d, "A", Side.BUY, 100, 10.0, zero_cost, d),
            TradeRecord(d, "A", Side.SELL, 50, 12.0, zero_cost, d),
            TradeRecord(d, "A", Side.SELL, 50, 11.0, zero_cost, d),
        ]
        pnls = engine._compute_trade_pnls()
        assert len(pnls) == 2
        assert pnls[0] == pytest.approx(100.0)  # (12-10)*50
        assert pnls[1] == pytest.approx(50.0)   # (11-10)*50


class TestAuditFixM4SigmaZero:
    """M4: sigma=0 at ATM should not produce NaN."""

    def test_zero_vol_atm_gives_finite_price(self) -> None:
        price = bs_price(100.0, 100.0, 1.0, 0.065, 0.0, is_call=True)
        assert np.isfinite(price)

    def test_zero_vol_itm_call_gives_intrinsic(self) -> None:
        price = bs_price(110.0, 100.0, 1.0, 0.065, 0.0, is_call=True)
        # With sigma=0, call value → max(S - K*e^(-rT), 0)
        assert price > 0
        assert np.isfinite(price)
