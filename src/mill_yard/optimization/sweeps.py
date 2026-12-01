"""Objective landscape slices through a fixed policy or layout baseline."""

import csv
from collections.abc import Callable
from dataclasses import asdict, dataclass
from itertools import product
from math import isfinite
from statistics import fmean

import numpy as np

from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.problem import CachedProblem

COMPONENTS = ("truck_wait_minutes", "travel_metres", "shortfall_tonnes")


def redistribute_weights(reference, selected, trainable, budget):
    """Fill the remaining budget in baseline proportions, or mask the grid point.

    When all unswept baseline weights are zero, their ratio is undefined. Only
    a point that uses the entire budget can preserve those weights at zero.
    """
    remaining = budget - sum(selected.values())
    if remaining < -1e-12 or any(value < 0 or value > budget for value in selected.values()):
        return None
    remaining = max(0.0, remaining)
    others = {name: reference[name] for name in trainable if name not in selected}
    total = sum(others.values())
    if total == 0 and remaining > 1e-12:
        return None
    return selected | {
        name: (value / total) * remaining if total else 0.0 for name, value in others.items()
    }


@dataclass(frozen=True)
class SweepAxis:
    name: str
    lower: float
    upper: float
    baseline: float
    unit: str

    @property
    def label(self):
        return f"{self.name} ({self.unit})"


def policy_sweeps(problem, pair):
    space = problem.space
    reference = asdict(problem.parameters.weights)
    trainable = space.trainable_weights
    budget = space.trainable_budget
    axes = {name: SweepAxis(name, 0.0, budget, reference[name], "unitless") for name in trainable}
    if pair[0] == pair[1] or set(pair) - axes.keys():
        raise ValueError(f"Choose two different trainable weights from {', '.join(axes)}")

    def design(selected):
        weights = redistribute_weights(reference, selected, trainable, budget)
        vector = (
            None if weights is None else space.to_unit_coordinates(space.build_weights(weights))
        )
        fields = dict.fromkeys(trainable) | dict(space.fixed_weights) | (weights or selected)
        return vector, fields

    return axes, pair, design


def layout_sweeps(problem, pile):
    variables = {var.name: var for var in problem.variables}
    axes = {
        name: SweepAxis(name, var.lower, var.upper, var.baseline, "m")
        for name, var in variables.items()
        if name.startswith("pile.")
    }
    pair = (f"pile.{pile}.x", f"pile.{pile}.y")
    if set(pair) - axes.keys():
        choices = ", ".join(asset.id for asset in problem.assets if asset.kind == "pile")
        raise ValueError(f"Choose a movable pile from {choices}")
    baseline = {name: var.baseline for name, var in variables.items()}

    def design(selected):
        coordinates = baseline | selected
        return tuple(coordinates.values()), coordinates

    return axes, pair, design


def evaluate_sweeps(
    problem,
    axes: dict[str, SweepAxis],
    pair: tuple[str, str],
    points_1d: int,
    points_2d: int,
    design: Callable,
    workers: int,
):
    """Batch all slices through one cache and yield each grid with its result rows.

    The design builder returns the optimization vector and any extra CSV fields.
    A vector of None masks a point before it is submitted to the evaluator.
    """
    if min(points_1d, points_2d) < 2:
        raise ValueError("Sweep resolutions must be at least 2")
    with RunPool(workers) as pool:
        evaluator = CachedProblem(problem, pool=pool)
        slices = [((name,), points_1d) for name in axes] + [(pair, points_2d)]
        for names, count in slices:
            selected_axes = tuple(axes[name] for name in names)
            values = tuple(np.linspace(axis.lower, axis.upper, count) for axis in selected_axes)
            trials = [
                design(dict(zip(names, point, strict=True)))
                for point in product(*(grid.tolist() for grid in values))
            ]
            evaluated = iter(evaluator.evaluate_many([x for x, _ in trials if x is not None]))
            rows = []
            for vector, fields in trials:
                result = next(evaluated) if vector is not None else None
                feasible = result is not None and result.feasible and isfinite(result.objective)
                details = result.details if feasible else {}
                scenario_scores = details.get("scenarios")
                if scenario_scores:
                    details = {
                        name: fmean(score[name] for score in scenario_scores.values())
                        for name in COMPONENTS
                    }
                rows.append(
                    {
                        **fields,
                        "feasible": feasible,
                        "objective": result.objective if feasible else None,
                        "simulations": result.simulations if result is not None else 0,
                        **{name: details.get(name) for name in COMPONENTS},
                    }
                )
            yield selected_axes, values, rows


def save_sweep(output, axes, values, rows):
    """Write one CSV/PNG pair. Missing objective values break lines and mask cells."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    output.mkdir(parents=True, exist_ok=True)
    stem = "__".join(axis.name for axis in axes)
    with (output / f"{stem}.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    objective = np.array([row["objective"] for row in rows], dtype=float)
    label = "Mean normalized, weighted objective"
    figure, ax = plt.subplots(layout="constrained")
    try:
        ax.set_xlabel(axes[0].label)
        if len(axes) == 1:
            ax.plot(values[0], objective, marker=".", linewidth=1)
            ax.axvline(axes[0].baseline, color="0.45", linestyle=":", label="Baseline")
            ax.set(ylabel=label, xlim=(values[0][0], values[0][-1]))
            ax.grid(alpha=0.25)
            ax.legend()
        else:
            x, y = values
            z = np.ma.masked_invalid(objective.reshape(len(x), len(y)).T)
            ax.set_facecolor("0.9")
            ax.set(ylabel=axes[1].label, xlim=(x[0], x[-1]), ylim=(y[0], y[-1]))
            image = ax.pcolormesh(x, y, z, shading="nearest")
            if z.count():
                figure.colorbar(image, ax=ax, label=label)
                if z.min() < z.max():
                    levels = np.linspace(z.min(), z.max(), 7)[1:-1]
                    ax.contour(
                        x, y, z, levels=levels, colors="white", linewidths=0.6, corner_mask=False
                    )
            ax.scatter(
                axes[0].baseline, axes[1].baseline, marker="+", color="black", label="Baseline"
            )
            ax.legend()
        if not np.isfinite(objective).any():
            ax.text(0.5, 0.5, "No feasible samples", transform=ax.transAxes, ha="center")
        figure.savefig(output / f"{stem}.png", dpi=150)
    finally:
        plt.close(figure)
