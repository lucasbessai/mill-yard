"""Run baseline or multi-start SLSQP experiments for the feature-scored policy.

Each start and finite-difference step is one solve with the general ``slsqp``
method (``mill_yard.optimization.slsqp``) through ``solve``. Starts other than
the baseline are given as named weights and become the solve's baseline through
``RestrictedProblem``. The weight space's stick-breaking coordinates already span
[0, 1], so ``--steps`` are absolute steps in those coordinates.

    uv run --extra optimization python scripts/studies/policy_slsqp.py --baseline-only
    uv run --extra optimization python scripts/studies/policy_slsqp.py
"""

import argparse
import csv
import json
import sys
from dataclasses import asdict
from pathlib import Path

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import resolve_workers
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.solve import SlsqpSettings, SolverSettings, solve
from mill_yard.optimization.weight_space import FeatureWeightSpace

WEIGHT_NAMES = ("truck", "mill", "inventory", "cost")


def start_coordinates(problem, initial_weights):
    """Validate named-policy weight order and encode a feasible starting point."""
    if (
        not isinstance(problem, PolicyParameterProblem)
        or not isinstance(problem.space, FeatureWeightSpace)
        or set(problem.space.trainable_weights) != set(WEIGHT_NAMES)
        or problem.space.fixed_weights != {"bay_release": 0.0}
    ):
        raise ValueError("SLSQP requires the four-weight feature-scored policy problem")
    initial_weights = tuple(initial_weights)
    if len(initial_weights) != len(WEIGHT_NAMES):
        raise ValueError("Provide four initial policy weights")
    values = dict(zip(WEIGHT_NAMES, initial_weights, strict=True))
    return problem.space.to_unit_coordinates(problem.space.build_weights(values))


def run_start(problem, initial_weights, slsqp: SlsqpSettings, workers=1):
    """Solve from one named start; return a summary row and the evaluation history."""
    start = start_coordinates(problem, initial_weights)
    baseline = tuple(v.baseline for v in problem.variables)
    wrapped = (
        problem
        if start == baseline
        else RestrictedProblem(problem, tuple(range(len(start))), start)
    )
    result = solve(
        wrapped, SolverSettings(method="slsqp", budget=None, workers=workers, slsqp=slsqp)
    )
    best = wrapped.full_design(result.best_x) if wrapped is not problem else result.best_x
    initial = problem.describe(start)["weights"]
    final = problem.describe(best)["weights"]
    before, after = result.baseline.objective, result.best.objective
    row = {
        **asdict(slsqp),
        **{f"initial_{name}": initial[name] for name in WEIGHT_NAMES},
        **{f"final_{name}": final[name] for name in WEIGHT_NAMES},
        **{f"final_{v.name}": value for v, value in zip(problem.variables, best, strict=True)},
        "initial_objective": before,
        "final_objective": after,
        "objective_decrease": before - after,
        "objective_improved": after < before,
        "iterations": result.iterations,
        "evaluations": result.evaluations,
        "simulations": result.simulations,
        "seconds": result.runtime_seconds,
        "termination_reason": result.termination_reason,
        "message": result.message,
    }
    history = [
        {"evaluation": p.evaluation, "objective": p.objective, "best_objective": p.best_objective}
        for p in result.history
    ]
    return row, history


POLICY_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "configs/optimization/policy/3areas_quebec__training4days__4weights.yaml"
)
DEFAULT_STARTS = {
    "truck_led": (0.50, 0.30, 0.05, 0.15),
    "mill_led": (0.20, 0.55, 0.05, 0.20),
}


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def save_plots(output, rows, history_rows):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    steps = list(dict.fromkeys(row["eps"] for row in rows))
    starts = list(dict.fromkeys(row["start"] for row in rows))
    traces = {}
    for row in history_rows:
        traces.setdefault((row["eps"], row["start"]), []).append(row)

    figure, axes = plt.subplots(
        len(steps), 1, squeeze=False, figsize=(8, 3.4 * len(steps)), layout="constrained"
    )
    for eps, (ax,) in zip(steps, axes, strict=True):
        for name in starts:
            trace = traces.get((eps, name), ())
            if trace:
                ax.plot(
                    [row["evaluation"] for row in trace],
                    [row["objective"] for row in trace],
                    marker=".",
                    label=name,
                )
        ax.set(
            title=f"SLSQP step {eps:g}",
            xlabel="Unique evaluation",
            ylabel="Mean normalized objective",
        )
        ax.grid(alpha=0.25)
        ax.legend()
    figure.savefig(output / "objective_history.png", dpi=150)
    plt.close(figure)

    figure, ax = plt.subplots(figsize=(8, 4), layout="constrained")
    initial = {row["start"]: row["initial_objective"] for row in rows}
    ax.scatter(
        range(len(starts)),
        [initial[name] for name in starts],
        marker="o",
        facecolors="none",
        edgecolors="black",
        label="Initial",
    )
    for i, eps in enumerate(steps):
        offset = 0.55 * ((i + 1) / (len(steps) + 1) - 0.5)
        valid = [row for row in rows if row["eps"] == eps and row["final_objective"] is not None]
        ax.scatter(
            [starts.index(row["start"]) + offset for row in valid],
            [row["final_objective"] for row in valid],
            marker="D",
            label=f"Final, step {eps:g}",
        )
    ax.set(
        xticks=range(len(starts)),
        xticklabels=starts,
        xlabel="Starting point",
        ylabel="Mean normalized objective",
    )
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    figure.savefig(output / "final_objectives.png", dpi=150)
    plt.close(figure)


