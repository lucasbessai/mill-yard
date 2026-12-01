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
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import fmean

from mill_yard.evaluations.objective import RelativeObjective
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.problem import OutcomeStore, with_relative_objective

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
