"""SciPy differential evolution on a unit-cube view of an unconstrained Problem."""

import numpy as np
from scipy.optimize import differential_evolution
from scipy.stats import qmc

from mill_yard.optimization.problem import BudgetExhausted, from_unit, to_unit
from mill_yard.optimization.solve import SolverOutcome


def run(cached, settings, log) -> SolverOutcome:
    """DE seeded with the baseline plus a Latin hypercube population.

    DE has no native treatment of black-box constraints here, so constrained
    problems are rejected rather than silently penalized.
    """
    problem = cached.problem
    if problem.constraint_count:
        raise ValueError("Differential evolution supports unconstrained problems only")
    options = settings.de
    variables = problem.variables
    start_x = cached.best_x
    start_u = to_unit(variables, start_x)
    size = max(5, options.popsize * len(variables))
    samples = qmc.LatinHypercube(d=len(variables), seed=settings.seed).random(size - 1)
    population = np.vstack((np.asarray(start_u), samples))
    generations = []

    def design(u):
        u = tuple(float(value) for value in u)
        return start_x if u == start_u else from_unit(variables, u)

    def objective(u):
        return cached(design(u)).objective

    def evaluate_population(func, population):
        # SciPy calls this instead of map(func, population): evaluating the whole
        # population as one batch lets the run pool parallelize it.
        return [e.objective for e in cached.evaluate_many([design(u) for u in population])]

    def record(intermediate_result):
        generations.append(int(intermediate_result.nit))
        log(
            f"Generation {intermediate_result.nit}: best={cached.best.objective:.6g} "
            f"after {cached.evaluations} evaluations"
        )

    try:
        solution = differential_evolution(
            objective,
            bounds=[(0.0, 1.0)] * len(variables),
            init=population,
            rng=np.random.default_rng(settings.seed),
            maxiter=options.maxiter,
            popsize=options.popsize,
            tol=options.tol,
            atol=options.atol,
            polish=False,
            callback=record,
            # Deferred updating evaluates each generation as a batch; it is used
            # for any worker count so results never depend on parallelism.
            updating="deferred",
            workers=evaluate_population,
        )
    except BudgetExhausted:
        return SolverOutcome(
            "evaluation_budget",
            "Evaluation budget exhausted.",
            generations[-1] if generations else 0,
        )
    reason = "population_convergence" if solution.success else "generation_limit"
    return SolverOutcome(reason, str(solution.message), int(solution.nit))