def parse_start(text):
    name, separator, values = text.partition("=")
    if not name.strip() or not separator:
        raise argparse.ArgumentTypeError("Use NAME=TRUCK,MILL,INVENTORY,COST")
    try:
        weights = tuple(float(value) for value in values.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Start weights must be numbers") from exc
    if len(weights) != len(WEIGHT_NAMES):
        raise argparse.ArgumentTypeError("Provide four start weights")
    return name.strip(), weights


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Override the Quebec policy optimization YAML")
    parser.add_argument(
        "--scenarios",
        nargs="+",
        help="Experiment stems or 'all' (default: all configured scenarios)",
    )
    starts_group = parser.add_mutually_exclusive_group()
    starts_group.add_argument("--baseline-only", action="store_true")
    starts_group.add_argument(
        "--start",
        action="append",
        type=parse_start,
        metavar="NAME=TRUCK,MILL,INVENTORY,COST",
        help="Add a named start alongside baseline. Repeat to replace the two default extra starts",
    )
    parser.add_argument("--steps", type=float, nargs="+", default=(1e-4, 1e-2))
    parser.add_argument("--maxiter", type=int, default=20)
    parser.add_argument("--ftol", type=float, default=1e-6)
    parser.add_argument(
        "--workers", type=int, default=3, help="Scenario/seed processes (0 uses all CPUs)"
    )
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()

    try:
        import scipy
    except ImportError:
        parser.error("Install the optimization extra to run SLSQP")

    try:
        config = load_optimization_config(args.config or POLICY_CONFIG)
        problem = config.problem
        # Validate the policy space before reading its scenarios or baseline parameters.
        start_coordinates(problem, (0.25,) * 4)
        if args.scenarios and args.scenarios != ["all"]:
            names = args.scenarios
            if len(set(names)) != len(names) or set(names) - problem.scenarios.keys():
                raise ValueError(
                    f"Select unique scenario names from {', '.join(problem.scenarios)}"
                )
            problem = problem.with_scenarios({name: problem.scenarios[name] for name in names})
        baseline = tuple(getattr(problem.parameters.weights, name) for name in WEIGHT_NAMES)
        starts = {"baseline": baseline}
        if not args.baseline_only:
            for name, weights in args.start or DEFAULT_STARTS.items():
                if name in starts:
                    raise ValueError(f"Duplicate start name {name!r}")
                starts[name] = weights
        coordinates = [start_coordinates(problem, weights) for weights in starts.values()]
        if len(set(coordinates)) != len(coordinates):
            raise ValueError("Starting weight vectors must be distinct")
        if len(set(args.steps)) != len(args.steps):
            raise ValueError("Provide distinct steps")
        # Each step's settings validate eps, maxiter, and ftol.
        settings = [SlsqpSettings(args.maxiter, args.ftol, step) for step in args.steps]
        workers = resolve_workers(args.workers)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    mode = "baseline" if args.baseline_only else "multistart"
    output = args.output_dir or Path("runs/optimization/slsqp") / mode
    output.mkdir(parents=True, exist_ok=True)
    (output / "experiment.json").write_text(
        json.dumps(
            {
                "config": asdict(config.source),
                "problem": problem.metadata(),
                "scipy_version": scipy.__version__,
                "python_version": sys.version.split()[0],
                "starts": {
                    name: dict(zip(WEIGHT_NAMES, weights, strict=True))
                    for name, weights in starts.items()
                },
                "steps": args.steps,
                "maxiter": args.maxiter,
                "ftol": args.ftol,
                "workers": workers,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    rows, history_rows = [], []
    for name, weights in starts.items():
        for slsqp in settings:
            print(f"Running {name} with step {slsqp.eps:g}", flush=True)
            row, history = run_start(problem, weights, slsqp, args.workers)
            rows.append({"start": name, **row})
            history_rows.extend({"start": name, "eps": slsqp.eps, **h} for h in history)
            write_csv(output / "results.csv", rows)
            write_csv(output / "history.csv", history_rows)
            print(
                f"{row['termination_reason']}: {row['message']} "
                f"(improved={row['objective_improved']}, evaluations={row['evaluations']})",
                flush=True,
            )
    save_plots(output, rows, history_rows)
    print(f"Saved results and plots in {output}", flush=True)


if __name__ == "__main__":
    main()
