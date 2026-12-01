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
    "path", sorted((ROOT / "configs/optimization").glob("*/*.yaml")), ids=lambda p: p.stem
)
def test_bundled_problems_load(path):
    config = load_optimization_config(path)
    assert config.problem.variables
    assert config.source.kind in ("policy_optimization", "layout_optimization")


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
        (LAYOUT + "experiments: [EXPERIMENT]\n", "Choose exactly one"),
        (LAYOUT.replace("experiment: EXPERIMENT", "experiments: []"), "nonempty list"),
        (
            LAYOUT.replace("experiment: EXPERIMENT", "experiments: [EXPERIMENT, EXPERIMENT]"),
            "names must be unique",
        ),
        (LAYOUT + "typo: 1\n", "unknown fields: typo"),
        (LAYOUT + "solver: {method: omads, omads: {psize: 1}}\n", "psize"),
        (LAYOUT + "solver: {method: lbfgs}\n", "method"),
        (LAYOUT.replace("layout_optimization", "yard"), "kind must be"),
        (LAYOUT + "policy: random\npolicy_config: x.yaml\n", "does not take"),
        (LAYOUT.replace("id: pile-1}", "id: pile-1, z: [0, 1]}"), "optional x/y"),
    ],
)
def test_invalid_problem_files_are_rejected(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_optimization_config(write(tmp_path, text))


def test_per_asset_bounds_override_the_default(tmp_path):
    path = write(tmp_path, LAYOUT.replace("id: pile-1}", "id: pile-1, x: [90, 110]}"))
    variables = load_optimization_config(path).problem.variables
    assert (variables[0].lower, variables[0].upper, variables[1].lower) == (90, 110, -50)


def test_quebec_layout_and_policy_use_consistent_experiments():
    optimization = ROOT / "configs/optimization"
    layout = load_optimization_config(
        optimization / "layout/3areas_quebec__070trucks__3piles.yaml"
    ).problem
    policy_config = load_optimization_config(
        optimization / "policy/3areas_quebec__reference3days__4weights.yaml"
    )
    policy = policy_config.problem

    scenarios = layout.scenarios(layout.baseline)
    assert [len(s.arrivals) for s in scenarios] == [70, 68, 73]
    assert [len(s.arrivals) for s in policy.scenarios.values()] == [70, 68, 73, 22, 133]
    assert [s.horizon for s in policy.scenarios.values()] == [840, 840, 840, 240, 840]
    for scenario in scenarios:
        name = Path(scenario.configuration_sources[0].path).stem
        assert scenario == policy.scenarios[name]
    for kind in ("yard", "initial_conditions"):
        assert (
            len(
                {
                    source
                    for scenario in policy.scenarios.values()
                    for source in scenario.configuration_sources
                    if source.kind == kind
                }
            )
            == 1
        )
    assert layout.policy == policy.policy == "feature-scored"
    assert layout.policy_parameters == policy.parameters
    assert layout.objective == policy.objective
    assert policy_config.solver.method == "omads"
    assert tuple(policy.space.trainable_weights) == ("truck", "mill", "inventory", "cost")
    jobs = policy.jobs(tuple(var.baseline for var in policy.variables))
    assert len(jobs) == 5
    assert all(job.parameters == jobs[0].parameters for job in jobs)


def test_layout_experiments_must_share_yard_and_initial_conditions(tmp_path):
    different_yard = next((ROOT / "configs/experiments/log_yard").glob("*070trucks*"))
    text = LAYOUT.replace("experiment: EXPERIMENT", "experiments: [EXPERIMENT, OTHER]")
    path = write(tmp_path, text.replace("OTHER", different_yard.as_posix()))
    with pytest.raises(ValueError, match="must share yard and initial conditions"):
        load_optimization_config(path)
