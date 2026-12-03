"""The pareto command: sweep the wait-travel weight of a relative-objective problem."""

from dataclasses import replace
from pathlib import Path

from mill_yard.optimization.solve import METHODS


def add_arguments(pareto):
    pareto.add_argument("config", help="Problem YAML with objective mode: relative")
    pareto.add_argument(
        "--alphas",
        nargs="+",
        type=float,
        default=[1.0, 0.75, 0.5, 0.25, 0.1],
        help="Pareto weights on relative wait, solved in this order (default: 1, 0.75, "
        "0.5, 0.25, 0.1; alpha 0 ignores waiting, so its optimum parks the loaders)",
    )
    pareto.add_argument(
        "--prices",
        nargs="+",
        type=float,
        help="Shortfall prices per tonne to sweep (default: the file's)",
    )
    pareto.add_argument("--method", choices=METHODS, help="Override the solver method")
    pareto.add_argument("--budget", type=int, help="Override the per-alpha evaluation budget")
    pareto.add_argument(
        "--workers", type=int, help="Simulation processes (0 = one per CPU); overrides the file"
    )
    pareto.add_argument(
        "--cold-start", action="store_true", help="Start every alpha from the baseline design"
    )
    pareto.add_argument(
        "--validate",
        nargs="+",
        metavar="EXPERIMENT",
        help="Held-out experiments to re-score each optimum on (policy and joint problems)",
    )
    pareto.add_argument("--plot", metavar="PATH", help="Save the wait-travel figure")
    pareto.add_argument("--save", action="store_true", help="Save results under runs/pareto/")
    pareto.add_argument("--quiet", action="store_true", help="Suppress progress messages")


def execute(args, parser) -> int:
    """Run the sweep and print each optimum, the front size, and validation scores."""
    from mill_yard.config.loader import load_scenario_files
    from mill_yard.config.optimization import load_optimization_config
    from mill_yard.optimization.pareto import pareto_sweep, validate_designs

    try:
        config = load_optimization_config(args.config)
        overrides = {
            key: value
            for key, value in (
                ("method", args.method),
                ("budget", args.budget),
                ("workers", args.workers),
            )
            if value is not None
        }
        settings = replace(config.solver, **overrides)
        held_out = None
        if args.validate:
            held_out = {}
            for value in args.validate:
                path = Path(value).expanduser().resolve()
                if path.stem in held_out:
                    parser.error(f"Validation experiment names must be unique: {path.stem}")
                held_out[path.stem] = load_scenario_files(path).load()
        sweep = pareto_sweep(
            config.problem,
            args.alphas,
            settings,
            shortfall_prices=args.prices,
            warm_start=not args.cold_start,
            log=None if args.quiet else print,
        )
        validation = None
        if held_out is not None:
            validation = validate_designs(
                config.problem,
                held_out,
                [s.point.x for s in sweep.solves],
                workers=settings.workers,
            )
    except (ImportError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(
        f"{len(sweep.points)} feasible designs, {len(sweep.front)} non-dominated, "
        f"{sweep.simulations} simulations"
    )
    header = f"{'alpha':>6} {'price':>6} {'wait':>7} {'travel':>7} {'short t':>8}"
    if validation is not None:
        header += f" | {'val wait':>8} {'val travel':>10} {'val short':>9}"
    print(header)
    base = sweep.baseline
    row = (
        f"{'base':>6} {'':>6} {base.relative_wait:7.3f} {base.relative_travel:7.3f} "
        f"{base.shortfall_tonnes:8.2f}"
    )
    if validation is not None:
        v = validation[0]
        row += f" | {v.relative_wait:8.3f} {v.relative_travel:10.3f} {v.shortfall_tonnes:9.2f}"
    print(row + "   (baseline design)")
    for index, solve in enumerate(sweep.solves):
        p = solve.point
        row = (
            f"{solve.alpha:6g} {solve.shortfall_price:6g} {p.relative_wait:7.3f} "
            f"{p.relative_travel:7.3f} {p.shortfall_tonnes:8.2f}"
        )
        if validation is not None:
            v = validation[1][index]
            row += f" | {v.relative_wait:8.3f} {v.relative_travel:10.3f} {v.shortfall_tonnes:9.2f}"
        print(row)
    if args.plot:
        from mill_yard.optimization.plots import plot_pareto

        figure = plot_pareto(sweep, args.plot, None if validation is None else validation[1])
        print(f"Pareto plot: {figure}")
    if args.save:
        from mill_yard.optimization.results import save_pareto

        path = save_pareto(sweep, validation=validation, source=config.source)
        print(f"Saved Pareto sweep: {path}")
    return 0
