"""Policy-weight and layout problems built from small in-memory yards."""

from dataclasses import replace

import pytest

from mill_yard.evaluations.objective import evaluate_objective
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
)
from mill_yard.model.scenario import StopSpec
from mill_yard.model.types import Point
from mill_yard.optimization.layout import LayoutProblem, LayoutScenario, MovableAsset
from mill_yard.optimization.parameter_space import FieldSpace
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import CachedProblem, with_relative_objective
from mill_yard.optimization.weight_space import FeatureWeightSpace
from mill_yard.policies.feature_scored import FeatureScoredParameters, FeatureScoredPolicy
from mill_yard.policies.features import FeatureWeights
from mill_yard.policies.fifo import FifoParameters
from mill_yard.policies.threshold import ThresholdPolicy
from mill_yard.simulation.engine import run_yard


@pytest.fixture
def components():
    yard = YardDesign(
        stops=(StopSpec("bay", Point(0, 0), 2),),
        piles=(PileDesign("p1", Point(50, 0), 200), PileDesign("p2", Point(50, 40), 200)),
        infeeds=(InfeedDesign("mill", Point(100, 0), 50, 1, 10, 30, 2),),
        loaders=(LoaderDesign("l1", 10, 50, 5, 5),),
    )
    schedule = TruckSchedule(60, tuple(ScheduledArrival(t, 20, f"t{t}") for t in (0, 10, 20, 30)))
    initial = InitialConditions(
        piles=(InitialStock("p1", 40),),
        infeeds=(InitialStock("mill", 20),),
        loaders=(LoaderStart("l1", Point(0, 0)),),
    )
    return yard, schedule, initial


def make_layout(components, **kwargs):
    yard, schedule, initial = components
    defaults = {
        "assets": (MovableAsset("pile", "p1", (0, 150), (-50, 50)),),
        "min_spacing": 10.0,
    }
    return LayoutProblem(yard, schedule, initial, **(defaults | kwargs))


def test_weight_space_unit_coordinates_round_trip_and_cover_the_simplex():
    space = FeatureWeightSpace()
    weights = FeatureWeights(0.25, 0.4, 0.15, 0.2)
    coordinates = space.to_unit_coordinates(weights)
    assert vars(space.from_unit_coordinates(coordinates)) == pytest.approx(vars(weights))
    assert space.from_unit_coordinates((1, 0, 0)).truck == 1
    assert space.from_unit_coordinates((0, 0, 0)).cost == 1
    partial = FeatureWeightSpace(fixed_weights={"bay_release": 0.2})
    assert sum(vars(partial.from_unit_coordinates((0.5, 0.5, 0.5))).values()) == pytest.approx(1)
    with pytest.raises(ValueError, match="fixed value"):
        space.to_unit_coordinates(FeatureWeights(0.2, 0.35, 0.1, 0.15, 0.2))


def test_policy_problem_scores_the_feature_scored_policy(tiny_yard, multi_area_yard):
    problem = PolicyParameterProblem({"tiny": tiny_yard, "areas": multi_area_yard})
    assert [v.name for v in problem.variables] == ["stick_truck", "stick_mill", "stick_inventory"]
    x = (0.5, 0.5, 0.5)
    evaluation = problem.evaluate(x)
    expected = [
        evaluate_objective(
            run_yard(scenario, FeatureScoredPolicy(problem.policy_parameters(x)), record="summary")
        ).total
        for scenario in (tiny_yard, multi_area_yard)
    ]
    assert evaluation.objective == pytest.approx(sum(expected) / 2)
    assert evaluation.simulations == 2
    assert evaluation.details["weights"]["truck"] == 0.5
    assert problem.describe(x)["weights"]["cost"] == pytest.approx(0.125)


