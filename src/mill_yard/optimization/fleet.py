"""Loader fleets as an outer, enumerated design level.

A fleet is a count per loader type from a catalogue. Counts are integers and
the useful range is small, so fleets are enumerated rather than given to the
continuous solvers. For each fleet, the inner problem (policy, layout, or a
later joint problem) is rebuilt with that fleet and either evaluated at its
baseline design (screening) or solved.

Homogeneous and mixed studies use the same code: a catalogue with one type
gives homogeneous fleets, and several types give mixed ones. Fleets keep the
inner problem's objective unchanged. With a relative objective, the baselines
therefore stay those of the reference fleet, so fleets are comparable.

Fleet edits go through ``YardDesign`` and ``compose_scenario``: a resolved
scenario is decomposed into its inputs, its loaders are replaced, and it is
recomposed with the same validation as a yard loaded from YAML.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from itertools import product
from math import isfinite

from mill_yard.model.configuration import (
    InfeedDesign,
    InitialConditions,
    InitialStock,
    LoaderDesign,
    LoaderStart,
    PileDesign,
    ScheduledArrival,
    TruckSchedule,
    YardDesign,
    compose_scenario,
)
from mill_yard.model.scenario import YardScenario
from mill_yard.model.types import Point
from mill_yard.optimization.layout import LayoutProblem
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import Evaluation


@dataclass(frozen=True)
class LoaderType:
    """One kind of loader and where each unit of it starts the day.

    Loader ``k`` of this type (1-based) is named ``<name>_<k>`` and starts at
    ``parking[k - 1]``, so a type's positions do not depend on the other types'
    counts. ``relative_cost`` is optional; when every type has one, a fleet's
    cost index is the sum over its loaders.
    """

    name: str
    capacity: float
    speed: float
    pickup_rate: float
    deposit_rate: float
    parking: tuple[Point, ...]
    relative_cost: float | None = None

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name or "_" in self.name:
            raise ValueError("Loader type names must be nonempty and contain no underscore")
        object.__setattr__(self, "parking", tuple(self.parking))
        if not self.parking:
            raise ValueError(f"Loader type {self.name} needs at least one parking position")
        if self.relative_cost is not None and (
            not isfinite(self.relative_cost) or self.relative_cost <= 0
        ):
            raise ValueError(f"Loader type {self.name} needs a positive relative_cost")
        # LoaderDesign has no validation of its own; YardDesign checks it on use.
        self.design(1)

    def design(self, index: int) -> LoaderDesign:
        return LoaderDesign(
            f"{self.name}_{index}", self.capacity, self.speed, self.pickup_rate, self.deposit_rate
        )


@dataclass(frozen=True)
class Fleet:
    """Loader counts per type, in catalogue order (zero counts kept)."""

    counts: tuple[tuple[str, int], ...]

    @property
    def size(self) -> int:
        return sum(count for _, count in self.counts)

    @property
    def label(self) -> str:
        """For example ``heavy2+light1``; zero-count types are omitted."""
        return "+".join(f"{name}{count}" for name, count in self.counts if count) or "empty"

    def as_dict(self) -> dict[str, int]:
        return dict(self.counts)


@dataclass(frozen=True)
class FleetCatalogue:
    """Available loader types; builds fleets and the loaders they contain."""

    types: tuple[LoaderType, ...]

    def __post_init__(self):
        object.__setattr__(self, "types", tuple(self.types))
        names = [t.name for t in self.types]
        if not names or len(set(names)) != len(names):
            raise ValueError("A fleet catalogue needs uniquely named loader types")

    def fleet(self, counts: Mapping[str, int]) -> Fleet:
        names = {t.name for t in self.types}
        unknown = set(counts) - names
        if unknown:
            raise ValueError(f"Unknown loader types: {', '.join(sorted(unknown))}")
        resolved = []
        for loader_type in self.types:
            count = counts.get(loader_type.name, 0)
            if type(count) is not int or count < 0:
                raise ValueError(f"Count of {loader_type.name} must be a nonnegative integer")
            if count > len(loader_type.parking):
                raise ValueError(
                    f"{count} {loader_type.name} loaders need {count} parking positions; "
                    f"the catalogue lists {len(loader_type.parking)}"
                )
            resolved.append((loader_type.name, count))
        fleet = Fleet(tuple(resolved))
        if fleet.size == 0:
            raise ValueError("A fleet needs at least one loader")
        return fleet

    def cost(self, fleet: Fleet) -> float | None:
        """Sum of relative costs, or None unless every type has one."""
        costs = {t.name: t.relative_cost for t in self.types}
        if any(costs[name] is None for name, count in fleet.counts if count):
            return None
        return sum(costs[name] * count for name, count in fleet.counts if count)

    def loaders(self, fleet: Fleet) -> tuple[tuple[LoaderDesign, ...], tuple[LoaderStart, ...]]:
        """Loader designs and starting positions, ordered by type then index."""
        designs, starts = [], []
        for loader_type, (_, count) in zip(self.types, fleet.counts, strict=True):
            for index in range(1, count + 1):
                design = loader_type.design(index)
                designs.append(design)
                starts.append(LoaderStart(design.id, loader_type.parking[index - 1]))
        return tuple(designs), tuple(starts)

    def grid(self, ranges: Mapping[str, tuple[int, int]], extra=()) -> tuple[Fleet, ...]:
        """Every combination of inclusive count ranges, then ``extra`` fleets.

        Types missing from ``ranges`` get zero. Empty fleets are skipped and
        duplicates removed, keeping the first occurrence.
        """
        names = [t.name for t in self.types]
        unknown = set(ranges) - set(names)
        if unknown:
            raise ValueError(f"Unknown loader types: {', '.join(sorted(unknown))}")
        spans = []
        for name in names:
            low, high = ranges.get(name, (0, 0))
            if type(low) is not int or type(high) is not int or not 0 <= low <= high:
                raise ValueError(f"Range of {name} must be integers 0 <= low <= high")
            spans.append(range(low, high + 1))
        fleets = [
            self.fleet(dict(zip(names, counts, strict=True)))
            for counts in product(*spans)
            if sum(counts)
        ]
        fleets += [self.fleet(counts) for counts in extra]
        return tuple(dict.fromkeys(fleets))


def apply_fleet(
    yard: YardDesign, initial: InitialConditions, catalogue: FleetCatalogue, fleet: Fleet
) -> tuple[YardDesign, InitialConditions]:
    """Replace every loader and loader start with the fleet's."""
    loaders, starts = catalogue.loaders(fleet)
    return replace(yard, loaders=loaders), replace(initial, loaders=starts)


