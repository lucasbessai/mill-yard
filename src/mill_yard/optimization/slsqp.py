"""SciPy SLSQP on a unit-cube view of any Problem, with batched finite differences."""

from math import isfinite

import numpy as np
from scipy.optimize import minimize

from mill_yard.optimization.problem import BudgetExhausted, from_unit, to_unit
from mill_yard.optimization.solve import SolverOutcome

# Stand-in for a non-finite constraint value, so SciPy always sees numbers.
_LARGE = 1e6


def run(cached, settings, log) -> SolverOutcome:
    """Sequential quadratic programming from the incumbent, with ``g <= 0`` as constraints.

    SLSQP assumes a smooth objective. Simulation objectives are piecewise constant
    in many parameters (small changes flip discrete dispatch choices or do
    nothing), so a finite-difference gradient is often zero or dominated by one
    jump: compare the result with the start and try a larger ``eps``.

    Gradients are forward differences of ``eps`` (a fraction of each variable's
    range; backward at the upper bound). Each gradient evaluates its design and
    its ``n`` neighbours as one batch, so a run pool runs them in parallel and the
    cache and budget see every point.

    A design that is not simulated (an infinite objective, for example a layout
    that breaks spacing) is reported to SciPy as clearly worse than every design
    seen so far. Its objective gradient is zero, so only the constraints steer the
    search back. From a simulated design, a difference never crosses into such a
    region: if the forward neighbour is not simulated, the backward one is used.
    """
    options = settings.slsqp
    variables = cached.problem.variables
    n = len(variables)
    start_x = cached.best_x
    start_u = to_unit(variables, start_x)
    finite = [e.objective for e in cached.cache.values() if isfinite(e.objective)]
    worst = [max(finite, default=0.0)]
    iterations = [0]

    def design(u):
        u = tuple(min(1.0, max(0.0, float(value))) for value in u)
        return start_x if u == start_u else from_unit(variables, u)

    def value(evaluation) -> float:
        if isfinite(evaluation.objective):
            worst[0] = max(worst[0], evaluation.objective)
            return evaluation.objective
        return worst[0] + max(1.0, abs(worst[0]))

    def constraints(evaluation) -> np.ndarray:
        # SciPy wants c(u) >= 0; problems report g(x) <= 0.
        return np.nan_to_num(
            -np.asarray(evaluation.constraints, dtype=float),
            nan=-_LARGE,
            posinf=_LARGE,
            neginf=-_LARGE,
        )

    def stencil(u):
        """The design, one neighbour per variable, and the signed step to each."""
        u = np.clip(np.asarray(u, dtype=float), 0.0, 1.0)
        steps = [options.eps if u[i] + options.eps <= 1 else -options.eps for i in range(n)]

        def neighbour(i, step):
            return design(u + step * np.eye(n)[i])

        evaluations = cached.evaluate_many([design(u), *map(neighbour, range(n), steps)])
        center, neighbours = evaluations[0], evaluations[1:]
        if isfinite(center.objective):
            # Turn back from a forward neighbour that was not simulated.
            retry = [
                i
                for i, (e, step) in enumerate(zip(neighbours, steps, strict=True))
                if not isfinite(e.objective) and step > 0 and u[i] - step >= 0
            ]
            backward = cached.evaluate_many([neighbour(i, -steps[i]) for i in retry])
            for i, e in zip(retry, backward, strict=True):
                if isfinite(e.objective):
                    neighbours[i], steps[i] = e, -steps[i]
        return center, neighbours, np.asarray(steps)

    def objective(u):
        return value(cached(design(u)))

    def objective_gradient(u):
        center, neighbours, steps = stencil(u)
        if not isfinite(center.objective):
            return np.zeros(n)
        base = value(center)
        return np.array([value(e) - base for e in neighbours]) / steps

    def constraint_values(u):
        return constraints(cached(design(u)))

    def constraint_jacobian(u):
        center, neighbours, steps = stencil(u)
        base = constraints(center)
        return np.column_stack([constraints(e) - base for e in neighbours]) / steps

    def record(intermediate_result):
        iterations[0] += 1
        log(
            f"Iteration {iterations[0]}: best={cached.best.objective:.6g} "
            f"after {cached.evaluations} evaluations"
        )

    bounds = [(0.0, 1.0)] * n
    inequalities = (
        [{"type": "ineq", "fun": constraint_values, "jac": constraint_jacobian}]
        if cached.problem.constraint_count
        else []
    )
    try:
        solution = minimize(
            objective,
            np.asarray(start_u),
            method="SLSQP",
            jac=objective_gradient,
            bounds=bounds,
            constraints=inequalities,
            options={"maxiter": options.maxiter, "ftol": options.ftol},
            callback=record,
        )
    except BudgetExhausted:
        return SolverOutcome("evaluation_budget", "Evaluation budget exhausted.", iterations[0])
    if solution.success:
        reason = "converged"
    elif solution.nit >= options.maxiter:
        reason = "iteration_limit"
    else:
        reason = "solver_stopped"
    return SolverOutcome(reason, str(solution.message), int(solution.nit))
