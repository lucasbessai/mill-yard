"""Coupled layout and policy optimization, and formulations that compare with it.

- ``JointProblem`` (all-at-once, MDF-style): one design vector of layout
  coordinates followed by policy parameters, evaluated on every day and seed.
  It composes a ``LayoutProblem`` (geometry, spacing constraints) and a
  ``PolicyParameterProblem`` (days, parameter space) without changing them.
- ``RestrictedProblem``: any problem with some variables held fixed. It is the
  building block of the two decomposed formulations below.
- ``alternate``: block coordinate descent. Solve one block with the others
  fixed, then the next, until a full cycle stops improving.
- ``NestedProblem`` (bilevel): an outer problem whose every evaluation solves
  the inner block to its best design. Expensive; meant for small cases.

All formulations minimize the same function, so their results are directly
comparable. Layout and policy exchange no coupling variables: both feed one
simulation, so no multidisciplinary analysis loop is needed.
"""

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from math import inf, isfinite
from statistics import fmean

from mill_yard.evaluations.objective import ObjectiveParameters, RelativeObjective
from mill_yard.evaluations.runs import PolicyRun
from mill_yard.model.configuration import compose_scenario
from mill_yard.model.scenario import YardScenario
from mill_yard.optimization.fleet import decompose, problem_with_fleet
from mill_yard.optimization.layout import LayoutProblem
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import (
    DesignVariable,
    Evaluation,
    OutcomeStore,
    check_seeds,
    constraint_barriers,
    evaluate_serially,
)


