"""Joint layout-policy problem and its decomposed formulations."""

from dataclasses import dataclass, replace

import pytest

from mill_yard.evaluations.runs import RunPool
from mill_yard.model.configuration import (
    InfeedDesign,
    InitialConditions,
    InitialStock,
    LoaderDesign,
    LoaderStart,
    PileDesign,
    ScheduledArrival,
    TruckSchedule,
    YardDesign,
    compose_scenario,
)
from mill_yard.model.scenario import StopSpec
from mill_yard.model.types import Point
from mill_yard.optimization.fleet import FleetCatalogue, LoaderType
from mill_yard.optimization.joint import JointProblem, NestedProblem, RestrictedProblem, alternate
from mill_yard.optimization.layout import LayoutProblem, LayoutScenario, MovableAsset
from mill_yard.optimization.parameter_space import FieldSpace
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import (
    CachedProblem,
    DesignVariable,
    Evaluation,
    OutcomeStore,
    with_relative_objective,
)
from mill_yard.optimization.solve import CoordinateSettings, SolverSettings, solve
from mill_yard.policies.fifo import FifoParameters

YARD = YardDesign(
    stops=(StopSpec("bay", Point(0, 0), 2),),
    piles=(PileDesign("p1", Point(50, 0), 200), PileDesign("p2", Point(50, 40), 200)),
    infeeds=(InfeedDesign("mill", Point(100, 0), 50, 1, 10, 30, 2),),
    loaders=(LoaderDesign("l1", 10, 50, 5, 5),),
)
INITIAL = InitialConditions(
    piles=(InitialStock("p1", 40),),
    infeeds=(InitialStock("mill", 20),),
    loaders=(LoaderStart("l1", Point(0, 0)),),
)
DAYS = {
    "early": TruckSchedule(60, tuple(ScheduledArrival(t, 20, f"t{t}") for t in (0, 10, 20, 30))),
    "late": TruckSchedule(80, tuple(ScheduledArrival(t, 15, f"t{t}") for t in (5, 25, 45))),
}
ASSETS = (MovableAsset("pile", "p1", (0, 150), (-50, 50)),)
SPACE = FieldSpace({"target_fraction": (0.4, 0.9)})


def make_joint(yard=YARD, **kwargs):
    layout = LayoutProblem(YARD, DAYS["early"], INITIAL, ASSETS, min_spacing=10)
    scenarios = {k: compose_scenario(yard, v, INITIAL) for k, v in DAYS.items()}
    policy = PolicyParameterProblem(scenarios, "fifo", FifoParameters(), SPACE)
    return JointProblem(layout, policy, **kwargs)


def test_joint_variables_are_layout_then_policy():
    joint = make_joint()
    assert [v.name for v in joint.variables] == ["pile.p1.x", "pile.p1.y", "target_fraction"]
    assert (joint.layout_indices, joint.policy_indices) == ((0, 1), (2,))
    assert joint.baseline == (50, 0, 0.65)


def test_joint_matches_the_policy_problem_on_the_moved_layout():
    joint = make_joint()
    x = (80.0, 30.0, 0.5)
    moved = {
        k: compose_scenario(joint.layout.yard_design(x[:2]), v, INITIAL) for k, v in DAYS.items()
    }
    reference = PolicyParameterProblem(moved, "fifo", FifoParameters(), SPACE).evaluate((0.5,))
    evaluation = joint.evaluate(x)
    assert evaluation.objective == reference.objective
    assert evaluation.details["scenarios"] == reference.details["scenarios"]
    assert evaluation.simulations == 2


def test_infeasible_layouts_and_parameters_are_not_simulated():
    joint = make_joint()
    crowded = joint.evaluate((95.0, 0.0, 0.65))  # On top of the mill.
    assert not crowded.feasible
    assert crowded.simulations == 0
    fifo_bounds = FieldSpace({"low_fraction": (0.05, 0.9)})
    joint = replace(joint, policy=replace(joint.policy, space=fifo_bounds))
    invalid = joint.evaluate((50.0, 0.0, 0.8))  # low >= target.
    assert invalid.constraints[-1] == 1.0
    assert invalid.simulations == 0


def test_days_must_share_the_layout_yard():
    other = replace(YARD, infeeds=(replace(YARD.infeeds[0], capacity=60),))
    with pytest.raises(ValueError, match="must use the layout problem's yard"):
        make_joint(other)


def test_joint_problem_rejects_a_multi_day_layout_problem():
    layout = LayoutProblem(
        YARD,
        DAYS["early"],
        INITIAL,
        ASSETS,
        additional_scenarios=(LayoutScenario("late", DAYS["late"]),),
    )
    policy = make_joint().policy
    with pytest.raises(ValueError, match="single day"):
        JointProblem(layout, policy)


def test_relative_objective_and_fleets_apply_to_the_joint_problem():
    joint = with_relative_objective(make_joint(), 0.5, 0.1)
    assert set(joint.objective.baselines) == set(DAYS)
    assert joint.evaluate(joint.baseline).objective == pytest.approx(
        1 + 0.1 * joint.evaluate(joint.baseline).details["shortfall_tonnes"]
    )
    catalogue = FleetCatalogue((LoaderType("a", 10, 50, 5, 5, (Point(0, 0), Point(0, 10))),))
    bigger = joint.with_fleet(catalogue, catalogue.fleet({"a": 2}))
    assert len(bigger.layout.yard.loaders) == 2
    assert all(len(s.loaders) == 2 for s in bigger.scenarios(bigger.baseline).values())
    assert bigger.objective == joint.objective


