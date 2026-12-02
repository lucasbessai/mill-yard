"""Pareto sweep over the relative objective's wait-travel weight."""

from pathlib import Path

import pytest
from test_joint import INITIAL, YARD, make_joint

from mill_yard.model.configuration import ScheduledArrival, TruckSchedule, compose_scenario
from mill_yard.optimization.pareto import (
    DesignPoint,
    non_dominated,
    pareto_sweep,
    validate_designs,
)
from mill_yard.optimization.problem import with_relative_objective
from mill_yard.optimization.solve import SolverSettings

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = SolverSettings(method="coordinate", budget=6)


def point(wait, travel, shortfall=0.0):
    return DesignPoint((wait, travel), wait, travel, shortfall, 0.0)


def test_front_keeps_only_non_dominated_points_sorted_by_wait():
    a, b, c, d = point(0.5, 1.2), point(0.8, 0.9), point(0.9, 1.0), point(1.0, 0.8)
    shortfall = point(0.4, 0.8, shortfall=2.0)  # Best wait and travel, but some shortfall.
    assert non_dominated([c, d, a, b, shortfall]) == (shortfall, a, b, d)
    assert point(1, 1).objective(0.25, 0.1) == pytest.approx(1.0)
    assert not point(1, 1).dominates(point(1, 1))


@pytest.fixture(scope="module")
def sweep():
    problem = with_relative_objective(make_joint(), 0.5, 0.1)
    return pareto_sweep(problem, [1.0, 0.0, 0.5], SETTINGS, shortfall_prices=[0.1, 1.0])


def test_sweep_optima_match_their_solves(sweep):
    assert [(s.alpha, s.shortfall_price) for s in sweep.solves] == [
        (1.0, 0.1),
        (0.0, 0.1),
        (0.5, 0.1),
        (1.0, 1.0),
        (0.0, 1.0),
        (0.5, 1.0),
    ]
    for solve in sweep.solves:
        assert solve.point.objective(solve.alpha, solve.shortfall_price) == pytest.approx(
            solve.result.best.objective
        )
    assert (sweep.baseline.relative_wait, sweep.baseline.relative_travel) == pytest.approx((1, 1))


def test_sweep_reuses_simulations_and_fronts_every_design(sweep):
    assert sum(s.result.reused for s in sweep.solves) > 0
    assert len(sweep.points) == len([o for o in sweep.store.outcomes.values() if o])
    assert set(sweep.front) <= set(sweep.points)
    for p in sweep.points:
        assert p in sweep.front or any(q.dominates(p) for q in sweep.front)
    # No optimum of a weighted sum is dominated (ties aside).
    for solve in sweep.solves:
        assert not any(q.dominates(solve.point) for q in sweep.points) or (
            solve.point in sweep.front
        )


def test_validation_rebuilds_baselines_on_held_out_days(sweep):
    later = TruckSchedule(90, tuple(ScheduledArrival(t, 18, f"v{t}") for t in (2, 12, 40, 60)))
    scenarios = {"held_out": compose_scenario(YARD, later, INITIAL)}
    baseline, points = validate_designs(
        sweep.problem, scenarios, [s.point.x for s in sweep.solves[:2]]
    )
    assert (baseline.relative_wait, baseline.relative_travel) == pytest.approx((1, 1))
    assert len(points) == 2


def test_sweep_needs_a_relative_objective():
    with pytest.raises(ValueError, match="relative objective"):
        pareto_sweep(make_joint(), [0.5], SETTINGS)
    with pytest.raises(ValueError, match="within"):
        pareto_sweep(with_relative_objective(make_joint()), [1.5], SETTINGS)


EXPERIMENT = (
    ROOT / "configs/experiments/validation/1area_multi_mill__004trucks_mixed_stock_120min.yaml"
)
LAYOUT = f"""kind: layout_optimization
schema_version: 1
experiment: {EXPERIMENT.as_posix()}
assets: [{{kind: pile, id: pile-1}}]
bounds: {{x: [-50, 250], y: [-50, 100]}}
objective: {{mode: relative, alpha: 0.5}}
solver: {{method: coordinate, budget: 3}}
"""


def test_pareto_command_prints_optima_and_saves_a_plot(tmp_path, capsys):
    from mill_yard.cli import main

    config = tmp_path / "problem.yaml"
    config.write_text(LAYOUT, encoding="utf-8")
    figure = tmp_path / "front.png"
    assert (
        main(["pareto", str(config), "--alphas", "0", "1", "--plot", str(figure), "--quiet"]) == 0
    )
    output = capsys.readouterr().out
    assert "non-dominated" in output
    assert figure.exists()
    with pytest.raises(SystemExit):
        main(["pareto", str(config), "--validate", str(EXPERIMENT), "--quiet"])


