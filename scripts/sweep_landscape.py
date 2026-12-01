"""Plot one- and two-dimensional slices of the policy or layout objective."""

import argparse
from dataclasses import replace
from pathlib import Path

from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.layout import LayoutProblem
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.sweeps import (
    evaluate_sweeps,
    layout_sweeps,
    policy_sweeps,
    save_sweep,
)
from mill_yard.optimization.weight_space import FeatureWeightSpace

CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "optimization"
POLICY_CONFIG = CONFIGS / "policy/3areas_quebec__reference3days__4weights.yaml"
LAYOUT_CONFIG = CONFIGS / "layout/3areas_quebec__070trucks__3piles.yaml"
REFERENCE_DAYS = (
    "3areas_quebec__070trucks_reference_day1_840min",
    "3areas_quebec__068trucks_reference_day2_840min",
    "3areas_quebec__073trucks_reference_day3_840min",
)


def layout_scenario_name(scenario, index):
    source = next(
        (source for source in scenario.configuration_sources if source.kind == "experiment"), None
    )
    return Path(source.path).stem if source else f"scenario_{index}"


def select_scenarios(problem, requested):
    if isinstance(problem, PolicyParameterProblem):
        available = problem.scenarios
    else:
        inputs = (problem._primary_scenario(), *problem.additional_scenarios)
        available = {
            layout_scenario_name(scenario, index): scenario
            for index, scenario in enumerate(inputs, start=1)
        }
    names = tuple(available) if requested == ["all"] else tuple(requested)
    if len(set(names)) != len(names) or set(names) - available.keys():
        raise ValueError(f"Select unique scenario names from {', '.join(available)}")
    if isinstance(problem, PolicyParameterProblem):
        return replace(problem, scenarios={name: available[name] for name in names}), names
    primary, *additional = (available[name] for name in names)
    return replace(problem, **vars(primary), additional_scenarios=tuple(additional)), names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    policy = modes.add_parser("policy", help="Sweep feature-scored weights")
    policy.add_argument("--pair", nargs=2, default=("truck", "mill"), metavar=("WEIGHT", "WEIGHT"))
    layout = modes.add_parser("layout", help="Sweep movable pile coordinates")
    layout.add_argument("--pile", help="Pile for the 2D grid (default: first movable pile)")
    for command, defaults in ((policy, (51, 21)), (layout, (31, 15))):
        command.add_argument("--config", type=Path, help="Override the Quebec optimization YAML")
        command.add_argument("--scenarios", nargs="+", help="Experiment stems or 'all'")
        command.add_argument("--points-1d", type=int, default=defaults[0])
        command.add_argument("--points-2d", type=int, default=defaults[1], help="Points per axis")
        command.add_argument("--workers", type=int, default=1, help="Processes (0 = one per CPU)")
        command.add_argument("--output-dir", type=Path)
    args = parser.parse_args()

    try:
        if min(args.points_1d, args.points_2d) < 2 or args.workers < 0:
            raise ValueError("Resolutions must be at least 2 and workers must be nonnegative")
        default_config = POLICY_CONFIG if args.mode == "policy" else LAYOUT_CONFIG
        problem = load_optimization_config(args.config or default_config).problem
        if args.mode == "policy":
            if not isinstance(problem, PolicyParameterProblem) or not isinstance(
                problem.space, FeatureWeightSpace
            ):
                raise ValueError("Policy sweeps require a feature-scored weight optimization YAML")
            axes, pair, design = policy_sweeps(problem, tuple(args.pair))
        else:
            if not isinstance(problem, LayoutProblem):
                raise ValueError("Layout sweeps require a layout optimization YAML")
            pile = args.pile or next(
                (asset.id for asset in problem.assets if asset.kind == "pile"), ""
            )
            axes, pair, design = layout_sweeps(problem, pile)
        scenarios = args.scenarios or (["all"] if args.config else REFERENCE_DAYS)
        problem, names = select_scenarios(problem, scenarios)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    output = args.output_dir or Path("runs/optimization/landscape") / args.mode
    print(f"Using {', '.join(names)} with simulation seeds {problem.seeds}", flush=True)
    for sweep_axes, values, rows in evaluate_sweeps(
        problem, axes, pair, args.points_1d, args.points_2d, design, args.workers
    ):
        for row in rows:
            row.update(scenarios="|".join(names), seeds="|".join(map(str, problem.seeds)))
        save_sweep(output, sweep_axes, values, rows)
        print(f"Saved {' and '.join(axis.name for axis in sweep_axes)} in {output}", flush=True)


if __name__ == "__main__":
    main()
