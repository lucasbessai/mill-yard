"""Select a solver for any Problem and report a uniform result."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from importlib import import_module
from importlib.util import find_spec
from math import isfinite
from time import perf_counter

from mill_yard.evaluations.runs import RunPool, resolve_workers
from mill_yard.optimization.problem import (
    CachedProblem,
    Evaluation,
    HistoryPoint,
    OutcomeStore,
    Problem,
)

METHODS = ("omads", "coordinate", "de", "slsqp")
# Solver module and the optional package it needs (from the optimization extra).
_SOLVERS = {
    "omads": ("omads", "OMADS"),
    "coordinate": ("coordinate_search", None),
    "de": ("differential_evolution", "scipy"),
    "slsqp": ("slsqp", "scipy"),
}


def require_method(method: str):
    """Import a solver's module, or explain how to install its optional dependency."""
    module, package = _SOLVERS[method]
    if package is not None and find_spec(package) is None:
        raise ImportError(
            f"The {method} solver needs {package}; install the optimization extra "
            "with uv sync --extra optimization"
        )
    return import_module(f"mill_yard.optimization.{module}")


@dataclass(frozen=True)
class OmadsSettings:
    """OMADS 2612.1 options; ``psize_init`` and ``tol`` are fractions of each range.

    ``full_mads`` adds a Latin hypercube search step before each poll.
    """

    psize_init: float = 0.2
    tol: float = 1e-4
    direction_type: str = "ORTHO_2N"
    rich_direction: bool = True
    opportunistic: bool = True
    full_mads: bool = False
    search_samples: int = 4

    def __post_init__(self):
        for name in ("psize_init", "tol"):
            value = getattr(self, name)
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if type(self.search_samples) is not int or self.search_samples < 1:
            raise ValueError("search_samples must be a positive integer")


@dataclass(frozen=True)
class CoordinateSettings:
    """Compass search: exhaustive polls all 2n moves; opportunistic takes the first gain.

    ``initial_step`` and ``tol`` are fractions of each variable's range.
    """

    poll: str = "exhaustive"
    initial_step: float = 0.25
    tol: float = 1e-4

    def __post_init__(self):
        if self.poll not in ("exhaustive", "opportunistic"):
            raise ValueError("poll must be exhaustive or opportunistic")
        if not 0 < self.initial_step <= 1 or not isfinite(self.tol) or self.tol <= 0:
            raise ValueError("initial_step must lie in (0, 1] and tol must be positive")


