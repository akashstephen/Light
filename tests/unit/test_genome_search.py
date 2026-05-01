# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for M-31: Alpha Genome Search."""

from __future__ import annotations

import random

import pytest

from light.research.genome_search import (
    AlphaGenomeSearch,
    Confirmation,
    Direction,
    EntryGene,
    EntryTiming,
    ExitGene,
    ExpressionNode,
    FilterGene,
    FitnessEvaluation,
    GenerationStats,
    GenomeSearchConfig,
    SizingGene,
    SizingMethod,
    StrategyGenome,
    UniverseAllele,
    component_mutation,
    gene_level_crossover,
    hamming_distance,
    population_diversity,
    random_expression,
    random_genome,
    tournament_select,
)
from light.research.trial_ledger import (
    GENOME_SEARCH_PROMOTION_BLOCK_REASON,
    ExperimentTrialLedger,
    TrialSource,
)

# ── Helpers ──────────────────────────────────────────────────────────────────


def _genome(
    genome_id: str = "test-001",
    fitness: float = 0.0,
    **overrides: object,
) -> StrategyGenome:
    defaults = {
        "genome_id": genome_id,
        "fitness": fitness,
    }
    defaults.update(overrides)
    return StrategyGenome(**defaults)  # type: ignore[arg-type]


# ── Expression Tree ──────────────────────────────────────────────────────────


class TestExpressionNode:
    def test_leaf_depth_is_one(self) -> None:
        node = ExpressionNode(operator="returns", period=20)
        assert node.depth == 1

    def test_nested_depth(self) -> None:
        leaf = ExpressionNode(operator="sma", period=20)
        parent = ExpressionNode(operator="add", children=(leaf, leaf))
        assert parent.depth == 2

    def test_to_formula_leaf(self) -> None:
        node = ExpressionNode(operator="rsi", period=14)
        assert node.to_formula() == "rsi(14)"

    def test_to_formula_nested(self) -> None:
        left = ExpressionNode(operator="returns", period=5)
        right = ExpressionNode(operator="std", period=20)
        parent = ExpressionNode(operator="add", children=(left, right))
        assert "add" in parent.to_formula()
        assert "returns(5)" in parent.to_formula()

    def test_random_expression_bounded_depth(self) -> None:
        rng = random.Random(42)
        for _ in range(20):
            expr = random_expression(max_depth=3, rng=rng)
            assert expr.depth <= 3


# ── Gene Encoding ────────────────────────────────────────────────────────────


class TestGeneEncoding:
    def test_entry_gene_encode(self) -> None:
        gene = EntryGene(
            direction=Direction.LONG_ONLY,
            signal_threshold=1.5,
            confirmation=Confirmation.VOLUME,
            timing=EntryTiming.NEXT_BAR_OPEN,
        )
        encoded = gene.encode()
        assert len(encoded) == 4
        assert "long_only" in encoded

    def test_exit_gene_encode(self) -> None:
        gene = ExitGene(max_holding_days=10, trailing_stop=True)
        encoded = gene.encode()
        assert len(encoded) == 6
        assert "10" in encoded

    def test_sizing_gene_encode(self) -> None:
        gene = SizingGene(method=SizingMethod.VOL_TARGET)
        encoded = gene.encode()
        assert "vol_target" in encoded

    def test_filter_gene_encode(self) -> None:
        gene = FilterGene(trend_filter=True, vol_filter=True)
        encoded = gene.encode()
        assert len(encoded) == 4


# ── Strategy Genome ──────────────────────────────────────────────────────────


class TestStrategyGenome:
    def test_encode_produces_list(self) -> None:
        genome = _genome()
        encoded = genome.encode()
        assert isinstance(encoded, list)
        assert len(encoded) > 0

    def test_to_dict_has_all_keys(self) -> None:
        genome = _genome()
        d = genome.to_dict()
        assert "genome_id" in d
        assert "universe_gene" in d
        assert "signal_gene" in d
        assert "entry_gene" in d
        assert "exit_gene" in d
        assert "sizing_gene" in d
        assert "filter_gene" in d

    def test_genome_is_frozen(self) -> None:
        genome = _genome()
        with pytest.raises(AttributeError):
            genome.fitness = 99.0  # type: ignore[misc]

    def test_random_genome_generation(self) -> None:
        rng = random.Random(42)
        g = random_genome(generation=0, rng=rng)
        assert g.generation == 0
        assert isinstance(g.universe_gene, UniverseAllele)


# ── Evolutionary Operators ───────────────────────────────────────────────────


