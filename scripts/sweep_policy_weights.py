"""One-at-a-time sensitivity of a policy optimization problem around a weight vector.

Each trainable weight is set to every trial value while the other trainable
weights keep their relative proportions (fixed weights stay fixed). The reference
is the problem's baseline, or the best design of a saved optimization.json.
Writes CSV rows (one per trial and scenario) and an optional plot of the mean.
"""

import argparse
import csv
import json
import sys
from dataclasses import asdict
from pathlib import Path

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.problem import CachedProblem
from mill_yard.optimization.sweeps import redistribute_weights
from mill_yard.optimization.weight_space import FeatureWeightSpace
from mill_yard.policies.features import FeatureWeights

TRIALS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)


def redistribute(reference: dict, name: str, value: float, trainable, budget) -> dict:
    """Set one trainable weight; rescale the others to keep the trainable budget."""
    weights = redistribute_weights(reference, {name: value}, trainable, budget)
    if weights is None:
        raise ValueError(f"Cannot set {name} to {value} while preserving baseline proportions")
    return weights


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Policy optimization problem YAML")
    parser.add_argument("--result", type=Path, help="optimization.json whose best design to use")
    parser.add_argument("--weights", nargs="+", default=None, help="Trainable weights to sweep")
    parser.add_argument("--output", type=Path, default=Path("runs/optimization/sweep.csv"))
    parser.add_argument("--plot", type=Path, help="Save mean objective against each weight")
    parser.add_argument("--workers", type=int, default=1, help="Processes (0 = one per CPU)")
    args = parser.parse_args()
    config = load_optimization_config(args.config)
    problem = config.problem
    if problem.kind != "policy_parameters" or not isinstance(problem.space, FeatureWeightSpace):
        parser.error("Sweeps require a feature-scored policy problem with a weight space")
    space = problem.space
    reference = asdict(problem.parameters.weights)
    if args.result:
        best = json.loads(args.result.read_text(encoding="utf-8"))["best"]["design"]["weights"]
        reference = dict(best)
    names = args.weights or list(space.trainable_weights)
    if set(names) - set(space.trainable_weights):
        parser.error(f"Only trainable weights can be swept: {space.trainable_weights}")
    trials = []
    for name in names:
        for value in (v * space.trainable_budget for v in TRIALS):
            weights = FeatureWeights(
                **dict(space.fixed_weights),
                **redistribute(
                    reference, name, value, space.trainable_weights, space.trainable_budget
                ),
            )
            trials.append((name, value, weights))
    print(f"Evaluating {len(trials)} weight vectors", file=sys.stderr, flush=True)
    # One batch: every trial's simulations share the worker pool.
    with RunPool(args.workers) as pool:
        evaluations = CachedProblem(problem, pool=pool).evaluate_many(
            [space.to_unit_coordinates(weights) for _, _, weights in trials]
        )
    rows, means = [], {}
    for (name, value, weights), evaluation in zip(trials, evaluations, strict=True):
        means.setdefault(name, []).append((value, evaluation.objective))
        for scenario_id, score in evaluation.details["scenarios"].items():
            rows.append(
                {
                    "swept": name,
                    "value": value,
                    **asdict(weights),
                    "scenario": scenario_id,
                    **score,
                }
            )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {args.output}", file=sys.stderr)
    if args.plot:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt

        figure, axes = plt.subplots(layout="constrained")
        for name, points in means.items():
            axes.plot(*zip(*points, strict=True), marker="o", label=name)
            axes.axvline(
                reference[name], color=axes.lines[-1].get_color(), alpha=0.3, linestyle=":"
            )
        axes.set(xlabel="Swept weight value", ylabel="Mean objective (lower is better)")
        axes.grid(True, alpha=0.3)
        axes.legend()
        args.plot.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(args.plot, dpi=150)
        plt.close(figure)
        print(f"Saved {args.plot}", file=sys.stderr)


if __name__ == "__main__":
    main()