@dataclass(frozen=True)
class DifferentialEvolutionSettings:
    """SciPy differential evolution; the population is popsize times the dimension."""

    maxiter: int = 50
    popsize: int = 10
    tol: float = 0.01
    atol: float = 0.0

    def __post_init__(self):
        for name in ("maxiter", "popsize"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not isfinite(self.tol) or self.tol < 0 or not isfinite(self.atol) or self.atol < 0:
            raise ValueError("tol and atol must be finite and nonnegative")


@dataclass(frozen=True)
class SlsqpSettings:
    """SciPy SLSQP; ``eps`` is the finite-difference step as a fraction of each range."""

    maxiter: int = 100
    ftol: float = 1e-6
    eps: float = 0.01

    def __post_init__(self):
        if type(self.maxiter) is not int or self.maxiter < 1:
            raise ValueError("maxiter must be a positive integer")
        if not isfinite(self.ftol) or self.ftol <= 0:
            raise ValueError("ftol must be finite and positive")
        if not isfinite(self.eps) or not 0 < self.eps <= 0.5:
            raise ValueError("eps must lie in (0, 0.5]")


@dataclass(frozen=True)
class SolverSettings:
    """Method choice, shared limits, and each method's own options.

    ``workers`` sets how many processes run simulations (0 = one per CPU).
    Results do not depend on it: jobs are independent and recorded in order.
    """

    method: str = "omads"
    budget: int | None = 200
    seed: int = 0
    workers: int = 1
    omads: OmadsSettings = field(default_factory=OmadsSettings)
    coordinate: CoordinateSettings = field(default_factory=CoordinateSettings)
    de: DifferentialEvolutionSettings = field(default_factory=DifferentialEvolutionSettings)
    slsqp: SlsqpSettings = field(default_factory=SlsqpSettings)

    def __post_init__(self):
        if self.method not in METHODS:
            raise ValueError(f"method must be one of {', '.join(METHODS)}")
        if self.budget is not None and (type(self.budget) is not int or self.budget < 1):
            raise ValueError("budget must be a positive integer or null")
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("seed must be an integer in [0, 2**32)")
        if self.method == "omads" and self.budget is None:
            raise ValueError("OMADS requires a finite budget")
        resolve_workers(self.workers)

    def metadata(self) -> dict:
        return {
            "method": self.method,
            "budget": self.budget,
            "seed": self.seed,
            "workers": self.workers,
            self.method: asdict(getattr(self, self.method)),
        }


@dataclass(frozen=True)
class SolverOutcome:
    """What a solver reports beyond the evaluations recorded by CachedProblem."""

    termination_reason: str
    message: str
    iterations: int | None = None


@dataclass(frozen=True)
class SolverResult:
    """Best design, baseline comparison, budget use, and incumbent history."""

    method: str
    settings: dict
    variable_names: tuple[str, ...]
    baseline_x: tuple[float, ...]
    baseline: Evaluation
    best_x: tuple[float, ...]
    best: Evaluation
    evaluations: int
    simulations: int
    calls: int
    cache_hits: int
    budget: int | None
    termination_reason: str
    message: str
    iterations: int | None
    runtime_seconds: float
    history: tuple[HistoryPoint, ...]
    reused: int = 0

    @property
    def improvement_percent(self) -> float | None:
        """Objective reduction relative to a feasible baseline, if both are finite."""
        before, after = self.baseline.objective, self.best.objective
        if not (self.baseline.feasible and self.best.feasible) or before == 0:
            return None
        return 100 * (before - after) / abs(before)


def solve(
    problem: Problem,
    settings: SolverSettings | None = None,
    *,
    log: Callable | None = None,
    outcomes: OutcomeStore | None = None,
) -> SolverResult:
    """Evaluate the baseline, run the selected method, and return the incumbent.

    Pass the same ``outcomes`` store to several solves of one problem under
    different objectives (a Pareto sweep) to reuse their simulations.
    """
    settings = settings or SolverSettings()
    if settings.method == "de" and problem.constraint_count:
        raise ValueError("Differential evolution supports unconstrained problems only")
    # Solver modules import SolverOutcome from here, so load the chosen one on demand.
    runner = require_method(settings.method).run
    log = log or (lambda message: None)
    start = perf_counter()
    with RunPool(settings.workers) as pool:
        cached = CachedProblem(problem, settings.budget, pool, outcomes)
        baseline_x = tuple(v.baseline for v in problem.variables)
        baseline = cached(baseline_x)
        log(f"Baseline: objective={baseline.objective:.6g}, violation={baseline.violation:.6g}")
        outcome = runner(cached, settings, log)
    log(f"Stopped: {outcome.termination_reason} after {cached.evaluations} evaluations")
    return SolverResult(
        method=settings.method,
        settings=settings.metadata(),
        variable_names=tuple(v.name for v in problem.variables),
        baseline_x=baseline_x,
        baseline=baseline,
        best_x=cached.best_x,
        best=cached.best,
        evaluations=cached.evaluations,
        simulations=cached.simulations,
        calls=cached.calls,
        cache_hits=cached.cache_hits,
        budget=settings.budget,
        termination_reason=outcome.termination_reason,
        message=outcome.message,
        iterations=outcome.iterations,
        runtime_seconds=perf_counter() - start,
        history=tuple(cached.history),
        reused=cached.reused,
    )