def decompose(scenario: YardScenario) -> tuple[YardDesign, TruckSchedule, InitialConditions]:
    """Split a resolved scenario back into its independent inputs (lossless)."""
    yard = YardDesign(
        stops=scenario.stops,
        piles=tuple(
            PileDesign(p.id, p.location, p.capacity, p.max_loaders) for p in scenario.piles
        ),
        infeeds=tuple(
            InfeedDesign(
                i.id, i.location, i.capacity, i.consumption_rate, i.low, i.target, i.max_loaders
            )
            for i in scenario.infeeds
        ),
        loaders=tuple(
            LoaderDesign(x.id, x.capacity, x.speed, x.pickup_rate, x.deposit_rate)
            for x in scenario.loaders
        ),
        unloading_areas=scenario.unloading_areas,
    )
    schedule = TruckSchedule(
        scenario.horizon,
        tuple(ScheduledArrival(a.time, a.quantity, a.id, a.area_id) for a in scenario.arrivals),
    )
    initial = InitialConditions(
        piles=tuple(InitialStock(p.id, p.initial) for p in scenario.piles),
        infeeds=tuple(InitialStock(i.id, i.initial) for i in scenario.infeeds),
        loaders=tuple(LoaderStart(x.id, x.location) for x in scenario.loaders),
    )
    return yard, schedule, initial


def scenario_with_fleet(
    scenario: YardScenario, catalogue: FleetCatalogue, fleet: Fleet
) -> YardScenario:
    """Recompose a scenario with another fleet; provenance and settings are kept."""
    yard, schedule, initial = decompose(scenario)
    yard, initial = apply_fleet(yard, initial, catalogue, fleet)
    composed = compose_scenario(
        yard,
        schedule,
        initial,
        wake_mode=scenario.wake_mode,
        wake_interval=scenario.wake_interval,
    )
    return replace(composed, configuration_sources=scenario.configuration_sources)


def problem_with_fleet(problem, catalogue: FleetCatalogue, fleet: Fleet):
    """Rebuild an inner problem with a fleet; its objective is unchanged.

    Problems may define ``with_fleet(catalogue, fleet)`` themselves; the two
    current problem types are handled here.
    """
    if hasattr(problem, "with_fleet"):
        return problem.with_fleet(catalogue, fleet)
    if isinstance(problem, PolicyParameterProblem):
        return replace(
            problem,
            scenarios={
                k: scenario_with_fleet(v, catalogue, fleet) for k, v in problem.scenarios.items()
            },
        )
    if isinstance(problem, LayoutProblem):
        yard, initial = apply_fleet(problem.yard, problem.initial, catalogue, fleet)
        return replace(problem, yard=yard, initial=initial)
    raise ValueError(f"Problem kind {problem.kind} does not support fleets")


