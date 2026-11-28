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