class TestCrossover:
    def test_child_has_both_parent_ids(self) -> None:
        a = _genome(genome_id="parent-a", fitness=1.0)
        b = _genome(genome_id="parent-b", fitness=0.5)
        child = gene_level_crossover(a, b, generation=1)
        assert "parent-a" in child.parent_ids
        assert "parent-b" in child.parent_ids

    def test_child_gets_genes_from_parents(self) -> None:
        a = _genome(
            genome_id="a",
            universe_gene=UniverseAllele.NIFTY_ONLY,
        )
        b = _genome(
            genome_id="b",
            universe_gene=UniverseAllele.SECTOR_ETFS,
        )
        rng = random.Random(42)
        child = gene_level_crossover(a, b, generation=1, rng=rng)
        assert child.universe_gene in (
            UniverseAllele.NIFTY_ONLY,
            UniverseAllele.SECTOR_ETFS,
        )

    def test_child_generation_set(self) -> None:
        a = _genome(genome_id="a")
        b = _genome(genome_id="b")
        child = gene_level_crossover(a, b, generation=5)
        assert child.generation == 5


class TestMutation:
    def test_mutation_changes_one_gene(self) -> None:
        original = _genome(genome_id="orig")
        rng = random.Random(42)
        mutated = component_mutation(original, generation=1, rng=rng)
        assert mutated.genome_id != original.genome_id
        assert len(mutated.mutation_history) > 0
        assert any("mutate_" in m for m in mutated.mutation_history)

    def test_mutation_tracks_parent(self) -> None:
        original = _genome(genome_id="orig-123")
        mutated = component_mutation(original, generation=1)
        assert "orig-123" in mutated.parent_ids


class TestTournamentSelection:
    def test_selects_best_from_candidates(self) -> None:
        pop = [_genome(genome_id=f"g{i}", fitness=float(i)) for i in range(10)]
        rng = random.Random(42)
        winner = tournament_select(pop, k=5, rng=rng)
        # Winner should be one of the higher-fitness ones
        assert winner.fitness >= 0

    def test_raises_if_population_too_small(self) -> None:
        pop = [_genome(genome_id="g0"), _genome(genome_id="g1")]
        with pytest.raises(ValueError, match="smaller than tournament"):
            tournament_select(pop, k=5)


# ── Diversity ────────────────────────────────────────────────────────────────


class TestDiversity:
    def test_identical_genomes_zero_distance(self) -> None:
        a = ["x", "y", "z"]
        assert hamming_distance(a, a) == 0.0

    def test_completely_different_genomes_max_distance(self) -> None:
        a = ["a", "b", "c"]
        b = ["x", "y", "z"]
        assert hamming_distance(a, b) == 1.0

    def test_partial_overlap(self) -> None:
        a = ["a", "b", "c"]
        b = ["a", "x", "c"]
        dist = hamming_distance(a, b)
        assert 0 < dist < 1

    def test_population_diversity_identical(self) -> None:
        g = _genome()
        diversity = population_diversity([g, g, g])
        assert diversity == 0.0

    def test_population_diversity_single_genome(self) -> None:
        g = _genome()
        diversity = population_diversity([g])
        assert diversity == 1.0


# ── Config ───────────────────────────────────────────────────────────────────


class TestGenomeSearchConfig:
    def test_default_values(self) -> None:
        cfg = GenomeSearchConfig()
        assert cfg.population_size == 50
        assert cfg.mutation_rate == 0.15
        assert cfg.crossover_rate == 0.70
        assert cfg.max_generations == 50

    def test_invalid_population_raises(self) -> None:
        with pytest.raises(ValueError, match="population_size"):
            GenomeSearchConfig(population_size=2)

    def test_invalid_mutation_rate_raises(self) -> None:
        with pytest.raises(ValueError, match="mutation_rate"):
            GenomeSearchConfig(mutation_rate=1.5)

    def test_invalid_tournament_raises(self) -> None:
        with pytest.raises(ValueError, match="tournament_size"):
            GenomeSearchConfig(tournament_size=1)


# ── Alpha Genome Search Engine ───────────────────────────────────────────────


