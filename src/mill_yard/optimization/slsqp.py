"""SLSQP experiments on the existing four-weight policy parameterization."""

from math import isclose, isfinite
from time import perf_counter

from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import CachedProblem
from mill_yard.optimization.weight_space import FeatureWeightSpace

WEIGHT_NAMES = ("truck", "mill", "inventory", "cost")


def start_coordinates(problem, initial_weights):
    """Validate named-policy weight order and encode a feasible starting point."""
    if (
        not isinstance(problem, PolicyParameterProblem)
        or not isinstance(problem.space, FeatureWeightSpace)
        or set(problem.space.trainable_weights) != set(WEIGHT_NAMES)
        or problem.space.fixed_weights != {"bay_release": 0.0}
    ):
        raise ValueError("SLSQP requires the four-weight feature-scored policy problem")
    initial_weights = tuple(initial_weights)
    if len(initial_weights) != len(WEIGHT_NAMES):
        raise ValueError("Provide four initial policy weights")
    values = dict(zip(WEIGHT_NAMES, initial_weights, strict=True))
    return problem.space.to_unit_coordinates(problem.space.build_weights(values))


def run_slsqp(problem, initial_weights, *, eps, maxiter, ftol, pool=None):
    """Return one summary row and the raw SciPy objective-call trace.

    SciPy differences the bounded stick-breaking coordinates. The existing
    parameter space enforces the simplex even at trial points in the line search.
    """
    from scipy.optimize import minimize

    if type(maxiter) is not int or maxiter < 1:
        raise ValueError("Maximum iterations must be a positive integer")
    if not isfinite(eps) or not 0 < eps <= 1 or not isfinite(ftol) or ftol <= 0:
        raise ValueError("Require 0 < eps <= 1 and a finite positive ftol")

    x0 = start_coordinates(problem, initial_weights)
    bounds = [(v.lower, v.upper) for v in problem.variables]
    initial = problem.describe(x0)["weights"]
    cached = CachedProblem(problem, pool=pool)
    history = []

    def objective(x):
        score = cached(x).objective
        history.append(score)
        return score

    started = perf_counter()
    solution = minimize(
        objective,
        x0,
        method="SLSQP",
        bounds=bounds,
        options={"eps": eps, "maxiter": maxiter, "ftol": ftol},
    )
    solver_seconds = perf_counter() - started
    x = tuple(float(value) for value in solution.x)
    bound_violation = (
        max(
            max(0.0, lower - value, value - upper)
            for value, (lower, upper) in zip(x, bounds, strict=True)
        )
        if all(isfinite(value) for value in x)
        else float("inf")
    )

    final, verified, verification_error = {}, None, ""
    if bound_violation == 0:
        final = problem.describe(x)["weights"]
        # Always run again, including when SciPy returns a previously evaluated point.
        if pool is None:
            verified = problem.evaluate(x)
        else:
            verified = problem.reduce(x, pool.map(problem.jobs(x)))
    else:
        verification_error = "Returned coordinates are outside the policy parameter domain"

    final_objective = None if verified is None else verified.objective
    return {
        "eps": eps,
        "maxiter": maxiter,
        "ftol": ftol,
        **{f"initial_{name}": initial[name] for name in WEIGHT_NAMES},
        **{f"final_{name}": final.get(name) for name in WEIGHT_NAMES},
        **{f"final_{v.name}": value for v, value in zip(problem.variables, x, strict=True)},
        "initial_objective": history[0],
        "solver_final_objective": float(solution.fun),
        "final_objective": final_objective,
        "objective_decrease": None if verified is None else history[0] - final_objective,
        "objective_improved": None if verified is None else final_objective < history[0],
        "returned_initial_weights": (
            None
            if verified is None
            else all(isclose(initial[k], final[k], rel_tol=0, abs_tol=1e-9) for k in WEIGHT_NAMES)
        ),
        "iterations": int(solution.nit),
        "objective_evaluations": int(solution.nfev),
        "unique_objective_evaluations": cached.evaluations,
        "solver_simulations": cached.simulations,
        "verification_simulations": 0 if verified is None else verified.simulations,
        "solver_seconds": solver_seconds,
        "total_seconds": perf_counter() - started,
        "solver_success": bool(solution.success),
        "solver_status": int(solution.status),
        "solver_message": str(solution.message),
        "coordinate_bound_violation": bound_violation,
        "nonnegativity_violation": max(0.0, -min(final.values())) if final else None,
        "sum_to_one_violation": abs(sum(final.values()) - 1.0) if final else None,
        "verification_error": verification_error,
    }, history