@dataclass(frozen=True)
class JointProblem:
    """Layout coordinates and policy parameters, scored on every day and seed.

    The policy problem supplies the days (its scenarios), the policy, and the
    parameter space. The layout problem supplies the movable assets, their
    bounds, and spacing constraints; every day must use its yard and initial
    conditions. Each day is recomposed with the candidate layout through
    ``compose_scenario``. The subproblems' own objectives and seeds are ignored:
    ``objective`` and ``seeds`` here apply to every formulation of this problem.
    """

    layout: LayoutProblem
    policy: PolicyParameterProblem
    objective: ObjectiveParameters | RelativeObjective = field(default_factory=ObjectiveParameters)
    seeds: tuple[int, ...] = (0,)
    kind: str = field(default="joint", init=False)

    def __post_init__(self):
        if not isinstance(self.layout, LayoutProblem) or not isinstance(
            self.policy, PolicyParameterProblem
        ):
            raise ValueError("A joint problem needs a LayoutProblem and a PolicyParameterProblem")
        if self.layout.additional_scenarios:
            raise ValueError(
                "A joint problem takes its days from the policy problem; "
                "give the layout problem a single day"
            )
        object.__setattr__(self, "seeds", check_seeds(self.seeds))
        days = {}
        for day_id, scenario in self.policy.scenarios.items():
            _, schedule, _ = decompose(scenario)
            recomposed = compose_scenario(
                self.layout.yard,
                schedule,
                self.layout.initial,
                wake_mode=scenario.wake_mode,
                wake_interval=scenario.wake_interval,
            )
            if replace(recomposed, configuration_sources=scenario.configuration_sources) != (
                scenario
            ):
                raise ValueError(
                    f"Day {day_id} must use the layout problem's yard and initial conditions"
                )
            days[day_id] = (schedule, scenario)
        object.__setattr__(self, "_days", days)
        names = [v.name for v in self.variables]
        if len(set(names)) != len(names):
            raise ValueError("Layout and policy variable names must be distinct")

    @property
    def variables(self) -> tuple[DesignVariable, ...]:
        return (*self.layout.variables, *self.policy.variables)

    @property
    def layout_indices(self) -> tuple[int, ...]:
        return tuple(range(len(self.layout.variables)))

    @property
    def policy_indices(self) -> tuple[int, ...]:
        start = len(self.layout.variables)
        return tuple(range(start, start + len(self.policy.variables)))

    @property
    def baseline(self) -> tuple[float, ...]:
        return tuple(v.baseline for v in self.variables)

    @property
    def constraint_count(self) -> int:
        return self.layout.constraint_count + self.policy.constraint_count

    def split(self, x) -> tuple[tuple[float, ...], tuple[float, ...]]:
        x = tuple(x)
        if len(x) != len(self.variables):
            raise ValueError(f"Expected {len(self.variables)} design values, got {len(x)}")
        n = len(self.layout.variables)
        return x[:n], x[n:]

    def scenarios(self, x) -> dict[str, YardScenario]:
        """Every day with the candidate layout (the layout must satisfy validation)."""
        layout_x, _ = self.split(x)
        yard = self.layout.yard_design(layout_x)
        return {
            day_id: replace(
                compose_scenario(
                    yard,
                    schedule,
                    self.layout.initial,
                    wake_mode=scenario.wake_mode,
                    wake_interval=scenario.wake_interval,
                ),
                configuration_sources=scenario.configuration_sources,
            )
            for day_id, (schedule, scenario) in self._days.items()
        }

    def constraints(self, x, parameters_valid=True) -> tuple[float, ...]:
        layout_x, _ = self.split(x)
        policy = (0.0 if parameters_valid else 1.0,) * self.policy.constraint_count
        return (*self.layout.constraints(layout_x), *policy)

    def jobs(self, x) -> list[PolicyRun]:
        layout_x, policy_x = self.split(x)
        if any(value > 0 for value in self.layout.constraints(layout_x)):
            return []  # Infeasible spacing: not simulated.
        try:
            parameters = self.policy.policy_parameters(policy_x)
        except ValueError:
            return []  # Rejected by the parameter class: infeasible.
        return [
            PolicyRun(scenario, self.policy.policy, parameters, seed)
            for scenario in self.scenarios(x).values()
            for seed in self.seeds
        ]

    def reduce(self, x, outcomes) -> Evaluation:
        _, policy_x = self.split(x)
        if not outcomes:
            try:
                self.policy.policy_parameters(policy_x)
                valid = True
            except ValueError:
                valid = False
            return Evaluation(inf, self.constraints(x, valid), {"simulated": False})
        per_day, totals = {}, []
        for index, day_id in enumerate(self._days):
            group = outcomes[index * len(self.seeds) : (index + 1) * len(self.seeds)]
            scores = [self.objective.rescore(o.score, day_id) for o in group]
            totals.extend(s.total for s in scores)
            per_day[day_id] = {
                "objective": fmean(s.total for s in scores),
                **{name: fmean(getattr(s, name) for s in scores) for name in asdict(scores[0])},
                "unfinished_trucks": fmean(o.unfinished_trucks for o in group),
            }
        raw = ("truck_wait_minutes", "travel_metres", "shortfall_tonnes", "unfinished_trucks")
        return Evaluation(
            fmean(totals),
            self.constraints(x),
            {
                "simulated": True,
                **self.describe(x),
                **{name: fmean(v[name] for v in per_day.values()) for name in raw},
                "scenarios": per_day,
            },
            simulations=len(outcomes),
        )

    def evaluate(self, x) -> Evaluation:
        return evaluate_serially(self, x)

    def describe(self, x) -> dict:
        layout_x, policy_x = self.split(x)
        return {**self.layout.describe(layout_x), **self.policy.describe(policy_x)}

    def baseline_scenarios(self) -> dict[str, YardScenario]:
        return self.scenarios(self.baseline)

    def with_objective(self, objective) -> "JointProblem":
        return replace(self, objective=objective)

    def with_scenarios(self, scenarios) -> "JointProblem":
        """The same design space on other days; each must share the layout's yard."""
        return replace(self, policy=self.policy.with_scenarios(scenarios))

    def with_fleet(self, catalogue, fleet) -> "JointProblem":
        return replace(
            self,
            layout=problem_with_fleet(self.layout, catalogue, fleet),
            policy=problem_with_fleet(self.policy, catalogue, fleet),
        )

    def metadata(self) -> dict:
        layout = {
            k: v for k, v in self.layout.metadata().items() if k not in ("objective", "seeds")
        }
        policy = {
            k: v for k, v in self.policy.metadata().items() if k not in ("objective", "seeds")
        }
        return {
            "kind": self.kind,
            "layout": layout,
            "policy": policy,
            "seeds": list(self.seeds),
            "objective": asdict(self.objective),
        }


