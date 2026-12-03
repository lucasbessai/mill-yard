"""Solvers and the evaluation cache on an analytic problem (no simulations)."""

import logging
from dataclasses import replace
from importlib.util import find_spec

import numpy as np
import pytest

from mill_yard.optimization.problem import (
    BudgetExhausted,
    CachedProblem,
    DesignVariable,
    Evaluation,
    constraint_barriers,
    from_unit,
    to_unit,
)
from mill_yard.optimization.solve import SlsqpSettings, SolverSettings, require_method, solve

# OMADS and SciPy come from the optional "optimization" extra.
PACKAGES = {"omads": "OMADS", "de": "scipy", "slsqp": "scipy", "coordinate": None}


def needs(method):
    """Skip a test whose solver's optional dependency is not installed."""
    if PACKAGES[method]:
        pytest.importorskip(PACKAGES[method])


class Bowl:
    """Minimum at (3, 40); the optional constraint a <= 2 moves it to (2, 40)."""

    kind = "bowl"

    def __init__(self, constrained=False):
        self.constrained = constrained
        self.evaluated = []

    variables = (DesignVariable("a", -10, 10, -8.0), DesignVariable("b", 0, 100, 90.0))

    @property
    def constraint_count(self):
        return int(self.constrained)

    def evaluate(self, x):
        self.evaluated.append(x)
        value = (x[0] - 3) ** 2 + ((x[1] - 40) / 10) ** 2
        return Evaluation(value, (x[0] - 2,) if self.constrained else (), simulations=1)

    def describe(self, x):
        return {"a": x[0], "b": x[1]}

    def metadata(self):
        return {"kind": self.kind}


def test_cache_counts_unique_points_and_enforces_bounds_and_budget():
    problem = Bowl()
    cached = CachedProblem(problem, budget=2)
    cached((0.0, 0.0))
    cached((0.0, 0.0))
    assert (cached.evaluations, cached.cache_hits, len(problem.evaluated)) == (1, 1, 1)
    with pytest.raises(ValueError, match="outside its bounds"):
        cached((11.0, 0.0))
    cached((1.0, 0.0))
    with pytest.raises(BudgetExhausted):
        cached((2.0, 0.0))
    assert cached.blackbox((0.0, 0.0)) == [9 + 16, [0.0]]


def test_infeasible_points_rank_by_violation_before_objective():
    assert Evaluation(0.0, (1.0,)).rank > Evaluation(100.0, (-1.0,)).rank
    assert Evaluation(float("inf"), (2.0,)).rank > Evaluation(float("inf"), (1.0,)).rank


def test_unit_mapping_round_trips_and_clips():
    variables = Bowl.variables
    assert from_unit(variables, to_unit(variables, (-8.0, 90.0))) == pytest.approx((-8.0, 90.0))
    assert from_unit(variables, (1.0 + 1e-15, -1e-15)) == (10.0, 0.0)


@pytest.mark.parametrize(
    ("method", "constrained", "expected"),
    [
        ("coordinate", False, (3, 40)),
        ("coordinate", True, (2, 40)),
        ("omads", False, (3, 40)),
        ("omads", True, (2, 40)),
        ("de", False, (3, 40)),
        ("slsqp", False, (3, 40)),
        ("slsqp", True, (2, 40)),
    ],
)
def test_each_method_finds_the_analytic_optimum(method, constrained, expected):
    needs(method)
    # A finer SLSQP step: forward differences are biased by about eps * f'' / 2.
    settings = SolverSettings(method=method, budget=400, seed=1, slsqp=SlsqpSettings(eps=1e-3))
    result = solve(Bowl(constrained), settings)
    assert result.best.feasible
    assert result.best_x == pytest.approx(expected, abs=0.3)
    assert result.evaluations <= 400
    assert result.history[0].x == result.baseline_x == (-8.0, 90.0)
    assert result.improvement_percent > 99


def test_opportunistic_and_full_mads_variants_run():
    needs("omads")
    defaults = SolverSettings()
    for settings in (
        SolverSettings(
            method="coordinate", coordinate=replace(defaults.coordinate, poll="opportunistic")
        ),
        SolverSettings(method="omads", omads=replace(defaults.omads, full_mads=True)),
    ):
        result = solve(Bowl(), replace(settings, budget=300))
        assert result.best_x == pytest.approx((3, 40), abs=0.3)
        assert result.termination_reason == "mesh_tolerance"