def test_parallel_joint_evaluation_matches_serial():
    joint = make_joint()
    designs = [(50.0, 0.0, 0.65), (30.0, 30.0, 0.5), (120.0, -40.0, 0.8)]
    serial = CachedProblem(joint).evaluate_many(designs)
    with RunPool(2) as pool:
        parallel = CachedProblem(joint, pool=pool).evaluate_many(designs)
    assert [e.objective for e in parallel] == [e.objective for e in serial]


def test_restricted_problem_fixes_the_other_variables_and_shares_outcomes():
    joint = make_joint()
    x = (80.0, 30.0, 0.5)
    restricted = RestrictedProblem(joint, joint.policy_indices, x)
    assert [v.name for v in restricted.variables] == ["target_fraction"]
    assert restricted.variables[0].baseline == 0.5
    assert restricted.full_design((0.7,)) == (80.0, 30.0, 0.7)
    store = OutcomeStore()
    CachedProblem(restricted, outcomes=store)((0.7,))
    full = CachedProblem(joint, outcomes=store)
    evaluation = full((80.0, 30.0, 0.7))
    assert full.reused == 1
    assert evaluation.objective == joint.evaluate((80.0, 30.0, 0.7)).objective


# Analytic two-variable problems: no simulation, exact optima.
@dataclass(frozen=True)
class Analytic:
    function: object
    kind: str = "analytic"
    constraint_count: int = 0

    @property
    def variables(self):
        return (DesignVariable("x", -3, 3, 0.0), DesignVariable("y", -3, 3, 0.0))

    def evaluate(self, x):
        return Evaluation(self.function(*x))

    def describe(self, x):
        return {"x": x[0], "y": x[1]}

    def metadata(self):
        return {"kind": self.kind}


def coupled_quadratic(x, y):
    """Convex with coupling; the joint optimum is (0, 2) with value 1."""
    return (x - 1) ** 2 + (y - 2) ** 2 + x * y


def kinked(x, y):
    """Nonsmooth: (0, 0) is optimal along each axis, but (1, 1) is optimal jointly."""
    return 2 * abs(x - y) + (x - 1) ** 2 + (y - 1) ** 2


FINE = SolverSettings(method="coordinate", budget=200, coordinate=CoordinateSettings(tol=1e-5))


def test_alternation_reaches_the_joint_optimum_on_a_convex_problem():
    result = alternate(Analytic(coupled_quadratic), [(0,), (1,)], FINE, max_cycles=40, tol=1e-9)
    assert result.x == pytest.approx((0.0, 2.0), abs=1e-3)
    assert result.evaluation.objective == pytest.approx(1.0, abs=1e-6)
    objectives = [c.objective for c in result.cycles]
    assert objectives == sorted(objectives, reverse=True)  # Never increases.


def test_alternation_can_stall_where_the_joint_optimum_is_lower():
    problem = Analytic(kinked)
    result = alternate(problem, [(0,), (1,)], FINE)
    assert result.x == (0.0, 0.0)
    assert result.termination_reason == "no_change"
    grid = [i / 10 for i in range(-30, 31)]
    best = min(kinked(x, y) for x in grid for y in grid)
    assert best == pytest.approx(0.0)
    assert result.evaluation.objective == pytest.approx(2.0)


def test_nested_problem_scores_each_outer_design_by_its_inner_optimum():
    nested = NestedProblem(Analytic(coupled_quadratic), (0,), FINE)
    assert [v.name for v in nested.variables] == ["x"]
    evaluation = nested.evaluate((1.0,))  # Inner optimum y = 1.5, f = 0 + 0.25 + 1.5.
    assert evaluation.objective == pytest.approx(1.75, abs=1e-6)
    result = solve(nested, FINE)
    assert result.best_x[0] == pytest.approx(0.0, abs=1e-3)
    assert result.best.objective == pytest.approx(1.0, abs=1e-6)


def test_alternation_on_the_joint_simulation_problem_never_gets_worse():
    joint = make_joint()
    settings = SolverSettings(method="coordinate", budget=6)
    result = alternate(joint, [joint.layout_indices, joint.policy_indices], settings, max_cycles=2)
    assert result.evaluation.rank <= result.baseline.rank
    assert len(result.solves) == 2 * len(result.cycles)
    assert result.simulations <= 2 * result.evaluations  # Reused designs are not re-run.


def test_alternation_validates_blocks():
    with pytest.raises(ValueError, match="partition"):
        alternate(Analytic(kinked), [(0,)], FINE)
    with pytest.raises(ValueError, match="one per block"):
        alternate(Analytic(kinked), [(0,), (1,)], [FINE])


def test_nested_problem_starts_from_x0_and_logs_inner_solves():
    nested = NestedProblem(Analytic(coupled_quadratic), (0,), FINE, x0=(2.0, -1.0))
    assert nested.variables[0].baseline == 2.0
    assert nested.full_design((1.0,)) == (1.0, -1.0)
    evaluation = nested.evaluate((1.0,))
    full, evaluations, _ = nested.inner_log[-1]
    assert full[1] == pytest.approx(1.5, abs=1e-3)
    assert evaluations >= 1
    assert evaluation.objective == pytest.approx(1.75, abs=1e-6)
