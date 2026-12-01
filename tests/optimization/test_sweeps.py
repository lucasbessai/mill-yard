import csv
from pathlib import Path

import pytest

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.objective import ObjectiveParameters
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.sweeps import (
    evaluate_sweeps,
    layout_sweeps,
    policy_sweeps,
    redistribute_weights,
    save_sweep,
)


def test_policy_weights_redistribute_in_one_and_two_dimensions(tiny_yard):
    problem = PolicyParameterProblem({"tiny": tiny_yard})
    _, _, design = policy_sweeps(problem, ("truck", "mill"))
    for selected, ratio in [({"truck": 0.6}, 0.4 / 0.2), ({"truck": 0.2, "mill": 0.3}, 0.15 / 0.2)]:
        vector, weights = design(selected)
        assert weights["bay_release"] == 0
        assert all(weight >= 0 for weight in weights.values())
        assert sum(weights.values()) == pytest.approx(1)
        assert all(weights[name] == value for name, value in selected.items())
        numerator = "inventory" if "mill" in selected else "mill"
        assert weights[numerator] / weights["cost"] == pytest.approx(ratio)
        assert vars(problem.policy_parameters(vector).weights) == pytest.approx(weights)
    assert design({"truck": 0.5, "mill": 0.5})[0] is not None
    assert design({"truck": 0.5, "mill": 0.51})[0] is None


def test_zero_remainder_baseline_weights():
    baseline = {"a": 0.5, "b": 0.5, "c": 0.0, "d": 0.0}
    trainable = tuple(baseline)
    assert redistribute_weights(baseline, {"a": 0.3, "b": 0.2}, trainable, 1) is None
    assert redistribute_weights(baseline, {"a": 0.3, "b": 0.7}, trainable, 1) == {
        "a": 0.3,
        "b": 0.7,
        "c": 0.0,
        "d": 0.0,
    }


def test_policy_sweep_scores_and_saves_grids(tmp_path, tiny_yard, multi_area_yard):
    problem = PolicyParameterProblem(
        {"tiny": tiny_yard, "areas": multi_area_yard},
        seeds=(3, 5),
        objective=ObjectiveParameters(wait_weight=4, distance_weight=2, shortfall_weight=1),
    )
    axes, pair, design = policy_sweeps(problem, ("truck", "mill"))
    slices = list(evaluate_sweeps(problem, axes, pair, 3, 3, design, workers=1))
    assert [len(rows) for _, _, rows in slices] == [3, 3, 3, 3, 9]
    for slice_axes, values, rows in slices:
        save_sweep(tmp_path, slice_axes, values, rows)

    assert len(list(tmp_path.glob("*.png"))) == 5
    assert len(list(tmp_path.glob("*.csv"))) == 5
    assert (tmp_path / "truck__mill.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with (tmp_path / "truck__mill.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert sum(row["feasible"] == "False" for row in rows) == 3
    assert rows[-1]["objective"] == ""
    assert rows[-1]["simulations"] == "0"
    row = rows[4]
    expected = problem.evaluate(design({"truck": 0.5, "mill": 0.5})[0]).objective
    assert row["simulations"] == "4"
    assert float(row["objective"]) == pytest.approx(expected)
    terms = [
        float(row[name]) for name in ("truck_wait_minutes", "travel_metres", "shortfall_tonnes")
    ]
    references = (
        problem.objective.reference_wait,
        problem.objective.reference_distance,
        problem.objective.reference_shortfall,
    )
    assert float(row["objective"]) == pytest.approx(
        sum(
            weight * value / reference
            for weight, value, reference in zip((4, 2, 1), terms, references, strict=True)
        )
        / 7
    )


def test_layout_sweep_preserves_bounds_baseline_and_skips_spacing_failures():
    config = (
        Path(__file__).resolve().parents[2]
        / "configs/optimization/layout/3areas_quebec__070trucks__3piles.yaml"
    )
    problem = load_optimization_config(config).problem
    axes, pair, design = layout_sweeps(problem, "tl_east")
    assert len(axes) == 6
    vector, coordinates = design({pair[0]: axes[pair[0]].lower, pair[1]: axes[pair[1]].upper})
    for value, variable in zip(vector, problem.variables, strict=True):
        assert variable.lower <= value <= variable.upper
        if variable.name not in pair:
            assert coordinates[variable.name] == variable.baseline
    # Put the swept pile on its neighbour. The optimizer rejects it before dispatch.
    other = problem.describe(problem.baseline)["locations"]["pile.tl_west"]
    selected = dict(zip(pair, (other["x"], other["y"]), strict=True))
    trial = design(selected)
    assert problem.jobs(trial[0]) == []
    slices = evaluate_sweeps(problem, axes, pair, 2, 2, lambda _: trial, workers=1)
    _, _, rows = next(slices)
    slices.close()
    assert all(not row["feasible"] and row["simulations"] == 0 for row in rows)
    assert all(row["objective"] is None for row in rows)
