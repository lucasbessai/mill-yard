"""Pareto sweep of truck wait against loader travel under a relative objective.

A relative objective scores each run as ``alpha * W/W_s + (1 - alpha) * D/D_s
+ shortfall_price * S``. Sweeping ``alpha`` traces the wait-travel trade-off:

- Each ``alpha`` is one solve. With warm starts, it begins at the best design
  simulated so far under that ``alpha`` (re-scored from the store, so choosing
  it costs nothing). Starting from the previous solve's optimum instead can
  strand a solve at an extreme: the travel-only optimum parks the loaders.
- Every solve shares one ``OutcomeStore``. Its signature excludes the objective,
  so designs simulated at one ``alpha`` or shortfall price are re-scored, not
  re-run, at every other.
- The front is taken over **every** simulated feasible design, not only each
  solve's optimum. That fills gaps a weighted sum cannot reach (non-convex parts
  of the front) and costs no extra simulation.

Designs are compared on relative wait ``W/W_s`` and relative travel ``D/D_s``
(each the mean over days of the per-day ratio) and shortfall in tonnes. A
design is on the front when no other design is at least as good in all three
and better in one. The baseline design is (1, 1) with its own shortfall.

A weighted sum can only reach the convex hull of the front. The
epsilon-constraint method checks that: ``epsilon_sweep`` minimizes relative wait
(plus priced shortfall) subject to relative travel <= epsilon for a grid of
epsilons. Each solve puts a progressive barrier on the travel constraint and
can share an alpha sweep's outcome store.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import fmean

from mill_yard.evaluations.objective import RelativeObjective
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.problem import (
    OutcomeStore,
    constraint_barriers,
    evaluate_serially,
    with_relative_objective,
)

SHORTFALL_TOLERANCE = 1e-6  # tonnes


@dataclass(frozen=True)
class DesignPoint:
    """One feasible simulated design in relative terms."""

    x: tuple[float, ...]
    relative_wait: float
    relative_travel: float
    shortfall_tonnes: float
    unfinished_trucks: float

    def objective(self, alpha: float, shortfall_price: float) -> float:
        return (
            alpha * self.relative_wait
            + (1 - alpha) * self.relative_travel
            + shortfall_price * self.shortfall_tonnes
        )

    def dominates(self, other: "DesignPoint") -> bool:
        mine = (self.relative_wait, self.relative_travel, self.shortfall_tonnes)
        theirs = (other.relative_wait, other.relative_travel, other.shortfall_tonnes)
        return all(a <= b for a, b in zip(mine, theirs, strict=True)) and mine != theirs


@dataclass(frozen=True)
class SweepSolve:
    """The optimum of one (alpha, shortfall price) solve."""

    alpha: float
    shortfall_price: float
    point: DesignPoint
    result: object  # SolverResult; its baseline is the warm start.


@dataclass(frozen=True)
class SweepResult:
    problem: object
    baseline: DesignPoint
    solves: tuple[SweepSolve, ...]
    points: tuple[DesignPoint, ...]
    front: tuple[DesignPoint, ...]
    store: OutcomeStore

    @property
    def simulations(self) -> int:
        return sum(s.result.simulations for s in self.solves)


def relative_point(problem, x, evaluation) -> DesignPoint:
    """Express an evaluation of a relative-objective problem in relative terms."""
    objective = problem.objective
    if not isinstance(objective, RelativeObjective):
        raise ValueError("Relative outcomes need a problem with a relative objective")
    details = evaluation.details
    days = details.get("scenarios") or {problem.scenario_id: details}
    waits, travels, shortfalls, unfinished = [], [], [], []
    for day_id, day in days.items():
        baseline = objective.baselines[day_id]
        waits.append(day["truck_wait_minutes"] / baseline.truck_wait_minutes)
        travels.append(day["travel_metres"] / baseline.travel_metres)
        shortfalls.append(day["shortfall_tonnes"])
        unfinished.append(day.get("unfinished_trucks", details.get("unfinished_trucks", 0.0)))
    shortfall = fmean(shortfalls)
    # Starvation integrates to float noise (about 1e-15 t) when infeeds never empty;
    # treat it as zero so it cannot decide dominance.
    shortfall = 0.0 if shortfall < SHORTFALL_TOLERANCE else shortfall
    return DesignPoint(tuple(x), fmean(waits), fmean(travels), shortfall, fmean(unfinished))


def store_points(problem, store: OutcomeStore) -> tuple[DesignPoint, ...]:
    """Every feasible design the store has simulated, in relative terms."""
    points = []
    for x, outcomes in store.outcomes.items():
        if not outcomes:
            continue
        evaluation = problem.reduce(x, outcomes)
        if evaluation.feasible:
            points.append(relative_point(problem, x, evaluation))
    return tuple(points)


def non_dominated(points: Sequence[DesignPoint]) -> tuple[DesignPoint, ...]:
    """Points no other point dominates, sorted by relative wait."""
    front = [p for p in points if not any(q.dominates(p) for q in points)]
    return tuple(sorted(front, key=lambda p: (p.relative_wait, p.relative_travel)))


def pareto_sweep(
    problem,
    alphas: Sequence[float],
    settings,
    *,
    shortfall_prices: Sequence[float] | None = None,
    warm_start: bool = True,
    store: OutcomeStore | None = None,
    log: Callable | None = None,
) -> SweepResult:
    """Solve the problem at each alpha (and shortfall price) and build the front.

    ``problem`` must use a relative objective; its baselines are kept for every
    solve. ``shortfall_prices`` defaults to the problem's own price. Alphas are
    solved in the given order; with ``warm_start`` each solve starts from the
    store's best feasible design under its own alpha and price (the baseline
    when the store is empty). Without it, every solve starts at the baseline.
    """
    from mill_yard.optimization.solve import solve

    objective = problem.objective
    if not isinstance(objective, RelativeObjective):
        raise ValueError("A Pareto sweep needs a relative objective (objective mode: relative)")
    alphas = tuple(float(a) for a in alphas)
    if not alphas or any(not 0 <= a <= 1 for a in alphas):
        raise ValueError("Give alphas within [0, 1]")
    prices = tuple(shortfall_prices or (objective.shortfall_price,))
    log = log or (lambda message: None)
    store = store if store is not None else OutcomeStore()
    baseline_x = tuple(v.baseline for v in problem.variables)
    everything = tuple(range(len(problem.variables)))
    solves = []
    for price in prices:
        for alpha in alphas:
            scored = problem.with_objective(replace(objective, alpha=alpha, shortfall_price=price))
            start = baseline_x
            if warm_start:
                seen = store_points(problem, store) if store.outcomes else ()
                if seen:
                    start = min(seen, key=lambda p: p.objective(alpha, price)).x
            wrapped = (
                RestrictedProblem(scored, everything, start) if start != baseline_x else scored
            )
            result = solve(wrapped, settings, outcomes=store)
            best_x = wrapped.full_design(result.best_x) if wrapped is not scored else result.best_x
            point = relative_point(scored, best_x, result.best)
            solves.append(SweepSolve(alpha, price, point, result))
            log(
                f"alpha={alpha:g}, price={price:g}: objective {result.best.objective:.4f} "
                f"(wait {point.relative_wait:.3f}, travel {point.relative_travel:.3f}, "
                f"shortfall {point.shortfall_tonnes:.2f} t); {result.simulations} new simulations"
            )
    points = store_points(problem, store)
    baseline = next((p for p in points if p.x == baseline_x), None)
    if baseline is None:
        raise ValueError("The baseline design is infeasible; a sweep needs a feasible baseline")
    return SweepResult(problem, baseline, tuple(solves), points, non_dominated(points), store)


@dataclass(frozen=True)
class EpsilonConstraintProblem:
    """Minimize relative wait subject to relative travel <= ``epsilon``.

    The objective is the problem's relative objective at ``alpha = 1`` (relative
    wait plus priced shortfall). One constraint is appended to the problem's own:
    ``relative travel - epsilon <= 0``. It is a progressive barrier, because
    travel is a simulated output that a search may pass through. Designs the
    problem rejects before simulating keep their own violations and get 0 for
    the travel constraint. The simulations are the problem's, so an outcome store
    shared with an alpha sweep reuses every design either has run.
    """

    problem: object
    epsilon: float

    def __post_init__(self):
        if not isinstance(getattr(self.problem, "objective", None), RelativeObjective):
            raise ValueError("The epsilon-constraint method needs a relative objective")
        if not hasattr(self.problem, "jobs"):
            raise ValueError("The epsilon-constraint method needs a simulation-backed problem")
        epsilon = float(self.epsilon)
        if not 0 < epsilon < float("inf"):
            raise ValueError("epsilon must be finite and positive")
        object.__setattr__(self, "epsilon", epsilon)
        scored = self.problem.with_objective(replace(self.problem.objective, alpha=1.0))
        object.__setattr__(self, "_scored", scored)

    @property
    def kind(self) -> str:
        return f"epsilon_{self.problem.kind}"

    @property
    def outcome_base(self):
        return self.problem

    @property
    def objective(self) -> RelativeObjective:
        return self._scored.objective

    @property
    def variables(self):
        return self.problem.variables

    @property
    def baseline(self) -> tuple[float, ...]:
        return tuple(v.baseline for v in self.variables)

    @property
    def seeds(self):
        return self.problem.seeds

    @property
    def constraint_count(self) -> int:
        return self.problem.constraint_count + 1

    @property
    def constraint_barriers(self) -> tuple[str, ...]:
        return (*constraint_barriers(self.problem), "PB")

    def jobs(self, x):
        return self.problem.jobs(x)

    def reduce(self, x, outcomes):
        evaluation = self._scored.reduce(x, outcomes)
        travel = 0.0
        if outcomes:
            travel = relative_point(self._scored, x, evaluation).relative_travel - self.epsilon
        return replace(evaluation, constraints=(*evaluation.constraints, travel))

    def evaluate(self, x):
        return evaluate_serially(self, x)

    def describe(self, x) -> dict:
        return self.problem.describe(x)

    def baseline_scenarios(self):
        return self.problem.baseline_scenarios()

    def metadata(self) -> dict:
        return {"kind": self.kind, "epsilon": self.epsilon, "problem": self.problem.metadata()}


@dataclass(frozen=True)
class EpsilonSolve:
    """The optimum of one epsilon-constrained solve."""

    epsilon: float
    point: DesignPoint
    feasible: bool  # Whether the solve met relative travel <= epsilon.
    result: object  # SolverResult; its baseline is the warm start.


@dataclass(frozen=True)
class EpsilonResult:
    problem: object
    solves: tuple[EpsilonSolve, ...]
    points: tuple[DesignPoint, ...]
    front: tuple[DesignPoint, ...]
    store: OutcomeStore

    @property
    def simulations(self) -> int:
        return sum(s.result.simulations for s in self.solves)


def epsilon_sweep(
    problem,
    epsilons: Sequence[float],
    settings,
    *,
    warm_start: bool = True,
    store: OutcomeStore | None = None,
    log: Callable | None = None,
) -> EpsilonResult:
    """Minimize relative wait under each travel cap ``epsilon``; rebuild the front.

    With ``warm_start``, each solve starts from the store's design with the least
    wait (plus priced shortfall) among those within the cap, or from the design
    with the least travel when none is. Pass an alpha sweep's ``store`` to start
    from, and reuse, everything it simulated.
    """
    from mill_yard.optimization.solve import solve

    if not isinstance(getattr(problem, "objective", None), RelativeObjective):
        raise ValueError("An epsilon sweep needs a relative objective (objective mode: relative)")
    epsilons = tuple(float(e) for e in epsilons)
    if not epsilons:
        raise ValueError("Give at least one epsilon")
    price = problem.objective.shortfall_price
    log = log or (lambda message: None)
    store = store if store is not None else OutcomeStore()
    baseline_x = tuple(v.baseline for v in problem.variables)
    everything = tuple(range(len(problem.variables)))
    solves = []
    for epsilon in epsilons:
        constrained = EpsilonConstraintProblem(problem, epsilon)
        start = baseline_x
        seen = store_points(problem, store) if warm_start and store.outcomes else ()
        if seen:
            within = [p for p in seen if p.relative_travel <= epsilon]
            start = (
                min(within, key=lambda p: p.objective(1.0, price)).x
                if within
                else min(seen, key=lambda p: p.relative_travel).x
            )
        wrapped = (
            RestrictedProblem(constrained, everything, start)
            if start != baseline_x
            else constrained
        )
        result = solve(wrapped, settings, outcomes=store)
        best_x = wrapped.full_design(result.best_x) if wrapped is not constrained else result.best_x
        evaluation = problem.reduce(best_x, store.outcomes[best_x])
        point = relative_point(problem, best_x, evaluation)
        solves.append(EpsilonSolve(epsilon, point, result.best.feasible, result))
        log(
            f"epsilon={epsilon:g}: wait {point.relative_wait:.4f}, travel "
            f"{point.relative_travel:.4f}, shortfall {point.shortfall_tonnes:.2f} t"
            f"{'' if result.best.feasible else ' (cap not met)'}; "
            f"{result.simulations} new simulations"
        )
    points = store_points(problem, store)
    return EpsilonResult(problem, tuple(solves), points, non_dominated(points), store)


def held_out_baselines(problem, scenarios: Mapping, *, workers: int = 1) -> dict:
    """Baseline-policy totals on other days, for the problem's own fleet and layout.

    Compute them once with the reference problem (the yard file's fleet) and pass
    them to ``validate_designs`` for every fleet, so all fleets share one scale.
    """
    if not hasattr(problem, "with_scenarios"):
        raise ValueError(f"Problem kind {problem.kind} cannot be moved to other days")
    objective = problem.objective
    moved = with_relative_objective(
        problem.with_scenarios(dict(scenarios)),
        objective.alpha,
        objective.shortfall_price,
        baseline_policy=objective.baseline_policy,
        baseline_parameters=objective.baseline_parameters,
        workers=workers,
    )
    return dict(moved.objective.baselines)


def validate_designs(
    problem,
    scenarios: Mapping,
    designs: Sequence[tuple[float, ...]],
    *,
    workers: int = 1,
    baselines: Mapping | None = None,
) -> tuple[DesignPoint, tuple[DesignPoint, ...]]:
    """Score designs on other days, relative to the baseline policy on those days.

    ``baselines`` (from ``held_out_baselines``) defaults to the baseline policy run
    with this problem's own fleet. Returns the baseline design's point on those days
    ((1, 1) only when the baseline design is that policy) and one point per design.
    The problem must support ``with_scenarios``.
    """
    from mill_yard.evaluations.runs import RunPool
    from mill_yard.optimization.problem import CachedProblem

    if baselines is None:
        baselines = held_out_baselines(problem, scenarios, workers=workers)
    held_out = problem.with_scenarios(dict(scenarios))
    held_out = held_out.with_objective(replace(problem.objective, baselines=dict(baselines)))
    baseline_x = tuple(v.baseline for v in held_out.variables)
    xs = [baseline_x, *designs]
    with RunPool(workers) as pool:
        evaluations = CachedProblem(held_out, pool=pool).evaluate_many(xs)
    points = [relative_point(held_out, x, e) for x, e in zip(xs, evaluations, strict=True)]
    return points[0], tuple(points[1:])
