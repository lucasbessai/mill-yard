"""Algorithm-independent optimization problems over bounded design vectors.

A problem plays the role of one discipline in the course's MDO notation: it
maps a design vector to an objective and inequality constraints ``g <= 0``.
Solvers see only this contract, so policy weights, layout coordinates, and
later subsystems (for example, fleet size) can share the same solvers and a
future coupled formulation can compose problems without changing them.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from math import inf, isfinite
from typing import Protocol


@dataclass(frozen=True)
class DesignVariable:
    """A named continuous variable with finite bounds and a baseline value."""

    name: str
    lower: float
    upper: float
    baseline: float

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Design variable names must be nonempty strings")
        values = (self.lower, self.upper, self.baseline)
        if any(not isfinite(v) for v in values) or self.lower >= self.upper:
            raise ValueError(f"Variable {self.name} needs finite, increasing bounds")
        if not self.lower <= self.baseline <= self.upper:
            raise ValueError(f"Variable {self.name} baseline lies outside its bounds")


@dataclass(frozen=True)
class Evaluation:
    """Objective, constraints (feasible when every value is <= 0), and details.

    An infeasible design may skip its simulation and report an infinite
    objective; ranking uses total violation first, so the objective of an
    infeasible design never decides a comparison.
    """

    objective: float
    constraints: tuple[float, ...] = ()
    details: Mapping = field(default_factory=dict)
    simulations: int = 0

    @property
    def violation(self) -> float:
        return sum(max(0.0, value) for value in self.constraints)

    @property
    def feasible(self) -> bool:
        return self.violation == 0

    @property
    def rank(self) -> tuple[float, float]:
        """Order feasible designs by objective after all infeasible ones by violation."""
        return (self.violation, self.objective)


class Problem(Protocol):
    """Structural contract shared by every optimization subsystem.

    Simulation-backed problems also provide ``jobs(x)`` (independent PolicyRuns,
    empty when the design is rejected before simulating) and
    ``reduce(x, outcomes)``; CachedProblem then runs the jobs of many designs
    together in a RunPool. Problems without ``jobs`` are evaluated in-process.
    Their jobs record raw outcomes only, and ``reduce`` scores them with the
    problem's objective, so an ``OutcomeStore`` can share simulations between
    problems that differ only in their objective. They also provide
    ``baseline_scenarios()`` (the scenarios at the baseline design, by ID) and
    ``with_objective(objective)``.

    A problem may declare ``constraint_barriers``: ``"EB"`` or ``"PB"`` per
    constraint (see ``constraint_barriers``). Without it, every constraint is
    an extreme barrier.
    """

    @property
    def kind(self) -> str: ...

    @property
    def variables(self) -> tuple[DesignVariable, ...]: ...

    @property
    def constraint_count(self) -> int: ...

    def evaluate(self, x: tuple[float, ...]) -> Evaluation: ...

    def describe(self, x: tuple[float, ...]) -> dict:
        """Return the design in domain terms, such as weights or coordinates."""
        ...

    def metadata(self) -> dict: ...


BARRIERS = ("EB", "PB")


def constraint_barriers(problem) -> tuple[str, ...]:
    """How a solver may treat each constraint, in the course's MADS terms.

    - ``"EB"`` (extreme barrier): an a priori constraint. A design that violates
      it is rejected outright, often without simulating it (deck spacing,
      invalid policy parameters).
    - ``"PB"`` (progressive barrier): a relaxable constraint on a simulated
      output. The solver may pass through violating designs while it reduces
      the violation (for example, an epsilon constraint on travel).

    Problems that don't declare ``constraint_barriers`` use ``"EB"`` throughout.
    """
    count = problem.constraint_count
    barriers = tuple(getattr(problem, "constraint_barriers", ("EB",) * count))
    if len(barriers) != count or any(b not in BARRIERS for b in barriers):
        raise ValueError(f"constraint_barriers must give EB or PB for each of {count} constraints")
    return barriers


def outcome_base(problem):
    """The problem whose simulations a (possibly wrapped) problem runs."""
    while hasattr(problem, "outcome_base"):
        problem = problem.outcome_base
    return problem


def evaluate_serially(problem, x) -> Evaluation:
    """Default ``evaluate`` for job-based problems: run their jobs in this process."""
    return problem.reduce(x, [job() for job in problem.jobs(x)])


def check_seeds(seeds) -> tuple[int, ...]:
    """Validate a replication seed list (common random numbers across designs)."""
    seeds = tuple(seeds)
    if (
        not seeds
        or any(type(s) is not int or s < 0 for s in seeds)
        or len(set(seeds)) != len(seeds)
    ):
        raise ValueError("seeds must be a nonempty list of unique nonnegative integers")
    return seeds


def to_unit(variables, x) -> tuple[float, ...]:
    """Scale a design vector to [0, 1] per variable so step sizes are comparable."""
    return tuple(
        (value - v.lower) / (v.upper - v.lower) for value, v in zip(x, variables, strict=True)
    )


def from_unit(variables, u) -> tuple[float, ...]:
    """Map unit coordinates back to bounds, clipping rounding error at the edges."""
    return tuple(
        min(v.upper, max(v.lower, v.lower + float(value) * (v.upper - v.lower)))
        for value, v in zip(u, variables, strict=True)
    )


def problem_signature(problem) -> str:
    """Identify a job-based problem apart from its objective.

    Two problems with the same signature run the same simulations for the same
    design vector, so their raw outcomes can be shared.
    """
    metadata = {k: v for k, v in problem.metadata().items() if k != "objective"}
    content = json.dumps(metadata, sort_keys=True, default=str)
    content += repr(problem.variables) + repr(problem.baseline_scenarios())
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class OutcomeStore:
    """Raw simulation outcomes by design vector, shared across objectives.

    A Pareto sweep solves one problem under several objectives (for example,
    several alpha values). Passing one store to each solve reuses every design
    already simulated. The store binds to the first problem's signature and
    rejects problems that would simulate something else.
    """

    def __init__(self):
        self.signature: str | None = None
        self.outcomes: dict[tuple[float, ...], list] = {}

    def attach(self, problem) -> None:
        # Restricted and epsilon-constrained views share their base problem's
        # outcomes, keyed by full design.
        problem = outcome_base(problem)
        if not hasattr(problem, "jobs"):
            raise ValueError("An outcome store needs a simulation-backed problem")
        signature = problem_signature(problem)
        if self.signature is None:
            self.signature = signature
        elif signature != self.signature:
            raise ValueError("This outcome store belongs to a different problem")

    def __len__(self) -> int:
        return len(self.outcomes)

    def copy(self) -> "OutcomeStore":
        """An independent store with the same signature and outcomes so far."""
        copy = OutcomeStore()
        copy.signature, copy.outcomes = self.signature, dict(self.outcomes)
        return copy


def with_relative_objective(
    problem,
    alpha: float = 0.5,
    shortfall_price: float = 1.0,
    *,
    baseline_policy: str = "fifo",
    baseline_parameters=None,
    baselines=None,
    workers: int = 1,
):
    """Return the problem scored relative to a baseline policy at its baseline design.

    Unless ``baselines`` is given, the baseline policy runs once on each of the
    problem's baseline scenarios and seeds. The result is fixed afterwards, so
    the normalization does not move with the design.
    """
    from mill_yard.evaluations.objective import RelativeObjective
    from mill_yard.evaluations.runs import baseline_totals

    if baselines is None:
        baselines = baseline_totals(
            problem.baseline_scenarios(),
            baseline_policy,
            baseline_parameters,
            problem.seeds,
            workers,
        )
    objective = RelativeObjective(
        alpha, shortfall_price, baselines, baseline_policy, baseline_parameters
    )
    missing = set(problem.baseline_scenarios()) - set(objective.baselines)
    if missing:
        raise ValueError(f"Missing baselines for scenarios: {', '.join(sorted(missing))}")
    return problem.with_objective(objective)


class BudgetExhausted(Exception):
    """Raised before an uncached evaluation would exceed the evaluation budget."""


@dataclass(frozen=True)
class HistoryPoint:
    """One unique evaluation and the incumbent after it."""

    evaluation: int
    x: tuple[float, ...]
    objective: float
    violation: float
    best_objective: float
    best_violation: float
    simulations: int


class CachedProblem:
    """Count unique evaluations, enforce the budget, and keep the incumbent.

    Solvers may revisit points; repeated vectors are served from the cache and
    do not count toward the budget. ``None`` disables the budget. The cache key
    is the design alone, which is valid because every problem evaluates with a
    fixed seed list. ``pool`` (a RunPool) runs simulation jobs; without one they
    run serially in this process. With an ``outcomes`` store, designs simulated
    by an earlier problem with the same signature are re-scored, not re-run.
    They still count toward the budget (the solver's view is unchanged), but
    not toward ``simulations``; ``reused`` counts them.
    """

    def __init__(
        self,
        problem: Problem,
        budget: int | None = None,
        pool=None,
        outcomes: OutcomeStore | None = None,
    ):
        if budget is not None and (type(budget) is not int or budget < 1):
            raise ValueError("budget must be a positive integer")
        if outcomes is not None:
            outcomes.attach(problem)
        self.problem = problem
        self.budget = budget
        self.pool = pool
        self.outcomes = outcomes
        self.reused = 0
        self.cache: dict[tuple[float, ...], Evaluation] = {}
        self.history: list[HistoryPoint] = []
        self.best_x: tuple[float, ...] | None = None
        self.best: Evaluation | None = None
        self.calls = 0
        self.cache_hits = 0
        self.simulations = 0

    @property
    def evaluations(self) -> int:
        return len(self.cache)

    @property
    def remaining(self) -> int | None:
        return None if self.budget is None else self.budget - self.evaluations

    def __call__(self, x) -> Evaluation:
        return self.evaluate_many([x])[0]

    def _key(self, x) -> tuple[float, ...]:
        key = tuple(float(value) for value in x)
        variables = self.problem.variables
        if len(key) != len(variables):
            raise ValueError(f"Expected {len(variables)} design values, got {len(key)}")
        for value, variable in zip(key, variables, strict=True):
            if not isfinite(value) or not variable.lower <= value <= variable.upper:
                raise ValueError(f"{variable.name}={value} lies outside its bounds")
        return key

    def evaluate_many(self, xs) -> list[Evaluation]:
        """Evaluate designs together; record them in the order given.

        If the budget cannot cover every new design, the first ones that fit are
        evaluated and recorded, then BudgetExhausted is raised.
        """
        keys = [self._key(x) for x in xs]
        self.calls += len(keys)
        new = list(dict.fromkeys(k for k in keys if k not in self.cache))
        self.cache_hits += len(keys) - len(new)
        allowed = new if self.remaining is None else new[: max(0, self.remaining)]
        for key, evaluation in zip(allowed, self._compute(allowed), strict=True):
            self._record(key, evaluation)
        if len(allowed) < len(new):
            raise BudgetExhausted
        return [self.cache[k] for k in keys]

    def _compute(self, keys) -> list[Evaluation]:
        if not hasattr(self.problem, "jobs"):
            return [self.problem.evaluate(k) for k in keys]
        stored = {} if self.outcomes is None else self.outcomes.outcomes
        full = getattr(self.problem, "full_design", lambda key: key)
        fresh = [k for k in keys if full(k) not in stored]
        jobs = [self.problem.jobs(k) for k in fresh]
        flat = [job for group in jobs for job in group]
        outcomes = self.pool.map(flat) if self.pool is not None else [job() for job in flat]
        computed, start = {}, 0
        for key, group in zip(fresh, jobs, strict=True):
            computed[key] = outcomes[start : start + len(group)]
            start += len(group)
        results = []
        for key in keys:
            if key in computed:
                results.append(self.problem.reduce(key, computed[key]))
                if self.outcomes is not None:
                    stored[full(key)] = computed[key]
            else:
                self.reused += 1
                results.append(replace(self.problem.reduce(key, stored[full(key)]), simulations=0))
        return results

    def _record(self, key, evaluation):
        if len(evaluation.constraints) != self.problem.constraint_count:
            raise ValueError("Problem returned the wrong number of constraints")
        if not isfinite(evaluation.violation) or (
            evaluation.feasible and not isfinite(evaluation.objective)
        ):
            raise ValueError(f"Nonfinite evaluation at {key}: {evaluation}")
        self.cache[key] = evaluation
        self.simulations += evaluation.simulations
        if self.best is None or evaluation.rank < self.best.rank:
            self.best_x, self.best = key, evaluation
        self.history.append(
            HistoryPoint(
                self.evaluations,
                key,
                evaluation.objective,
                evaluation.violation,
                self.best.objective,
                self.best.violation,
                self.simulations,
            )
        )

    def blackbox(self, x) -> list:
        """OMADS form ``[f, [g_1, ...]]``; an empty constraint list becomes ``[0]``."""
        evaluation = self(x)
        objective = evaluation.objective if isfinite(evaluation.objective) else inf
        return [objective, list(evaluation.constraints) or [0.0]]
