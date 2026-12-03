"""Optimization problem YAML: bundled files load, mistakes are rejected."""

from pathlib import Path

import pytest

from mill_yard.config.optimization import load_optimization_config
from mill_yard.policies.fifo import FifoParameters

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = (
    ROOT / "configs/experiments/validation/1area_multi_mill__004trucks_mixed_stock_120min.yaml"
)


@pytest.mark.parametrize(
    "path",
    sorted(
        p
        for group in ("policy", "layout", "joint")
        for p in (ROOT / "configs/optimization" / group).glob("*.yaml")
    ),
    ids=lambda p: p.stem,
)
def test_bundled_problems_load(path):
    config = load_optimization_config(path)
    assert config.problem.variables
    assert config.source.kind in (
        "policy_optimization",
        "layout_optimization",
        "joint_optimization",
    )


def test_layout_config_reads_policy_settings_and_bounds():
    config = load_optimization_config(
        ROOT / "configs/optimization/layout/3areas_central__042trucks__4piles.yaml"
    )
    problem = config.problem
    assert isinstance(problem.policy_parameters, FifoParameters)
    assert problem.objective.distance_weight == 0
    assert problem.variables[0].lower == -1000
    assert problem.horizon == 480
    assert problem.configuration_sources[0].kind == "experiment"
    assert (config.solver.method, config.solver.budget) == ("coordinate", 100)


def write(tmp_path, text):
    path = tmp_path / "problem.yaml"
    path.write_text(text.replace("EXPERIMENT", EXPERIMENT.as_posix()), encoding="utf-8")
    return path


LAYOUT = """kind: layout_optimization
schema_version: 1
experiment: EXPERIMENT
assets: [{kind: pile, id: pile-1}]
bounds: {x: [-50, 250], y: [-50, 100]}
"""


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (LAYOUT + "typo: 1\n", "unknown fields: typo"),
        (LAYOUT + "solver: {method: omads, omads: {psize: 1}}\n", "psize"),
        (LAYOUT + "solver: {method: lbfgs}\n", "method"),
        (LAYOUT + "solver: {method: slsqp, slsqp: {eps: 2}}\n", "eps"),
        (LAYOUT + "solver: {method: slsqp, slsqp: {step: 0.1}}\n", "step"),
        (LAYOUT.replace("layout_optimization", "yard"), "kind must be"),
        (LAYOUT + "policy: random\npolicy_config: x.yaml\n", "does not take"),
        (LAYOUT.replace("id: pile-1}", "id: pile-1, z: [0, 1]}"), "optional x/y"),
    ],
)
def test_invalid_problem_files_are_rejected(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_optimization_config(write(tmp_path, text))


def test_slsqp_solver_block_is_read(tmp_path):
    text = LAYOUT + "solver: {method: slsqp, budget: null, slsqp: {maxiter: 5, eps: 0.05}}\n"
    solver = load_optimization_config(write(tmp_path, text)).solver
    assert (solver.method, solver.budget) == ("slsqp", None)
    assert (solver.slsqp.maxiter, solver.slsqp.eps, solver.slsqp.ftol) == (5, 0.05, 1e-6)


def test_per_asset_bounds_override_the_default(tmp_path):
    path = write(tmp_path, LAYOUT.replace("id: pile-1}", "id: pile-1, x: [90, 110]}"))
    variables = load_optimization_config(path).problem.variables
    assert (variables[0].lower, variables[0].upper, variables[1].lower) == (90, 110, -50)


def test_relative_objective_uses_explicit_or_computed_baselines(tmp_path):
    explicit = LAYOUT + (
        "objective: {mode: relative, alpha: 0.3, shortfall_price: 2,\n"
        "  baselines: {scenario: {truck_wait_minutes: 50, travel_metres: 900}}}\n"
    )
    objective = load_optimization_config(write(tmp_path, explicit)).problem.objective
    assert (objective.alpha, objective.shortfall_price) == (0.3, 2)
    assert objective.baselines["scenario"].travel_metres == 900

    computed = LAYOUT + "objective: {mode: relative, alpha: 0.6}\n"
    problem = load_optimization_config(write(tmp_path, computed)).problem
    baseline = problem.objective.baselines["scenario"]
    assert problem.objective.baseline_policy == "fifo"
    evaluation = problem.evaluate(tuple(v.baseline for v in problem.variables))
    assert evaluation.details["travel_metres"] == baseline.travel_metres


@pytest.mark.parametrize(
    ("objective", "message"),
    [
        ("{mode: pareto}", "weighted or relative"),
        ("{mode: relative, reference_wait: 5}", "unknown relative objective fields"),
        (
            "{mode: relative, baselines: {other: {truck_wait_minutes: 1, travel_metres: 1}}}",
            "Missing",
        ),
    ],
)
def test_invalid_relative_objectives_are_rejected(tmp_path, objective, message):
    with pytest.raises(ValueError, match=message):
        load_optimization_config(write(tmp_path, LAYOUT + f"objective: {objective}\n"))


TRAFFIC = ROOT / "configs/experiments/traffic"
MULTI_DAY = """kind: layout_optimization
schema_version: 1
experiments:
  - TRAFFIC/1area_shared__003trucks_1loader_180min.yaml
  - TRAFFIC/1area_shared__015trucks_1loader_180min.yaml
assets: [{kind: pile, id: pile, x: [60, 140], y: [-20, 40]}]
"""


def write_days(tmp_path, text):
    path = tmp_path / "problem.yaml"
    path.write_text(text.replace("TRAFFIC", TRAFFIC.as_posix()), encoding="utf-8")
    return path


def test_layout_experiments_become_days_named_by_file_stem(tmp_path):
    text = MULTI_DAY + "objective: {mode: relative, alpha: 0.5}\n"
    problem = load_optimization_config(write_days(tmp_path, text)).problem
    ids = ["1area_shared__003trucks_1loader_180min", "1area_shared__015trucks_1loader_180min"]
    assert [day.id for day in problem.layout_scenarios] == ids
    assert [len(day.schedule.arrivals) for day in problem.layout_scenarios] == [3, 15]
    assert set(problem.objective.baselines) == set(ids)
    assert len(problem.jobs(problem.baseline)) == 2
    assert [s["kind"] for s in problem.metadata()["configuration_sources"]].count("experiment") == 2


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            MULTI_DAY + "experiment: TRAFFIC/1area_shared__003trucks_1loader_180min.yaml\n",
            "exactly one",
        ),
        (MULTI_DAY.replace("experiments:", "unused:"), "exactly one"),
        (
            MULTI_DAY.replace("015trucks_1loader_180min.yaml", "003trucks_2loaders_180min.yaml"),
            "share yard and initial conditions",
        ),
        (
            MULTI_DAY.replace("015trucks_1loader", "003trucks_1loader"),
            "must be unique",
        ),
    ],
)
def test_invalid_layout_days_are_rejected(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_optimization_config(write_days(tmp_path, text))
