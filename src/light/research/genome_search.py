# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Alpha genome search — evolutionary strategy discovery.

Represents trading strategies as 6-gene genomes and uses evolutionary
algorithms (tournament selection, gene-level crossover, component
mutation) to explore the strategy space.

Architecture reference: Section 13.8 — Alpha Genome Search.
"""

from __future__ import annotations

import math
import random
import uuid
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from light.research.trial_ledger import (
    GENOME_SEARCH_PROMOTION_BLOCK_REASON,
    ExperimentTrialLedger,
    TrialSource,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# ── Gene Allele Enums ────────────────────────────────────────────────────────


class UniverseAllele(Enum):
    """Possible universe gene values."""

    NIFTY_ONLY = "nifty_only"
    BANKNIFTY_ONLY = "banknifty_only"
    NIFTY_AND_BANKNIFTY = "nifty_and_banknifty"
    TOP_20_FNO = "top_20_fno"
    TOP_50_FNO = "top_50_fno"
    NIFTY50_EQUITY = "nifty50_equity"
    SECTOR_ETFS = "sector_etfs"
    LIQUID_STOCK_FUTURES = "liquid_stock_futures"


class Direction(Enum):
    LONG_ONLY = "long_only"
    SHORT_ONLY = "short_only"
    LONG_SHORT = "long_short"


class Confirmation(Enum):
    NONE = "none"
    VOLUME = "volume"
    BREADTH = "breadth"
    VIX_FILTER = "vix_filter"


class EntryTiming(Enum):
    SIGNAL_BAR_CLOSE = "signal_bar_close"
    NEXT_BAR_OPEN = "next_bar_open"
    VWAP_NEXT_BAR = "vwap_next_bar"


class SizingMethod(Enum):
    FIXED_FRACTION = "fixed_fraction"
    VOL_TARGET = "vol_target"
    KELLY_FRACTION = "kelly_fraction"
    EQUAL_WEIGHT = "equal_weight"


# ── Signal Expression Tree ───────────────────────────────────────────────────

SIGNAL_OPERATORS: list[str] = [
    # Time-series
    "returns",
    "sma",
    "ema",
    "std",
    "zscore",
    "rsi",
    "atr",
    "volume_ratio",
    "max_rolling",
    "min_rolling",
    # Cross-sectional
    "rank_cross_sectional",
    # Derivatives
    "iv_percentile",
    "skew_25d",
    "pcr_change",
    # Flow
    "fii_flow_zscore",
    "breadth_ratio",
    # Arithmetic
    "add",
    "subtract",
    "multiply",
    "divide",
    "abs",
    "sign",
    # Logical
    "greater_than",
    "less_than",
    "and_op",
    "or_op",
    "not_op",
    # Temporal
    "lag",
    "diff",
]

MAX_EXPRESSION_DEPTH = 5

PERIOD_CHOICES: list[int] = [5, 10, 20, 50, 100, 200]


@dataclass(frozen=True)
class ExpressionNode:
    """A node in a signal expression tree."""

    operator: str
    period: int = 20
    children: tuple[ExpressionNode, ...] = ()

    @property
    def depth(self) -> int:
        if not self.children:
            return 1
        return 1 + max(c.depth for c in self.children)

    def to_formula(self) -> str:
        if not self.children:
            return f"{self.operator}({self.period})"
        child_strs = ", ".join(c.to_formula() for c in self.children)
        return f"{self.operator}({child_strs})"


def random_expression(
    max_depth: int = MAX_EXPRESSION_DEPTH,
    rng: random.Random | None = None,
) -> ExpressionNode:
    """Generate a random expression tree with bounded depth."""
    if rng is None:
        rng = random.Random()

    if max_depth <= 1:
        op = rng.choice(SIGNAL_OPERATORS[:10])  # leaf-friendly ops
        period = rng.choice(PERIOD_CHOICES)
        return ExpressionNode(operator=op, period=period)

    arithmetic_ops = ["add", "subtract", "multiply"]
    if rng.random() < 0.4 and max_depth > 2:
        op = rng.choice(arithmetic_ops)
        left = random_expression(max_depth - 1, rng)
        right = random_expression(max_depth - 1, rng)
        return ExpressionNode(operator=op, children=(left, right))

    op = rng.choice(SIGNAL_OPERATORS[:10])
    period = rng.choice(PERIOD_CHOICES)
    return ExpressionNode(operator=op, period=period)


# ── Gene Data Structures ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class EntryGene:
    direction: Direction = Direction.LONG_ONLY
    signal_threshold: float = 0.0
    confirmation: Confirmation = Confirmation.NONE
    timing: EntryTiming = EntryTiming.NEXT_BAR_OPEN

    def encode(self) -> list[str]:
        return [
            self.direction.value,
            str(round(self.signal_threshold, 2)),
            self.confirmation.value,
            self.timing.value,
        ]


@dataclass(frozen=True)
class ExitGene:
    max_holding_days: int = 20
    stop_loss_atr_mult: float = 2.0
    take_profit_atr_mult: float = 4.0
    trailing_stop: bool = False
    signal_reversal_exit: bool = True
    time_decay_exit: bool = False

    def encode(self) -> list[str]:
        return [
            str(self.max_holding_days),
            str(round(self.stop_loss_atr_mult, 1)),
            str(round(self.take_profit_atr_mult, 1)),
            str(int(self.trailing_stop)),
            str(int(self.signal_reversal_exit)),
            str(int(self.time_decay_exit)),
        ]


@dataclass(frozen=True)
class SizingGene:
    method: SizingMethod = SizingMethod.FIXED_FRACTION
    vol_target_pct: float = 12.0
    max_position_pct: float = 20.0

    def encode(self) -> list[str]:
        return [
            self.method.value,
            str(round(self.vol_target_pct, 1)),
            str(round(self.max_position_pct, 1)),
        ]


@dataclass(frozen=True)
class FilterGene:
    trend_filter: bool = False
    vol_filter: bool = False
    liquidity_filter: bool = True
    calendar_filter: bool = False

    def encode(self) -> list[str]:
        return [
            str(int(self.trend_filter)),
            str(int(self.vol_filter)),
            str(int(self.liquidity_filter)),
            str(int(self.calendar_filter)),
        ]


# ── Strategy Genome ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StrategyGenome:
    """A complete 6-gene strategy genome."""

    genome_id: str
    genome_version: str = "1.0"
    universe_gene: UniverseAllele = UniverseAllele.NIFTY50_EQUITY
    signal_gene: ExpressionNode = field(
        default_factory=lambda: ExpressionNode(operator="returns", period=20)
    )
    entry_gene: EntryGene = field(default_factory=EntryGene)
    exit_gene: ExitGene = field(default_factory=ExitGene)
    sizing_gene: SizingGene = field(default_factory=SizingGene)
    filter_gene: FilterGene = field(default_factory=FilterGene)
    parent_ids: tuple[str, ...] = ()
    mutation_history: tuple[str, ...] = ()
    generation: int = 0
    fitness: float = 0.0

    def encode(self) -> list[str]:
        """Encode genome to categorical vector for diversity measurement."""
        encoded: list[str] = [self.universe_gene.value]
        encoded.append(self.signal_gene.to_formula())
        encoded.extend(self.entry_gene.encode())
        encoded.extend(self.exit_gene.encode())
        encoded.extend(self.sizing_gene.encode())
        encoded.extend(self.filter_gene.encode())
        return encoded

    def to_dict(self) -> dict[str, Any]:
        return {
            "genome_id": self.genome_id,
            "genome_version": self.genome_version,
            "universe_gene": self.universe_gene.value,
            "signal_gene": self.signal_gene.to_formula(),
            "entry_gene": {
                "direction": self.entry_gene.direction.value,
                "signal_threshold": self.entry_gene.signal_threshold,
                "confirmation": self.entry_gene.confirmation.value,
                "timing": self.entry_gene.timing.value,
            },
            "exit_gene": {
                "max_holding_days": self.exit_gene.max_holding_days,
                "stop_loss_atr_mult": self.exit_gene.stop_loss_atr_mult,
                "take_profit_atr_mult": self.exit_gene.take_profit_atr_mult,
                "trailing_stop": self.exit_gene.trailing_stop,
                "signal_reversal_exit": self.exit_gene.signal_reversal_exit,
            },
            "sizing_gene": {
                "method": self.sizing_gene.method.value,
                "vol_target_pct": self.sizing_gene.vol_target_pct,
                "max_position_pct": self.sizing_gene.max_position_pct,
            },
            "filter_gene": {
                "trend_filter": self.filter_gene.trend_filter,
                "vol_filter": self.filter_gene.vol_filter,
                "liquidity_filter": self.filter_gene.liquidity_filter,
                "calendar_filter": self.filter_gene.calendar_filter,
            },
            "parent_ids": list(self.parent_ids),
            "mutation_history": list(self.mutation_history),
            "generation": self.generation,
            "fitness": self.fitness,
        }


# ── Config & Stats ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GenomeSearchConfig:
    """Configuration for the evolutionary search."""

    population_size: int = 50
    mutation_rate: float = 0.15
    crossover_rate: float = 0.70
    elitism_fraction: float = 0.10
    max_generations: int = 50
    tournament_size: int = 5
    min_oos_trades: int = 30
    convergence_window: int = 5
    convergence_threshold: float = 0.01
    min_diversity: float = 0.2

    def __post_init__(self) -> None:
        if self.population_size < 4:
            raise ValueError("population_size must be >= 4")
        if not 0 <= self.mutation_rate <= 1:
            raise ValueError("mutation_rate must be in [0, 1]")
        if not 0 <= self.crossover_rate <= 1:
            raise ValueError("crossover_rate must be in [0, 1]")
        if self.max_generations < 1:
            raise ValueError("max_generations must be >= 1")
        if self.tournament_size < 2:
            raise ValueError("tournament_size must be >= 2")


@dataclass(frozen=True)
class GenerationStats:
    """Statistics for one generation."""

    generation: int
    best_fitness: float
    mean_fitness: float
    median_fitness: float
    diversity: float
    n_passing: int


@dataclass(frozen=True)
class FitnessEvaluation:
    """Fitness result emitted by the research harness for one genome."""

    fitness: float
    oos_trades: int


def _coerce_fitness_evaluation(
    result: FitnessEvaluation | tuple[float, int],
) -> FitnessEvaluation:
    if isinstance(result, FitnessEvaluation):
        evaluation = result
    elif (
        isinstance(result, tuple)
        and len(result) == 2
        and isinstance(result[0], int | float)
        and isinstance(result[1], int)
    ):
        evaluation = FitnessEvaluation(fitness=float(result[0]), oos_trades=result[1])
    else:
        raise TypeError(
            "fitness_fn must return FitnessEvaluation or a (fitness, oos_trades) tuple"
        )

    if evaluation.oos_trades < 0:
        raise ValueError(f"oos_trades must be >= 0, got {evaluation.oos_trades}")
    return evaluation


# ── Genome Factory ───────────────────────────────────────────────────────────


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def random_genome(
    generation: int = 0, rng: random.Random | None = None
) -> StrategyGenome:
    """Generate a fully random genome."""
    if rng is None:
        rng = random.Random()

    return StrategyGenome(
        genome_id=uuid.uuid4().hex[:12],
        universe_gene=rng.choice(list(UniverseAllele)),
        signal_gene=random_expression(max_depth=3, rng=rng),
        entry_gene=EntryGene(
            direction=rng.choice(list(Direction)),
            signal_threshold=round(rng.uniform(-3.0, 3.0), 2),
            confirmation=rng.choice(list(Confirmation)),
            timing=rng.choice(list(EntryTiming)),
        ),
        exit_gene=ExitGene(
            max_holding_days=rng.randint(1, 60),
            stop_loss_atr_mult=round(rng.uniform(0.5, 5.0), 1),
            take_profit_atr_mult=round(rng.uniform(1.0, 10.0), 1),
            trailing_stop=rng.choice([True, False]),
            signal_reversal_exit=rng.choice([True, False]),
        ),
        sizing_gene=SizingGene(
            method=rng.choice(list(SizingMethod)),
            vol_target_pct=round(rng.uniform(5.0, 30.0), 1),
            max_position_pct=round(rng.uniform(5.0, 50.0), 1),
        ),
        filter_gene=FilterGene(
            trend_filter=rng.choice([True, False]),
            vol_filter=rng.choice([True, False]),
            liquidity_filter=rng.choice([True, False]),
            calendar_filter=rng.choice([True, False]),
        ),
        generation=generation,
    )


# ── Evolutionary Operators ───────────────────────────────────────────────────


def gene_level_crossover(
    parent_a: StrategyGenome,
    parent_b: StrategyGenome,
    generation: int,
    rng: random.Random | None = None,
) -> StrategyGenome:
    """Crossover: each of 6 genes independently inherits from A or B."""
    if rng is None:
        rng = random.Random()

    return StrategyGenome(
        genome_id=uuid.uuid4().hex[:12],
        universe_gene=(
            parent_a.universe_gene if rng.random() < 0.5 else parent_b.universe_gene
        ),
        signal_gene=(
            parent_a.signal_gene if rng.random() < 0.5 else parent_b.signal_gene
        ),
        entry_gene=(
            parent_a.entry_gene if rng.random() < 0.5 else parent_b.entry_gene
        ),
        exit_gene=(
            parent_a.exit_gene if rng.random() < 0.5 else parent_b.exit_gene
        ),
        sizing_gene=(
            parent_a.sizing_gene if rng.random() < 0.5 else parent_b.sizing_gene
        ),
        filter_gene=(
            parent_a.filter_gene if rng.random() < 0.5 else parent_b.filter_gene
        ),
        parent_ids=(parent_a.genome_id, parent_b.genome_id),
        mutation_history=("crossover",),
        generation=generation,
    )


def component_mutation(
    genome: StrategyGenome,
    generation: int,
    rng: random.Random | None = None,
) -> StrategyGenome:
    """Mutate exactly one random gene component."""
    if rng is None:
        rng = random.Random()

    gene_idx = rng.randint(0, 5)
    gene_names = ["universe", "signal", "entry", "exit", "sizing", "filter"]
    mutated_gene = gene_names[gene_idx]

    kwargs: dict[str, Any] = {
        "genome_id": uuid.uuid4().hex[:12],
        "universe_gene": genome.universe_gene,
        "signal_gene": genome.signal_gene,
        "entry_gene": genome.entry_gene,
        "exit_gene": genome.exit_gene,
        "sizing_gene": genome.sizing_gene,
        "filter_gene": genome.filter_gene,
        "parent_ids": (genome.genome_id,),
        "mutation_history": (*genome.mutation_history, f"mutate_{mutated_gene}"),
        "generation": generation,
    }

    if gene_idx == 0:
        kwargs["universe_gene"] = rng.choice(list(UniverseAllele))
    elif gene_idx == 1:
        kwargs["signal_gene"] = random_expression(max_depth=3, rng=rng)
    elif gene_idx == 2:
        kwargs["entry_gene"] = EntryGene(
            direction=rng.choice(list(Direction)),
            signal_threshold=round(rng.uniform(-3.0, 3.0), 2),
            confirmation=rng.choice(list(Confirmation)),
            timing=rng.choice(list(EntryTiming)),
        )
    elif gene_idx == 3:
        kwargs["exit_gene"] = ExitGene(
            max_holding_days=rng.randint(1, 60),
            stop_loss_atr_mult=round(rng.uniform(0.5, 5.0), 1),
            take_profit_atr_mult=round(rng.uniform(1.0, 10.0), 1),
            trailing_stop=rng.choice([True, False]),
            signal_reversal_exit=rng.choice([True, False]),
        )
    elif gene_idx == 4:
        kwargs["sizing_gene"] = SizingGene(
            method=rng.choice(list(SizingMethod)),
            vol_target_pct=round(rng.uniform(5.0, 30.0), 1),
            max_position_pct=round(rng.uniform(5.0, 50.0), 1),
        )
    else:
        kwargs["filter_gene"] = FilterGene(
            trend_filter=rng.choice([True, False]),
            vol_filter=rng.choice([True, False]),
            liquidity_filter=rng.choice([True, False]),
            calendar_filter=rng.choice([True, False]),
        )

    return StrategyGenome(**kwargs)


def tournament_select(
    population: list[StrategyGenome],
    k: int = 5,
    rng: random.Random | None = None,
) -> StrategyGenome:
    """Select best-fitness individual from k random candidates.

    Raises:
        ValueError: If population is smaller than k.
    """
    if len(population) < k:
        raise ValueError(f"Population ({len(population)}) smaller than tournament size ({k})")
    if rng is None:
        rng = random.Random()

    candidates = rng.sample(population, k)
    return max(candidates, key=lambda g: g.fitness)


# ── Diversity Measurement ────────────────────────────────────────────────────


def hamming_distance(a: list[str], b: list[str]) -> float:
    """Normalised Hamming distance between two encoded genomes."""
    if not a or not b:
        return 1.0
    length = max(len(a), len(b))
    mismatches = sum(
        1 for i in range(length) if i >= len(a) or i >= len(b) or a[i] != b[i]
    )
    return mismatches / length


def assign_rank_fitness(population: list[StrategyGenome]) -> list[StrategyGenome]:
    """Return population with rank-based fitness in [0, 1].

    Rank-based fitness is scale-invariant and prevents fitness-proportionate
    selection from being dominated by outliers.  Returns new genome objects
    since StrategyGenome is frozen.
    """
    if not population:
        return []
    ranked = sorted(range(len(population)), key=lambda i: population[i].fitness)
    result: list[StrategyGenome] = list(population)
    for rank, idx in enumerate(ranked):
        old = population[idx]
        result[idx] = StrategyGenome(
            genome_id=old.genome_id,
            genome_version=old.genome_version,
            universe_gene=old.universe_gene,
            signal_gene=old.signal_gene,
            entry_gene=old.entry_gene,
            exit_gene=old.exit_gene,
            sizing_gene=old.sizing_gene,
            filter_gene=old.filter_gene,
            parent_ids=old.parent_ids,
            mutation_history=old.mutation_history,
            generation=old.generation,
            fitness=(rank + 1) / len(population),
        )
    return result


def population_diversity(population: list[StrategyGenome]) -> float:
    """Shannon entropy averaged across gene positions.

    O(n*L) instead of O(n^2*L) pairwise Hamming.  Returns average
    bits per position — higher means more diverse.
    """
    if len(population) < 2:
        return 1.0

    encoded = [g.encode() for g in population]
    if not encoded or not encoded[0]:
        return 1.0

    n_positions = len(encoded[0])
    total_entropy = 0.0

    for pos in range(n_positions):
        alleles = [e[pos] if pos < len(e) else "" for e in encoded]
        freqs = Counter(alleles)
        n = len(alleles)
        h = -sum(
            (c / n) * math.log2(c / n) for c in freqs.values() if c > 0
        )
        total_entropy += h

    return total_entropy / n_positions


# ── Alpha Genome Search Engine ───────────────────────────────────────────────


class AlphaGenomeSearch:
    """Evolutionary search engine for strategy genomes.

    Manages populations, runs the evolutionary loop, and tracks
    generation statistics.  Fitness evaluation is delegated to an
    external callable.
    """

    def __init__(
        self,
        config: GenomeSearchConfig | None = None,
        seed: int | None = None,
        trial_ledger: ExperimentTrialLedger | None = None,
    ) -> None:
        self.config = config or GenomeSearchConfig()
        self.rng = random.Random(seed)
        self.population: list[StrategyGenome] = []
        self.generation_history: list[GenerationStats] = []
        self._current_generation = 0
        self.trial_ledger = trial_ledger
        self._latest_trial_ids: dict[str, str] = {}

    # ── Initialisation ───────────────────────────────────────────────────

    def initialize_random(self) -> None:
        """Fill population with random genomes."""
        self.population = [
            random_genome(generation=0, rng=self.rng)
            for _ in range(self.config.population_size)
        ]
        self._current_generation = 0

    def initialize_seeded(
        self,
        seeds: list[StrategyGenome],
        fill_random: bool = True,
    ) -> None:
        """Seed population from known-good genomes, fill rest randomly.

        Raises:
            ValueError: If seeds exceed population_size.
        """
        if len(seeds) > self.config.population_size:
            raise ValueError(
                f"Too many seeds ({len(seeds)}) for population ({self.config.population_size})"
            )

        self.population = list(seeds)
        if fill_random:
            while len(self.population) < self.config.population_size:
                self.population.append(
                    random_genome(generation=0, rng=self.rng)
                )
        self._current_generation = 0

    # ── One Generation ───────────────────────────────────────────────────

    def evolve_one_generation(
        self,
        fitness_fn: Callable[[StrategyGenome], FitnessEvaluation | tuple[float, int]],
    ) -> GenerationStats:
        """Run one evolutionary generation.

        1. Evaluate all genomes via *fitness_fn*.
        2. Record stats.
        3. Elitism, selection, crossover, mutation → new population.

        Returns:
            Statistics for this generation.
        """
        # Evaluate fitness
        evaluated: list[StrategyGenome] = []
        for genome in self.population:
            evaluation = _coerce_fitness_evaluation(fitness_fn(genome))
            fit = (
                evaluation.fitness
                if evaluation.oos_trades >= self.config.min_oos_trades
                else 0.0
            )
            self._record_trial(genome, evaluation=evaluation, applied_fitness=fit)
            evaluated.append(
                StrategyGenome(
                    genome_id=genome.genome_id,
                    genome_version=genome.genome_version,
                    universe_gene=genome.universe_gene,
                    signal_gene=genome.signal_gene,
                    entry_gene=genome.entry_gene,
                    exit_gene=genome.exit_gene,
                    sizing_gene=genome.sizing_gene,
                    filter_gene=genome.filter_gene,
                    parent_ids=genome.parent_ids,
                    mutation_history=genome.mutation_history,
                    generation=genome.generation,
                    fitness=fit,
                )
            )

        evaluated.sort(key=lambda g: g.fitness, reverse=True)

        # Stats
        fitnesses = [g.fitness for g in evaluated]
        sorted_fit = sorted(fitnesses)
        mid = len(sorted_fit) // 2
        median = (
            sorted_fit[mid]
            if len(sorted_fit) % 2 == 1
            else (sorted_fit[mid - 1] + sorted_fit[mid]) / 2
        )

        stats = GenerationStats(
            generation=self._current_generation,
            best_fitness=max(fitnesses),
            mean_fitness=sum(fitnesses) / len(fitnesses),
            median_fitness=median,
            diversity=population_diversity(evaluated),
            n_passing=sum(1 for f in fitnesses if f > 0.5),
        )
        self.generation_history.append(stats)

        # Build next generation
        n_elite = max(1, int(self.config.elitism_fraction * len(evaluated)))
        next_pop: list[StrategyGenome] = list(evaluated[:n_elite])

        self._current_generation += 1

        while len(next_pop) < self.config.population_size:
            k = min(self.config.tournament_size, len(evaluated))
            parent_a = tournament_select(evaluated, k=k, rng=self.rng)
            parent_b = tournament_select(evaluated, k=k, rng=self.rng)

            roll = self.rng.random()
            if roll < self.config.crossover_rate:
                child = gene_level_crossover(
                    parent_a, parent_b, self._current_generation, self.rng
                )
            elif roll < self.config.crossover_rate + self.config.mutation_rate:
                child = component_mutation(
                    parent_a, self._current_generation, self.rng
                )
            else:
                # Reproduction (copy parent)
                child = StrategyGenome(
                    genome_id=uuid.uuid4().hex[:12],
                    universe_gene=parent_a.universe_gene,
                    signal_gene=parent_a.signal_gene,
                    entry_gene=parent_a.entry_gene,
                    exit_gene=parent_a.exit_gene,
                    sizing_gene=parent_a.sizing_gene,
                    filter_gene=parent_a.filter_gene,
                    parent_ids=(parent_a.genome_id,),
                    mutation_history=("reproduction",),
                    generation=self._current_generation,
                )
            next_pop.append(child)

        self.population = next_pop[: self.config.population_size]
        return stats

    # ── Full Search ──────────────────────────────────────────────────────

    def evolve(
        self,
        fitness_fn: Callable[[StrategyGenome], FitnessEvaluation | tuple[float, int]],
        max_generations: int | None = None,
    ) -> dict[str, Any]:
        """Run the full evolutionary search.

        Returns:
            Dict with top_genomes, generation_history, total_evaluations,
            convergence_reason.
        """
        max_gen = max_generations or self.config.max_generations
        convergence_reason = "max_generations"

        for _ in range(max_gen):
            stats = self.evolve_one_generation(fitness_fn)

            # Check convergence: diversity
            if stats.diversity < self.config.min_diversity:
                convergence_reason = "low_diversity"
                break

            # Check convergence: fitness plateau
            w = self.config.convergence_window
            if len(self.generation_history) >= w:
                recent_means = [
                    s.mean_fitness for s in self.generation_history[-w:]
                ]
                improvement = max(recent_means) - min(recent_means)
                if improvement < self.config.convergence_threshold:
                    convergence_reason = "fitness_plateau"
                    break

        # Collect top genomes
        ranked = sorted(self.population, key=lambda g: g.fitness, reverse=True)
        top_n = min(10, len(ranked))

        return {
            "top_genomes": [self._export_genome(g) for g in ranked[:top_n]],
            "generation_history": [
                {
                    "generation": s.generation,
                    "best_fitness": s.best_fitness,
                    "mean_fitness": s.mean_fitness,
                    "median_fitness": s.median_fitness,
                    "diversity": s.diversity,
                    "n_passing": s.n_passing,
                }
                for s in self.generation_history
            ],
            "total_evaluations": sum(
                self.config.population_size
                for _ in self.generation_history
            ),
            "convergence_reason": convergence_reason,
        }

    # ── Queries ──────────────────────────────────────────────────────────

    def is_converged(self) -> bool:
        """Check whether the search has converged."""
        if not self.generation_history:
            return False

        latest = self.generation_history[-1]
        if latest.diversity < self.config.min_diversity:
            return True

        w = self.config.convergence_window
        if len(self.generation_history) >= w:
            recent = [s.mean_fitness for s in self.generation_history[-w:]]
            if max(recent) - min(recent) < self.config.convergence_threshold:
                return True

        return False

    def best_genome(self) -> StrategyGenome | None:
        """Return the highest-fitness genome in the current population."""
        if not self.population:
            return None
        return max(self.population, key=lambda g: g.fitness)

    def _record_trial(
        self,
        genome: StrategyGenome,
        *,
        evaluation: FitnessEvaluation,
        applied_fitness: float,
    ) -> None:
        if self.trial_ledger is None:
            return

        trial_id = self.trial_ledger.record_trial(
            candidate_id=genome.genome_id,
            candidate_source=TrialSource.GENOME_SEARCH,
            metrics={
                "generation": genome.generation,
                "raw_fitness": evaluation.fitness,
                "fitness_after_trade_floor": applied_fitness,
                "oos_trades": evaluation.oos_trades,
            },
            gate_report={
                "all_passed": False,
                "quarantined": True,
                "min_oos_trades_gate": evaluation.oos_trades
                >= self.config.min_oos_trades,
                "fitness_retained": applied_fitness > 0.0,
                "failure_reasons": [GENOME_SEARCH_PROMOTION_BLOCK_REASON],
                "promotion_block_reason": GENOME_SEARCH_PROMOTION_BLOCK_REASON,
            },
            metadata={"genome": genome.to_dict()},
        )
        self._latest_trial_ids[genome.genome_id] = trial_id

    def _export_genome(self, genome: StrategyGenome) -> dict[str, Any]:
        payload = genome.to_dict()
        payload["promotion_state"] = "quarantined"
        payload["promotion_block_reason"] = GENOME_SEARCH_PROMOTION_BLOCK_REASON
        payload["latest_trial_id"] = self._latest_trial_ids.get(genome.genome_id)
        return payload
