"""Algorithm-independent optimization problems over bounded design vectors.

A problem plays the role of one discipline in the course's MDO notation: it
maps a design vector to an objective and inequality constraints ``g <= 0``.
Solvers see only this contract, so policy weights, layout coordinates, and
later subsystems (for example, fleet size) can share the same solvers and a
future coupled formulation can compose problems without changing them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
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
    """Structural contract shared by every optimization subsystem."""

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
    do not count toward the budget. ``None`` disables the budget.
    """

    def __init__(self, problem: Problem, budget: int | None = None):
        if budget is not None and (type(budget) is not int or budget < 1):
            raise ValueError("budget must be a positive integer")
        self.problem = problem
        self.budget = budget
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
        key = tuple(float(value) for value in x)
        self.calls += 1
        if key in self.cache:
            self.cache_hits += 1
            return self.cache[key]
        if self.remaining is not None and self.remaining <= 0:
            raise BudgetExhausted
        variables = self.problem.variables
        if len(key) != len(variables):
            raise ValueError(f"Expected {len(variables)} design values, got {len(key)}")
        for value, variable in zip(key, variables, strict=True):
            if not isfinite(value) or not variable.lower <= value <= variable.upper:
                raise ValueError(f"{variable.name}={value} lies outside its bounds")
        evaluation = self.problem.evaluate(key)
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
        return evaluation

    def blackbox(self, x) -> list:
        """OMADS form ``[f, [g_1, ...]]``; an empty constraint list becomes ``[0]``."""
        evaluation = self(x)
        objective = evaluation.objective if isfinite(evaluation.objective) else inf
        return [objective, list(evaluation.constraints) or [0.0]]
