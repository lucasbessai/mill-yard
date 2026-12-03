"""Run the Pareto sweep for several loader fleets and compare their fronts.

The fleets come from a fleet study (its catalogue and inner problem, which must
use a relative objective). Every fleet keeps the inner problem's objective, so
all fronts are relative to the reference fleet's FIFO and share one scale.
Held-out validation baselines are likewise computed once with the reference
fleet.

    uv run python scripts/studies/fleet_pareto.py configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml \\
        --fleets heavy2+light1 heavy3 --budget 40 --workers 8 --plot runs/pareto/fleets.png --save
"""

import argparse
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.loader import load_scenario_files
from mill_yard.optimization.fleet import scenario_with_fleet
from mill_yard.optimization.pareto import held_out_baselines, pareto_sweep, validate_designs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", help="Fleet study YAML (its problem needs a relative objective)")
    parser.add_argument("--fleets", nargs="+", help="Fleet labels to sweep (default: all)")
    parser.add_argument("--alphas", nargs="+", type=float, default=[1.0, 0.75, 0.5, 0.25, 0.1])
    parser.add_argument("--prices", nargs="+", type=float, help="Shortfall prices per tonne")
    parser.add_argument("--method", choices=("omads", "coordinate", "de"))
    parser.add_argument("--budget", type=int, help="Per-alpha evaluation budget")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--validate", nargs="+", metavar="EXPERIMENT", help="Held-out days")
    parser.add_argument("--plot", metavar="PATH", help="Save the fleet comparison figure")
    parser.add_argument("--save", action="store_true", help="Save each sweep under runs/pareto/")
    args = parser.parse_args()

    config = load_fleet_study(args.study)
    study = config.study
    overrides = {
        key: value
        for key, value in (
            ("method", args.method),
            ("budget", args.budget),
            ("workers", args.workers),
        )
        if value is not None
    }
    settings = replace(study.settings, **overrides)
    fleets = {f.label: f for f in study.fleets}
    labels = args.fleets or list(fleets)
    unknown = [label for label in labels if label not in fleets]
    if unknown:
        parser.error(f"Unknown fleets {unknown}; the study has {list(fleets)}")

    held_out, baselines = None, None
    if args.validate:
        held_out = {}
        for value in args.validate:
            path = Path(value).expanduser().resolve()
            held_out[path.stem] = load_scenario_files(path).load()
        baselines = held_out_baselines(study.problem, held_out, workers=settings.workers)

    sweeps, validations = {}, {}
    for label in labels:
        fleet = fleets[label]
        start = perf_counter()
        problem = study.inner(fleet)
        sweep = pareto_sweep(problem, args.alphas, settings, shortfall_prices=args.prices)
        sweeps[label] = sweep
        validation = None
        if held_out is not None:
            days = {k: scenario_with_fleet(v, study.catalogue, fleet) for k, v in held_out.items()}
            validation = validate_designs(
                problem,
                days,
                [s.point.x for s in sweep.solves],
                workers=settings.workers,
                baselines=baselines,
            )
            validations[label] = validation
        print(
            f"\n{label}: {len(sweep.points)} designs, {len(sweep.front)} non-dominated, "
            f"{sweep.simulations} simulations, {perf_counter() - start:.0f} s"
        )
        header = f"{'alpha':>6} {'price':>6} {'wait':>7} {'travel':>7} {'short t':>8}"
        if validation is not None:
            header += f" | {'val wait':>8} {'val travel':>10} {'val short':>9}"
        print(header)
        rows = [("base", "", sweep.baseline, None if validation is None else validation[0])]
        rows += [
            (f"{s.alpha:g}", f"{s.shortfall_price:g}", s.point, None if validation is None else v)
            for s, v in zip(
                sweep.solves,
                validation[1] if validation is not None else [None] * len(sweep.solves),
                strict=True,
            )
        ]
        for alpha, price, p, v in rows:
            line = (
                f"{alpha:>6} {price:>6} {p.relative_wait:7.3f} {p.relative_travel:7.3f} "
                f"{p.shortfall_tonnes:8.2f}"
            )
            if v is not None:
                line += (
                    f" | {v.relative_wait:8.3f} {v.relative_travel:10.3f} {v.shortfall_tonnes:9.2f}"
                )
            print(line)
        if args.save:
            from mill_yard.optimization.results import save_pareto

            saved = save_pareto(
                sweep, "runs/pareto/fleets", validation=validation, source=config.problem.source
            )
            print(f"Saved {label}: {saved}")
    if args.plot:
        from mill_yard.optimization.plots import plot_fleet_fronts

        print(f"Fleet plot: {plot_fleet_fronts(sweeps, args.plot, validations or None)}")


if __name__ == "__main__":
    main()