@dataclass(frozen=True)
class RestrictedProblem:
    """A problem with only ``free`` variables exposed; the rest stay at ``x``.

    The free variables' baselines are their values in ``x``, so a solver starts
    from the current design. Outcome stores key designs by the full vector and
    bind to the underlying problem, so restricted solves share simulations with
    each other and with the full problem.
    """

    problem: object
    free: tuple[int, ...]
    x: tuple[float, ...]

    def __post_init__(self):
        free, x = tuple(self.free), tuple(float(v) for v in self.x)
        n = len(self.problem.variables)
        if len(x) != n:
            raise ValueError(f"Expected {n} design values, got {len(x)}")
        if not free or len(set(free)) != len(free) or any(not 0 <= i < n for i in free):
            raise ValueError("free must list distinct variable indices")
        object.__setattr__(self, "free", free)
        object.__setattr__(self, "x", x)

    @property
    def kind(self) -> str:
        return f"restricted_{self.problem.kind}"

    @property
    def outcome_base(self):
        return self.problem

    @property
    def variables(self) -> tuple[DesignVariable, ...]:
        variables = self.problem.variables
        return tuple(replace(variables[i], baseline=self.x[i]) for i in self.free)

    @property
    def constraint_count(self) -> int:
        return self.problem.constraint_count

    @property
    def constraint_barriers(self) -> tuple[str, ...]:
        return constraint_barriers(self.problem)

    @property
    def seeds(self):
        return self.problem.seeds

    def full_design(self, x) -> tuple[float, ...]:
        full = list(self.x)
        for index, value in zip(self.free, x, strict=True):
            full[index] = float(value)
        return tuple(full)

    # Properties, so ``hasattr(restricted, "jobs")`` matches the underlying problem.
    @property
    def jobs(self):
        jobs = self.problem.jobs  # AttributeError for problems evaluated in-process.
        return lambda x: jobs(self.full_design(x))

    @property
    def reduce(self):
        reduce = self.problem.reduce
        return lambda x, outcomes: reduce(self.full_design(x), outcomes)

    def evaluate(self, x) -> Evaluation:
        return self.problem.evaluate(self.full_design(x))

    def describe(self, x) -> dict:
        return self.problem.describe(self.full_design(x))

    def baseline_scenarios(self):
        return self.problem.baseline_scenarios()

    def metadata(self) -> dict:
        names = [v.name for v in self.problem.variables]
        return {
            "kind": self.kind,
            "free": [names[i] for i in self.free],
            "fixed": {names[i]: v for i, v in enumerate(self.x) if i not in self.free},
            "problem": self.problem.metadata(),
        }


@dataclass(frozen=True)
class AlternationCycle:
    """The incumbent after one full pass over the blocks."""

    cycle: int
    x: tuple[float, ...]
    objective: float
    violation: float
    simulations: int


@dataclass(frozen=True)
class AlternationResult:
    """Best design, its evaluation, and the per-cycle and per-block history."""

    x: tuple[float, ...]
    evaluation: Evaluation
    baseline: Evaluation
    cycles: tuple[AlternationCycle, ...]
    solves: tuple  # SolverResult per block solve, in order.
    termination_reason: str

    @property
    def simulations(self) -> int:
        return sum(r.simulations for r in self.solves)

    @property
    def evaluations(self) -> int:
        return sum(r.evaluations for r in self.solves)


def alternate(
    problem,
    blocks: Sequence[Sequence[int]],
    settings,
    *,
    x0=None,
    max_cycles: int = 5,
    tol: float = 1e-6,
    outcomes: OutcomeStore | None = None,
    log: Callable | None = None,
) -> AlternationResult:
    """Block coordinate descent: solve each block with the others fixed, in turn.

    ``settings`` is one SolverSettings for every block or a sequence with one per
    block. Each block solve starts from the incumbent and never returns a worse
    design, so the objective is non-increasing. The loop stops when a full cycle
    improves the objective by at most ``tol`` (or the design does not change),
    or after ``max_cycles``. The stopping point is optimal for each block alone,
    which need not be the joint optimum.
    """
    from mill_yard.optimization.solve import solve

    blocks = [tuple(b) for b in blocks]
    covered = sorted(i for b in blocks for i in b)
    if not blocks or covered != list(range(len(problem.variables))):
        raise ValueError("Blocks must partition the variable indices")
    if type(max_cycles) is not int or max_cycles < 1:
        raise ValueError("max_cycles must be a positive integer")
    per_block = list(settings) if isinstance(settings, (list, tuple)) else [settings] * len(blocks)
    if len(per_block) != len(blocks):
        raise ValueError("Give one solver setting, or one per block")
    log = log or (lambda message: None)
    if outcomes is None and hasattr(problem, "jobs"):
        outcomes = OutcomeStore()
    x = tuple(float(v) for v in (x0 if x0 is not None else (v.baseline for v in problem.variables)))
    solves, cycles, baseline, current = [], [], None, None
    reason = "max_cycles"
    for cycle in range(1, max_cycles + 1):
        start_x = x
        start = current
        for index, (block, block_settings) in enumerate(zip(blocks, per_block, strict=True)):
            restricted = RestrictedProblem(problem, block, x)
            result = solve(restricted, block_settings, outcomes=outcomes)
            solves.append(result)
            if baseline is None:
                baseline = result.baseline
            x, current = restricted.full_design(result.best_x), result.best
            log(
                f"Cycle {cycle}, block {index + 1}: objective {current.objective:.6g}, "
                f"violation {current.violation:.3g}"
            )
        cycles.append(
            AlternationCycle(
                cycle,
                x,
                current.objective,
                current.violation,
                sum(r.simulations for r in solves),
            )
        )
        if x == start_x:
            reason = "no_change"
            break
        if (
            start is not None
            and start.violation == current.violation == 0
            and isfinite(start.objective)
            and start.objective - current.objective <= tol
        ):
            reason = "tolerance"
            break
    return AlternationResult(x, current, baseline, tuple(cycles), tuple(solves), reason)