def test_fleets_validate_against_the_reference_fleets_baselines(sweep, tmp_path):
    from mill_yard.model.types import Point
    from mill_yard.optimization.fleet import FleetCatalogue, LoaderType, scenario_with_fleet
    from mill_yard.optimization.pareto import held_out_baselines
    from mill_yard.optimization.plots import plot_fleet_fronts

    later = TruckSchedule(90, tuple(ScheduledArrival(t, 18, f"v{t}") for t in (2, 12, 40, 60)))
    days = {"held_out": compose_scenario(YARD, later, INITIAL)}
    baselines = held_out_baselines(sweep.problem, days)
    catalogue = FleetCatalogue((LoaderType("a", 10, 50, 5, 5, (Point(0, 0), Point(0, 10))),))
    fleet = catalogue.fleet({"a": 2})
    bigger = sweep.problem.with_fleet(catalogue, fleet)
    fleet_days = {k: scenario_with_fleet(v, catalogue, fleet) for k, v in days.items()}
    base, points = validate_designs(
        bigger, fleet_days, [sweep.solves[0].point.x], baselines=baselines
    )
    # Two loaders against the one-loader reference FIFO: waits shrink below 1.
    assert base.relative_wait < 1
    assert len(points) == 1
    figure = plot_fleet_fronts(
        {"one": sweep, "two": sweep}, tmp_path / "fleets.png", {"two": (base, points * 6)}
    )
    assert figure.exists()


def test_epsilon_problem_minimizes_wait_with_a_relaxable_travel_cap(sweep):
    from mill_yard.optimization.pareto import EpsilonConstraintProblem, relative_point
    from mill_yard.optimization.problem import constraint_barriers

    problem = EpsilonConstraintProblem(sweep.problem, 0.9)
    assert problem.constraint_count == sweep.problem.constraint_count + 1
    assert constraint_barriers(problem)[-1] == "PB"
    assert set(constraint_barriers(problem)[:-1]) <= {"EB"}
    x = sweep.solves[0].point.x
    outcomes = sweep.store.outcomes[x]
    evaluation = problem.reduce(x, outcomes)
    point = relative_point(sweep.problem, x, evaluation)
    assert evaluation.constraints[-1] == pytest.approx(point.relative_travel - 0.9)
    assert evaluation.objective == pytest.approx(
        point.relative_wait + sweep.problem.objective.shortfall_price * point.shortfall_tonnes,
        abs=1e-9,
    )
    with pytest.raises(ValueError, match="positive"):
        EpsilonConstraintProblem(sweep.problem, 0)
    with pytest.raises(ValueError, match="relative objective"):
        EpsilonConstraintProblem(make_joint(), 1.0)


def test_epsilon_sweep_shares_the_alpha_sweeps_simulations(sweep):
    from mill_yard.optimization.pareto import epsilon_sweep

    store = sweep.store.copy()
    before = len(store)
    travels = sorted(p.relative_travel for p in sweep.front)
    loose = travels[-1] + 1.0  # Every design satisfies it.
    result = epsilon_sweep(sweep.problem, [loose, travels[0]], SETTINGS, store=store)
    assert len(store) >= before  # Bound to the same signature, so nothing was rejected.
    assert sum(s.result.reused for s in result.solves) > 0
    unconstrained, tight = result.solves
    best_wait = min(p.relative_wait + 0.1 * p.shortfall_tonnes for p in sweep.points)
    assert unconstrained.feasible
    assert unconstrained.point.relative_wait + 0.1 * unconstrained.point.shortfall_tonnes <= (
        best_wait + 1e-12
    )
    assert tight.feasible  # The front's least-travel design already meets the cap.
    assert tight.point.relative_travel <= travels[0] + 1e-12
    assert set(result.front) <= set(result.points)


def test_epsilon_figures_use_the_course_style_without_leaking_it(sweep, tmp_path):
    import matplotlib

    from mill_yard.optimization.pareto import epsilon_sweep
    from mill_yard.optimization.plots import STYLE, plot_epsilon_check, plot_epsilon_fleets

    store = sweep.store.copy()
    travels = sorted(p.relative_travel for p in sweep.front)
    result = epsilon_sweep(sweep.problem, [travels[0], travels[-1]], SETTINGS, store=store)
    optima = {
        "alpha": [s.point for s in sweep.solves],
        "coordinate": [s.point for s in result.solves],
    }
    check = (sweep.points, sweep.front, result.front, optima, [travels[0], travels[-1]])
    before = matplotlib.rcParams["font.size"]
    assert before != STYLE["font.size"] or matplotlib.rcParams["axes.grid"] != STYLE["axes.grid"]
    assert plot_epsilon_check(*check, tmp_path / "one.png").exists()
    assert plot_epsilon_fleets({"a": check, "b": check}, tmp_path / "two.png").exists()
    assert matplotlib.rcParams["font.size"] == before