@dataclass(frozen=True)
class FleetEvaluation:
    """One fleet's inner problem at its baseline design and, if solved, its best design."""

    fleet: Fleet
    cost: float | None
    baseline_x: tuple[float, ...]
    baseline: Evaluation
    best_x: tuple[float, ...]
    best: Evaluation
    result: object = None  # SolverResult when the fleet was optimized.

    def row(self, problem) -> dict:
        """A flat summary for tables: counts, cost, and the best design's outcomes."""
        details = self.best.details
        return {
            "fleet": self.fleet.label,
            **self.fleet.as_dict(),
            "loaders": self.fleet.size,
            "relative_cost": self.cost,
            "baseline_objective": self.baseline.objective,
            "objective": self.best.objective,
            "feasible": self.best.feasible,
            **{
                name: details.get(name)
                for name in (
                    "truck_wait_minutes",
                    "travel_metres",
                    "shortfall_tonnes",
                    "unfinished_trucks",
                )
            },
            "simulations": None if self.result is None else self.result.simulations,
        }


@dataclass(frozen=True)
class FleetStudy:
    """Enumerate fleets around one inner problem.

    ``mode="screen"`` evaluates every fleet at the inner problem's baseline
    design; all fleets' simulations run together in one pool. ``mode="optimize"``
    solves the inner problem for each fleet with ``settings``.
    """

    problem: object
    catalogue: FleetCatalogue
    fleets: tuple[Fleet, ...]
    mode: str = "screen"
    settings: object = None  # SolverSettings
    names: tuple[str, ...] = field(init=False, default=())

    def __post_init__(self):
        if self.mode not in ("screen", "optimize"):
            raise ValueError("Fleet study mode must be screen or optimize")
        object.__setattr__(self, "fleets", tuple(self.fleets))
        if not self.fleets:
            raise ValueError("A fleet study needs at least one fleet")
        labels = [f.label for f in self.fleets]
        if len(set(labels)) != len(labels):
            raise ValueError("Fleets must be unique")
        object.__setattr__(self, "names", tuple(labels))

    def inner(self, fleet: Fleet):
        return problem_with_fleet(self.problem, self.catalogue, fleet)

    def run(self, log: Callable | None = None) -> tuple[FleetEvaluation, ...]:
        from mill_yard.evaluations.runs import RunPool
        from mill_yard.optimization.solve import SolverSettings, solve

        settings = self.settings or SolverSettings()
        log = log or (lambda message: None)
        problems = [self.inner(fleet) for fleet in self.fleets]
        results = []
        if self.mode == "screen":
            xs = [tuple(v.baseline for v in p.variables) for p in problems]
            with RunPool(settings.workers) as pool:
                evaluations = _evaluate_together(problems, xs, pool)
            for fleet, x, evaluation in zip(self.fleets, xs, evaluations, strict=True):
                log(f"{fleet.label}: objective {evaluation.objective:.6g}")
                results.append(
                    FleetEvaluation(fleet, self.catalogue.cost(fleet), x, evaluation, x, evaluation)
                )
            return tuple(results)
        for fleet, problem in zip(self.fleets, problems, strict=True):
            log(f"Fleet {fleet.label}")
            result = solve(problem, settings, log=log)
            results.append(
                FleetEvaluation(
                    fleet,
                    self.catalogue.cost(fleet),
                    result.baseline_x,
                    result.baseline,
                    result.best_x,
                    result.best,
                    result,
                )
            )
        return tuple(results)


def _evaluate_together(problems, xs, pool) -> list[Evaluation]:
    """Run several problems' jobs in one pool batch, then reduce each in order."""
    groups = [p.jobs(x) if hasattr(p, "jobs") else None for p, x in zip(problems, xs, strict=True)]
    outcomes = pool.map(job for group in groups if group for job in group)
    evaluations, start = [], 0
    for problem, x, group in zip(problems, xs, groups, strict=True):
        if group is None:
            evaluations.append(problem.evaluate(x))
            continue
        evaluations.append(problem.reduce(x, outcomes[start : start + len(group)]))
        start += len(group)
    return evaluations