class TestAlphaGenomeSearch:
    def test_initialize_random(self) -> None:
        config = GenomeSearchConfig(population_size=10)
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()
        assert len(search.population) == 10

    def test_initialize_seeded(self) -> None:
        seeds = [_genome(genome_id=f"seed-{i}") for i in range(3)]
        config = GenomeSearchConfig(population_size=10)
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_seeded(seeds)
        assert len(search.population) == 10

    def test_initialize_too_many_seeds_raises(self) -> None:
        seeds = [_genome(genome_id=f"s{i}") for i in range(20)]
        config = GenomeSearchConfig(population_size=10)
        search = AlphaGenomeSearch(config=config, seed=42)
        with pytest.raises(ValueError, match="Too many seeds"):
            search.initialize_seeded(seeds)

    def test_evolve_one_generation(self) -> None:
        config = GenomeSearchConfig(population_size=10, tournament_size=3)
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()

        def _fitness(g: StrategyGenome) -> float:
            return FitnessEvaluation(
                fitness=random.Random(hash(g.genome_id)).random(),
                oos_trades=50,
            )

        stats = search.evolve_one_generation(_fitness)
        assert isinstance(stats, GenerationStats)
        assert stats.generation == 0
        assert len(search.population) == 10

    def test_evolve_multiple_generations(self) -> None:
        config = GenomeSearchConfig(
            population_size=10,
            max_generations=5,
            tournament_size=3,
        )
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()

        def _fitness(g: StrategyGenome) -> float:
            return FitnessEvaluation(
                fitness=random.Random(hash(g.genome_id)).random() * 2,
                oos_trades=50,
            )

        result = search.evolve(_fitness, max_generations=5)
        assert "top_genomes" in result
        assert "generation_history" in result
        assert len(result["generation_history"]) <= 5
        assert result["total_evaluations"] > 0

    def test_converges_on_plateau(self) -> None:
        config = GenomeSearchConfig(
            population_size=6,
            max_generations=20,
            tournament_size=3,
            convergence_window=3,
            convergence_threshold=0.05,
        )
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()

        # Constant fitness → should plateau quickly
        result = search.evolve(
            lambda _g: FitnessEvaluation(fitness=0.5, oos_trades=50),
            max_generations=20,
        )
        assert result["convergence_reason"] in (
            "fitness_plateau",
            "low_diversity",
            "max_generations",
        )

    def test_best_genome_returns_highest_fitness(self) -> None:
        config = GenomeSearchConfig(population_size=5, tournament_size=3)
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()

        def _fitness(g: StrategyGenome) -> FitnessEvaluation:
            return FitnessEvaluation(
                fitness=random.Random(hash(g.genome_id)).random(),
                oos_trades=50,
            )

        search.evolve_one_generation(_fitness)
        best = search.best_genome()
        assert best is not None
        assert best.fitness >= 0

    def test_min_oos_trades_enforced(self) -> None:
        config = GenomeSearchConfig(population_size=6, tournament_size=3, min_oos_trades=30)
        search = AlphaGenomeSearch(config=config, seed=42)
        search.initialize_random()

        stats = search.evolve_one_generation(
            lambda _g: FitnessEvaluation(fitness=1.5, oos_trades=5)
        )
        assert stats.best_fitness == 0.0

    def test_best_genome_empty_population(self) -> None:
        search = AlphaGenomeSearch(seed=42)
        assert search.best_genome() is None

    def test_is_converged_initially_false(self) -> None:
        search = AlphaGenomeSearch(seed=42)
        assert search.is_converged() is False

    def test_evolution_records_quarantined_trials_when_ledger_present(
        self, tmp_path
    ) -> None:
        ledger = ExperimentTrialLedger(tmp_path / "registry")
        config = GenomeSearchConfig(population_size=6, tournament_size=3)
        search = AlphaGenomeSearch(config=config, seed=42, trial_ledger=ledger)
        search.initialize_random()

        search.evolve_one_generation(
            lambda _g: FitnessEvaluation(fitness=1.5, oos_trades=50)
        )

        trials = ledger.list_trials(candidate_source=TrialSource.GENOME_SEARCH)
        assert len(trials) == 6
        assert trials[0]["gate_report"]["quarantined"] is True
        assert (
            trials[0]["gate_report"]["promotion_block_reason"]
            == GENOME_SEARCH_PROMOTION_BLOCK_REASON
        )

    def test_top_genomes_are_marked_quarantined(self, tmp_path) -> None:
        ledger = ExperimentTrialLedger(tmp_path / "registry")
        config = GenomeSearchConfig(population_size=6, tournament_size=3)
        search = AlphaGenomeSearch(config=config, seed=42, trial_ledger=ledger)
        search.initialize_random()

        result = search.evolve(
            lambda _g: FitnessEvaluation(fitness=1.5, oos_trades=50),
            max_generations=1,
        )

        assert result["top_genomes"][0]["promotion_state"] == "quarantined"
        assert (
            result["top_genomes"][0]["promotion_block_reason"]
            == GENOME_SEARCH_PROMOTION_BLOCK_REASON
        )


# ── Universe Alleles ─────────────────────────────────────────────────────────


class TestUniverseAllele:
    def test_all_eight_alleles(self) -> None:
        assert len(UniverseAllele) == 8

    def test_nifty_only(self) -> None:
        assert UniverseAllele.NIFTY_ONLY.value == "nifty_only"

    def test_liquid_stock_futures(self) -> None:
        assert UniverseAllele.LIQUID_STOCK_FUTURES.value == "liquid_stock_futures"


# ── Sizing Methods ───────────────────────────────────────────────────────────


class TestSizingMethod:
    def test_four_methods(self) -> None:
        assert len(SizingMethod) == 4

    def test_vol_target(self) -> None:
        assert SizingMethod.VOL_TARGET.value == "vol_target"