@pytest.mark.parametrize("method", ["coordinate", "omads", "de", "slsqp"])
def test_budget_is_never_exceeded(method):
    needs(method)
    problem = Bowl()
    result = solve(problem, SolverSettings(method=method, budget=7))
    assert result.evaluations == len(problem.evaluated) <= 7
    assert result.termination_reason == "evaluation_budget"


class Walled(Bowl):
    """Past a = 2 a design is not simulated: infinite objective, violated constraint."""

    def __init__(self):
        super().__init__(constrained=True)

    def evaluate(self, x):
        evaluation = super().evaluate(x)
        if x[0] > 2:
            return replace(evaluation, objective=float("inf"), simulations=0)
        return evaluation


def test_slsqp_steers_back_from_designs_that_are_not_simulated():
    needs("slsqp")
    result = solve(Walled(), SolverSettings(method="slsqp", budget=400))
    assert result.best.feasible
    assert result.best_x == pytest.approx((2, 40), abs=0.3)
    assert result.termination_reason in ("converged", "iteration_limit")


def test_slsqp_settings_are_validated():
    for kwargs, message in (
        ({"maxiter": 0}, "maxiter"),
        ({"ftol": 0}, "ftol"),
        ({"eps": 0.9}, "eps"),
    ):
        with pytest.raises(ValueError, match=message):
            SlsqpSettings(**kwargs)


def test_de_rejects_constraints_before_simulating():
    problem = Bowl(constrained=True)
    with pytest.raises(ValueError, match="unconstrained"):
        solve(problem, SolverSettings(method="de"))
    assert problem.evaluated == []


def test_omads_restores_global_logging_and_rng_state():
    needs("omads")
    handlers = list(logging.getLogger().handlers)
    np.random.seed(5)  # noqa: NPY002
    expected = np.random.random()  # noqa: NPY002
    np.random.seed(5)  # noqa: NPY002
    solve(Bowl(), SolverSettings(method="omads", budget=20))
    assert np.random.random() == expected  # noqa: NPY002
    assert logging.getLogger().handlers == handlers


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"method": "simplex"}, "method"),
        ({"budget": 0}, "budget"),
        ({"method": "omads", "budget": None}, "finite budget"),
        ({"seed": -1}, "seed"),
    ],
)
def test_invalid_solver_settings_are_rejected(kwargs, message):
    with pytest.raises(ValueError, match=message):
        SolverSettings(**kwargs)


@pytest.mark.parametrize("method", ["omads", "de", "slsqp"])
def test_missing_optional_solver_has_an_actionable_error(method, monkeypatch):
    monkeypatch.setattr(
        "mill_yard.optimization.solve.find_spec",
        lambda name: None if name == PACKAGES[method] else find_spec(name),
    )
    problem = Bowl()
    with pytest.raises(ImportError, match="uv sync --extra optimization"):
        solve(problem, SolverSettings(method=method))
    assert problem.evaluated == []
    assert require_method("coordinate").run


def test_omads_poll_reports_mesh_convergence_from_its_final_stop_code():
    needs("omads")
    result = solve(Bowl(), SolverSettings(method="omads", budget=400))
    assert result.evaluations < 400
    assert result.termination_reason == "mesh_tolerance"


class Relaxable(Bowl):
    """The constrained bowl with its constraint declared relaxable."""

    constraint_barriers = ("PB",)

    def __init__(self):
        super().__init__(constrained=True)


@pytest.mark.parametrize("problem", [Bowl(constrained=True), Relaxable()])
def test_omads_receives_each_constraints_barrier(problem, monkeypatch):
    needs("omads")
    import OMADS

    seen = []
    original = OMADS.poll.main

    def spy(data, *args):
        seen.append(list(data["param"]["constraints_type"]))  # OMADS converts it in place.
        return original(data, *args)

    monkeypatch.setattr(OMADS.poll, "main", spy)
    result = solve(problem, SolverSettings(method="omads", budget=300))
    assert seen == [list(constraint_barriers(problem))]
    assert result.best_x == pytest.approx((2, 40), abs=0.3)


def test_constraint_barriers_default_to_extreme_and_are_validated():
    assert constraint_barriers(Bowl(constrained=True)) == ("EB",)
    assert constraint_barriers(Relaxable()) == ("PB",)
    bad = Relaxable()
    bad.constraint_barriers = ("XB",)
    with pytest.raises(ValueError, match="EB or PB"):
        constraint_barriers(bad)
