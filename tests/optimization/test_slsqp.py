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

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/studies/policy_slsqp.py"
BASELINE = (0.30, 0.45, 0.0, 0.25)


def _load_study():
    spec = importlib.util.spec_from_file_location("policy_slsqp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_study = _load_study()
WEIGHT_NAMES, run_slsqp, start_coordinates = (
    _study.WEIGHT_NAMES,
    _study.run_slsqp,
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
def test_scipy_slsqp_uses_the_original_policy_objective(tiny_yard, multi_area_yard, relative):
    pytest.importorskip("scipy.optimize")
    problem = PolicyParameterProblem({"tiny": tiny_yard, "areas": multi_area_yard}, seeds=(3, 5))
    if relative:
        problem = with_relative_objective(
            problem,
            baselines={"tiny": BaselineTotals(5, 20), "areas": BaselineTotals(30, 150)},
        )
    evaluations = []

    class RecordingPool:
        def map(self, jobs):
            evaluations.append(tuple(jobs))
            return [job() for job in jobs]

    row, history = run_slsqp(
        problem, BASELINE, eps=1e-2, maxiter=2, ftol=1e-6, pool=RecordingPool()
    )
    start = start_coordinates(problem, BASELINE)
    returned = tuple(row[f"final_{var.name}"] for var in problem.variables)
    assert row["initial_objective"] == problem.evaluate(start).objective
    assert row["final_objective"] == problem.evaluate(returned).objective
    assert row["objective_evaluations"] == len(history)
    assert row["solver_simulations"] == sum(map(len, evaluations[:-1]))
    assert row["verification_simulations"] == len(evaluations[-1]) == 4
    assert evaluations[-1] == tuple(problem.jobs(returned))
    assert all(
        sum(getattr(job.parameters.weights, name) for name in WEIGHT_NAMES) == pytest.approx(1)
        and all(getattr(job.parameters.weights, name) >= 0 for name in WEIGHT_NAMES)
        for jobs in evaluations
        for job in jobs
    )
    assert row["nonnegativity_violation"] == 0
    assert row["sum_to_one_violation"] == pytest.approx(0)


def test_solver_failure_and_return_at_start_are_preserved(tiny_yard, monkeypatch):
    scipy = pytest.importorskip("scipy.optimize")
    problem = PolicyParameterProblem({"tiny": tiny_yard})

    def minimize(fun, x0, *, method, bounds, options):
        assert method == "SLSQP"
        assert bounds == [(0, 1)] * 3
        assert options == {"eps": 1e-4, "maxiter": 1, "ftol": 1e-7}
        fun(x0)
        return scipy.OptimizeResult(
            x=x0,
            fun=999.0,
            nit=1,
            nfev=1,
            success=False,
            status=9,
            message="Iteration limit reached",
        )

    monkeypatch.setattr(scipy, "minimize", minimize)
    row, _ = run_slsqp(problem, BASELINE, eps=1e-4, maxiter=1, ftol=1e-7)
    assert row["solver_message"] == "Iteration limit reached"
    assert row["solver_status"] == 9
    assert row["solver_success"] is False
    assert row["returned_initial_weights"] is True
    assert row["objective_improved"] is False
    assert row["solver_final_objective"] == 999.0
    assert row["final_objective"] == row["initial_objective"]
    assert row["verification_simulations"] == 1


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
    assert len(history) == sum(int(row["objective_evaluations"]) for row in rows)
    assert all(row["solver_message"] and row["verification_simulations"] == "1" for row in rows)
    meta = json.loads((output / "experiment.json").read_text(encoding="utf-8"))
    assert meta["problem"]["seeds"] == [0]
    assert meta["starts"]["custom"]["truck"] == 0.2
    for plot in ("objective_history.png", "final_objectives.png"):
        assert (output / plot).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
