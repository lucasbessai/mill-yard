"""The SLSQP policy study (scripts/studies/policy_slsqp.py), loaded from its file."""

import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from mill_yard.evaluations.objective import BaselineTotals
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import with_relative_objective
from mill_yard.optimization.solve import SlsqpSettings

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/studies/policy_slsqp.py"
BASELINE = (0.30, 0.45, 0.0, 0.25)


def _load_study():
    spec = importlib.util.spec_from_file_location("policy_slsqp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_study = _load_study()
WEIGHT_NAMES, run_start, start_coordinates = (
    _study.WEIGHT_NAMES,
    _study.run_start,
    _study.start_coordinates,
)


@pytest.mark.parametrize(
    "weights",
    [
        (0.30, 0.45, 0.05, 0.25),
        (-0.10, 0.50, 0.10, 0.50),
        (0.30, 0.45, float("nan"), 0.25),
        (0.30, 0.45, 0.25),
    ],
)
def test_slsqp_rejects_infeasible_starts(tiny_yard, weights):
    problem = PolicyParameterProblem({"tiny": tiny_yard})
    with pytest.raises(ValueError, match=r"Feature weights|four initial policy weights"):
        start_coordinates(problem, weights)


@pytest.mark.parametrize("relative", [False, True], ids=["weighted", "fifo-relative"])
def test_study_solves_from_named_weights_with_the_general_method(
    tiny_yard, multi_area_yard, relative
):
    pytest.importorskip("scipy.optimize")
    problem = PolicyParameterProblem({"tiny": tiny_yard, "areas": multi_area_yard}, seeds=(3, 5))
    if relative:
        problem = with_relative_objective(
            problem,
            baselines={"tiny": BaselineTotals(5, 20), "areas": BaselineTotals(30, 150)},
        )
    start_weights = (0.2, 0.5, 0.1, 0.2)  # Not the baseline: solved through RestrictedProblem.
    row, history = run_start(problem, start_weights, SlsqpSettings(maxiter=2, eps=1e-2))
    start = start_coordinates(problem, start_weights)
    final = tuple(row[f"final_{v.name}"] for v in problem.variables)
    assert row["initial_objective"] == problem.evaluate(start).objective
    assert row["final_objective"] == problem.evaluate(final).objective
    assert row["final_objective"] <= row["initial_objective"]
    assert [row[f"initial_{name}"] for name in WEIGHT_NAMES] == pytest.approx(start_weights)
    assert sum(row[f"final_{name}"] for name in WEIGHT_NAMES) == pytest.approx(1)
    assert min(row[f"final_{name}"] for name in WEIGHT_NAMES) >= 0
    assert len(history) == row["evaluations"]
    assert history[0]["objective"] == row["initial_objective"]


def test_slsqp_cli_records_runs_and_plots(tmp_path):
    pytest.importorskip("scipy.optimize")
    config = ROOT / "configs/optimization/policy/1area_shared__015trucks_2loaders__4weights.yaml"
    output = tmp_path / "experiment"
    subprocess.run(
        [
            sys.executable,
            "scripts/studies/policy_slsqp.py",
            "--config",
            str(config),
            "--start",
            "custom=0.2,0.5,0.1,0.2",
            "--maxiter",
            "1",
            "--workers",
            "1",
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    with (output / "results.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    with (output / "history.csv").open(newline="", encoding="utf-8") as stream:
        history = list(csv.DictReader(stream))
    assert [(row["start"], float(row["eps"])) for row in rows] == [
        ("baseline", 1e-4),
        ("baseline", 1e-2),
        ("custom", 1e-4),
        ("custom", 1e-2),
    ]
    assert len(history) == sum(int(row["evaluations"]) for row in rows)
    assert all(row["termination_reason"] and row["message"] for row in rows)
    meta = json.loads((output / "experiment.json").read_text(encoding="utf-8"))
    assert meta["problem"]["seeds"] == [0]
    assert meta["starts"]["custom"]["truck"] == 0.2
    for plot in ("objective_history.png", "final_objectives.png"):
        assert (output / plot).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