def test_policy_problem_rejects_incompatible_inputs(tiny_yard):
    with pytest.raises(ValueError, match="at least one scenario"):
        PolicyParameterProblem({})
    legacy = FeatureScoredParameters(feature_version=2)
    five = FeatureWeightSpace(
        trainable_weights=("truck", "mill", "inventory", "cost", "bay_release"), fixed_weights={}
    )
    with pytest.raises(ValueError, match="version 2"):
        PolicyParameterProblem({"tiny": tiny_yard}, "feature-scored", legacy, five)
    with pytest.raises(ValueError, match="no parameters"):
        PolicyParameterProblem({"tiny": tiny_yard}, "threshold")
    with pytest.raises(ValueError, match="Choose the fifo parameters"):
        PolicyParameterProblem({"tiny": tiny_yard}, "fifo")
    with pytest.raises(ValueError, match="only to feature-scored"):
        PolicyParameterProblem({"tiny": tiny_yard}, "fifo", space=FeatureWeightSpace())
    with pytest.raises(ValueError, match="no field"):
        PolicyParameterProblem({"tiny": tiny_yard}, "fifo", space=FieldSpace({"typo": (0, 1)}))


def test_field_space_tunes_any_policy_and_rejects_invalid_parameters(tiny_yard):
    problem = PolicyParameterProblem(
        {"tiny": tiny_yard},
        "fifo",
        space=FieldSpace({"low_fraction": (0.05, 0.6), "target_fraction": (0.3, 0.9)}),
        seeds=(0, 1),
    )
    assert problem.constraint_count == 1
    assert [v.baseline for v in problem.variables] == [0.25, 0.65]
    assert problem.policy_parameters((0.1, 0.5)) == FifoParameters(
        low_fraction=0.1, target_fraction=0.5
    )
    valid = problem.evaluate((0.1, 0.5))
    assert valid.feasible
    assert valid.simulations == 2  # One run per seed.
    invalid = problem.evaluate((0.6, 0.3))  # low >= target is rejected by FifoParameters.
    assert not invalid.feasible
    assert invalid.simulations == 0


def test_nested_feature_scales_can_be_optimized(tiny_yard):
    space = FieldSpace({"features.wait_reference": (5, 60)})
    problem = PolicyParameterProblem({"tiny": tiny_yard}, space=space)
    assert problem.policy_parameters((12.0,)).features.wait_reference == 12.0


def test_parallel_evaluation_matches_serial(tiny_yard, multi_area_yard):
    problem = PolicyParameterProblem({"tiny": tiny_yard, "areas": multi_area_yard})
    designs = [(0.2, 0.5, 0.5), (0.7, 0.1, 0.9), (0.5, 0.5, 0.5)]
    serial = CachedProblem(problem).evaluate_many(designs)
    with RunPool(2) as pool:
        parallel = CachedProblem(problem, pool=pool).evaluate_many(designs)
    assert [e.objective for e in parallel] == [e.objective for e in serial]
    assert [e.details for e in parallel] == [e.details for e in serial]


def test_layout_moves_assets_through_the_yard_design(components):
    problem = make_layout(components)
    assert [v.name for v in problem.variables] == ["pile.p1.x", "pile.p1.y"]
    assert problem.baseline == (50, 0)
    scenario = problem.scenario((120, -20))
    assert {p.id: p.location for p in scenario.piles}["p1"] == Point(120, -20)
    assert {p.id: p.initial for p in scenario.piles} == {"p1": 40, "p2": 0}
    assert scenario.horizon == 60


def test_spacing_constraints_cover_every_located_asset_and_skip_simulation(components):
    problem = make_layout(components)
    # p1 against bay, p2, and mill; fixed pairs are not constraints.
    assert problem.constraint_count == 3
    assert max(problem.constraints((95, 0))) == pytest.approx(5)

    assert problem.jobs((95, 0)) == []  # Infeasible layouts are not simulated.
    evaluation = problem.evaluate((95, 0))
    assert not evaluation.feasible
    assert evaluation.objective == float("inf")
    assert evaluation.simulations == 0


