"""Baseline-relative objective and outcome reuse across objectives."""

import pytest

from mill_yard.evaluations.objective import BaselineTotals, ObjectiveParameters, RelativeObjective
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
from mill_yard.optimization.layout import LayoutProblem, MovableAsset
from mill_yard.optimization.problem import CachedProblem, OutcomeStore, with_relative_objective
from mill_yard.optimization.solve import SolverSettings, solve


@pytest.fixture
def layout():
    """One loader, two piles, and four trucks: FIFO has nonzero wait and travel."""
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
    return LayoutProblem(
        yard,
        schedule,
        initial,
        (MovableAsset("pile", "p1", (0, 150), (-50, 50)),),
        min_spacing=10.0,
    )


def test_relative_score_matches_its_formula():
    objective = RelativeObjective(0.25, 2.0, {"day": BaselineTotals(100.0, 4000.0)})
    score = objective.score(50.0, 6000.0, 0.5, "day")
    assert score.total == pytest.approx(0.25 * 0.5 + 0.75 * 1.5 + 2.0 * 0.5)
    assert objective.rescore(score, "day") == score
    with pytest.raises(ValueError, match="no baseline"):
        objective.score(1.0, 1.0, 0.0, "other")


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: RelativeObjective(alpha=1.5), "alpha"),
        (lambda: RelativeObjective(shortfall_price=-1), "shortfall_price"),
        (lambda: BaselineTotals(0.0, 10.0), "positive"),
        (lambda: RelativeObjective(baselines={"day": (1, 2)}), "BaselineTotals"),
    ],
)
def test_relative_objective_validation(build, message):
    with pytest.raises(ValueError, match=message):
        build()


def test_fixed_references_score_raw_totals_like_before():
    p = ObjectiveParameters(reference_wait=30, wait_weight=2)
    score = p.score(60.0, 5000.0, 10.0)
    assert score.total == pytest.approx((2 * 2 + 1 + 1) / 4)


def test_baseline_design_scores_one_plus_priced_shortfall(layout):
    for alpha in (0.0, 0.3, 1.0):
        problem = with_relative_objective(layout, alpha, shortfall_price=0.5)
        baseline = problem.objective.baselines["scenario"]
        evaluation = problem.evaluate(layout.baseline)
        assert evaluation.objective == pytest.approx(1 + 0.5 * baseline.shortfall_tonnes)
        assert evaluation.details["truck_wait_minutes"] == pytest.approx(
            baseline.truck_wait_minutes
        )


def test_outcome_store_rescores_designs_without_simulating(layout):
    baselines = with_relative_objective(layout).objective.baselines
    store = OutcomeStore()
    designs = [(20.0, 30.0), (80.0, -20.0), (110.0, 40.0)]
    first = CachedProblem(with_relative_objective(layout, 0.2, baselines=baselines), outcomes=store)
    first.evaluate_many(designs)
    assert first.simulations == 3
    assert first.reused == 0
    assert len(store) == 3

    other = with_relative_objective(layout, 0.8, baselines=baselines)
    reused = CachedProblem(other, outcomes=store)
    evaluations = reused.evaluate_many(designs)
    assert reused.simulations == 0
    assert reused.reused == 3
    fresh = [other.evaluate(x) for x in designs]
    assert [e.objective for e in evaluations] == [e.objective for e in fresh]


def test_outcome_store_rejects_a_problem_that_simulates_something_else(layout):
    store = OutcomeStore()
    CachedProblem(layout, outcomes=store)
    CachedProblem(layout.with_objective(ObjectiveParameters(wait_weight=3)), outcomes=store)
    with pytest.raises(ValueError, match="different problem"):
        CachedProblem(LayoutProblem(**{**vars_of(layout), "seeds": (1,)}), outcomes=store)


def vars_of(problem):
    return {
        name: getattr(problem, name)
        for name in ("yard", "schedule", "initial", "assets", "min_spacing")
    }


def test_sweep_solves_share_simulations(layout):
    baselines = with_relative_objective(layout).objective.baselines
    store = OutcomeStore()
    settings = SolverSettings(method="coordinate", budget=8)
    results = [
        solve(with_relative_objective(layout, alpha, baselines=baselines), settings, outcomes=store)
        for alpha in (0.25, 0.75)
    ]
    assert results[1].reused >= 1  # At least the shared baseline design.
    assert results[1].simulations + results[1].reused == results[1].evaluations