@dataclass(frozen=True)
class NestedProblem:
    """Bilevel formulation: the outer variables, each scored by an inner solve.

    Evaluating an outer design solves the ``inner`` block with the outer block
    fixed (starting from ``x0``, default the baseline, with ``inner_settings``)
    and returns that solve's best evaluation. The outer search also starts at ``x0``. If every inner solve found its true
    optimum, minimizing this problem would equal the joint problem. All inner
    solves of a simulation-backed problem share one outcome store.
    """

    problem: object
    outer: tuple[int, ...]
    inner_settings: object  # SolverSettings
    outcomes: OutcomeStore | None = field(default=None, compare=False)
    # One (full x, inner evaluations, inner simulations) entry per inner solve.
    inner_log: list = field(default_factory=list, compare=False)
    x0: tuple[float, ...] | None = None

    def __post_init__(self):
        if self.outcomes is None and hasattr(self.problem, "jobs"):
            object.__setattr__(self, "outcomes", OutcomeStore())
        outer = tuple(self.outer)
        n = len(self.problem.variables)
        if not outer or len(set(outer)) != len(outer) or any(not 0 <= i < n for i in outer):
            raise ValueError("outer must list distinct variable indices")
        if len(outer) == n:
            raise ValueError("Leave at least one variable for the inner problem")
        object.__setattr__(self, "outer", outer)
        object.__setattr__(self, "inner", tuple(i for i in range(n) if i not in outer))
        x0 = tuple(v.baseline for v in self.problem.variables) if self.x0 is None else self.x0
        if len(x0) != n:
            raise ValueError(f"x0 needs {n} values")
        object.__setattr__(self, "x0", tuple(float(v) for v in x0))

    @property
    def kind(self) -> str:
        return f"nested_{self.problem.kind}"

    @property
    def variables(self) -> tuple[DesignVariable, ...]:
        variables = self.problem.variables
        return tuple(replace(variables[i], baseline=self.x0[i]) for i in self.outer)

    @property
    def constraint_count(self) -> int:
        return self.problem.constraint_count

    @property
    def constraint_barriers(self) -> tuple[str, ...]:
        return constraint_barriers(self.problem)

    def full_design(self, x) -> tuple[float, ...]:
        full = list(self.x0)
        for index, value in zip(self.outer, x, strict=True):
            full[index] = float(value)
        return tuple(full)

    def inner_result(self, x):
        """Solve the inner block for one outer design; returns (full x, SolverResult)."""
        from mill_yard.optimization.solve import solve

        restricted = RestrictedProblem(self.problem, self.inner, self.full_design(x))
        result = solve(restricted, self.inner_settings, outcomes=self.outcomes)
        full = restricted.full_design(result.best_x)
        self.inner_log.append((full, result.evaluations, result.simulations))
        return full, result

    def evaluate(self, x) -> Evaluation:
        full, result = self.inner_result(x)
        best = result.best
        return Evaluation(
            best.objective,
            best.constraints,
            {**best.details, "inner_x": full, "inner_evaluations": result.evaluations},
            simulations=result.simulations,
        )

    def describe(self, x) -> dict:
        return self.problem.describe(self.full_design(x))

    def metadata(self) -> dict:
        names = [v.name for v in self.problem.variables]
        return {
            "kind": self.kind,
            "outer": [names[i] for i in self.outer],
            "inner": [names[i] for i in self.inner],
            "inner_settings": self.inner_settings.metadata(),
            "problem": self.problem.metadata(),
        }