def test_layout_evaluation_matches_a_direct_run(components):
    problem = make_layout(components, policy="threshold")
    evaluation = problem.evaluate((80, 10))
    result = run_yard(problem.scenario((80, 10)), ThresholdPolicy(), record="summary")
    direct = evaluate_objective(result)
    assert evaluation.feasible
    assert evaluation.objective == pytest.approx(direct.total)


def busy_day():
    """A second day on the same yard: more trucks over a longer horizon."""
    return LayoutScenario(
        "busy", TruckSchedule(90, tuple(ScheduledArrival(t, 20, f"b{t}") for t in range(0, 60, 8)))
    )


def test_multi_day_layout_averages_every_day_and_seed(components):
    single = make_layout(components, policy="threshold", seeds=(0, 1))
    both = make_layout(
        components, policy="threshold", seeds=(0, 1), additional_scenarios=(busy_day(),)
    )
    assert list(both.baseline_scenarios()) == ["scenario", "busy"]
    assert len(both.jobs((80, 10))) == 4  # Two days, two seeds each.
    busy = single.with_layout_scenarios((busy_day(),))
    assert busy.scenario_id == "busy"
    assert not busy.additional_scenarios

    evaluation = both.evaluate((80, 10))
    days = [single.evaluate((80, 10)), busy.evaluate((80, 10))]
    assert evaluation.objective == pytest.approx(sum(d.objective for d in days) / 2)
    assert evaluation.details["scenarios"]["busy"]["objective"] == pytest.approx(days[1].objective)
    assert evaluation.details["travel_metres"] == pytest.approx(
        sum(d.details["travel_metres"] for d in days) / 2
    )
    # A one-day problem reports exactly what it did before days existed.
    assert "scenarios" not in days[0].details


def test_multi_day_layout_needs_a_relative_baseline_per_day(components):
    problem = with_relative_objective(
        make_layout(components, additional_scenarios=(busy_day(),)), shortfall_price=0.05
    )
    assert set(problem.objective.baselines) == {"scenario", "busy"}
    evaluation = problem.evaluate(problem.baseline)
    # FIFO at the baseline design is the reference, so each day scores 1 at alpha 0.5.
    for day in evaluation.details["scenarios"].values():
        assert day["objective"] == pytest.approx(1 + 0.05 * day["shortfall_tonnes"])
    with pytest.raises(ValueError, match="unique"):
        make_layout(components, additional_scenarios=(replace(busy_day(), id="scenario"),))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"assets": ()}, "at least one"),
        ({"assets": (MovableAsset("pile", "missing", (0, 1), (0, 1)),)}, "no pile"),
        ({"assets": (MovableAsset("pile", "p1", (60, 70), (0, 1)),)}, "outside its bounds"),
        ({"policy": "human"}, "automated"),
    ],
)
def test_layout_rejects_invalid_selections(components, kwargs, message):
    with pytest.raises(ValueError, match=message):
        make_layout(components, **kwargs)


def test_moving_a_stop_still_runs_yard_validation(components):
    yard, schedule, initial = components
    problem = make_layout(
        (yard, schedule, initial),
        assets=(MovableAsset("stop", "bay", (-20, 20), (-20, 20)),),
        min_spacing=0.0,
    )
    assert problem.constraint_count == 0
    assert problem.yard_design((5, 5)).stops[0] == replace(yard.stops[0], location=Point(5, 5))


@pytest.mark.parametrize("method", ["coordinate", "slsqp"])
def test_solver_results_do_not_depend_on_worker_count(components, method):
    from mill_yard.optimization.solve import SolverSettings, solve

    if method == "slsqp":
        pytest.importorskip("scipy")
    problem = make_layout(components, assets=(MovableAsset("pile", "p1", (0, 150), (-50, 50)),))
    results = [
        solve(problem, SolverSettings(method=method, budget=9, workers=workers))
        for workers in (1, 2)
    ]
    assert results[0].best_x == results[1].best_x
    assert [p.objective for p in results[0].history] == [p.objective for p in results[1].history]
