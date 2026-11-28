"""Dependency-free compass (coordinate) search with step halving."""

from mill_yard.optimization.problem import BudgetExhausted
from mill_yard.optimization.solve import SolverOutcome


def run(cached, settings, log) -> SolverOutcome:
    """Poll +/- one step per coordinate from the incumbent; halve steps on failure.

    Exhaustive polling evaluates every in-bounds move (as one parallel batch)
    before accepting the best one; it stops rather than start a poll the budget
    cannot finish. Opportunistic
    polling accepts each improvement immediately. Moves outside the bounds are
    skipped. Ranking puts feasibility before objective (see Evaluation.rank).
    """
    options = settings.coordinate
    variables = cached.problem.variables
    ranges = [v.upper - v.lower for v in variables]
    steps = [options.initial_step * r for r in ranges]
    x = cached.best_x
    iterations = 0

    def moves(center):
        for i, variable in enumerate(variables):
            for direction in (-1.0, 1.0):
                value = center[i] + direction * steps[i]
                if variable.lower <= value <= variable.upper:
                    yield (*center[:i], value, *center[i + 1 :])

    try:
        while max(s / r for s, r in zip(steps, ranges, strict=True)) > options.tol:
            iterations += 1
            improved = False
            if options.poll == "exhaustive":
                poll = [m for m in moves(x) if m not in cached.cache]
                if cached.remaining is not None and len(poll) > cached.remaining:
                    return SolverOutcome(
                        "evaluation_budget", "Budget cannot complete the next poll.", iterations
                    )
                cached.evaluate_many(poll)  # One batch, so a pool can run it in parallel.
                if cached.best_x != x:
                    x, improved = cached.best_x, True
            else:
                for candidate in moves(x):
                    if cached(candidate).rank < cached.cache[x].rank:
                        x, improved = candidate, True
            if not improved:
                steps = [s / 2 for s in steps]
                log(
                    f"Refined steps after {cached.evaluations} evaluations; "
                    f"largest step {max(s / r for s, r in zip(steps, ranges, strict=True)):.3g} "
                    f"of range; objective={cached.best.objective:.6g}"
                )
    except BudgetExhausted:
        return SolverOutcome("evaluation_budget", "Evaluation budget exhausted.", iterations)
    return SolverOutcome("mesh_tolerance", "Step size reached the tolerance.", iterations)
