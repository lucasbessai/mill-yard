"""The optimize command: solve a policy or layout problem from its YAML file."""

from dataclasses import replace

from mill_yard.optimization.solve import METHODS


def add_arguments(optimize):
    optimize.add_argument("config", help="Policy or layout optimization problem YAML")
    optimize.add_argument("--method", choices=METHODS, help="Override the solver method")
    optimize.add_argument("--budget", type=int, help="Override the unique-evaluation budget")
    optimize.add_argument("--seed", type=int, help="Override the solver seed")
    optimize.add_argument(
        "--workers", type=int, help="Simulation processes (0 = one per CPU); overrides the file"
    )
    optimize.add_argument("--save", action="store_true", help="Save results under runs/")
    optimize.add_argument("--plot", metavar="PATH", help="Save a convergence plot")
    optimize.add_argument("--layout-plot", metavar="PATH", help="Save the layout search path")
    optimize.add_argument("--quiet", action="store_true", help="Suppress progress messages")


def _rounded(value, digits=6):
    """Round floats in nested design descriptions for terminal output."""
    if isinstance(value, float):
        return float(f"{value:.{digits}g}")
    if isinstance(value, dict):
        return {k: _rounded(v, digits) for k, v in value.items()}
    return value


def execute(args, parser) -> int:
    """Run one optimization problem and print the baseline and best designs."""
    from mill_yard.config.optimization import load_optimization_config
    from mill_yard.optimization.solve import solve

    try:
        config = load_optimization_config(args.config)
        overrides = {
            key: value
            for key, value in (
                ("method", args.method),
                ("budget", args.budget),
                ("seed", args.seed),
                ("workers", args.workers),
            )
            if value is not None
        }
        settings = replace(config.solver, **overrides)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    problem = config.problem
    if args.layout_plot and problem.kind != "layout":
        parser.error("--layout-plot requires a layout optimization problem")
    try:
        result = solve(problem, settings, log=None if args.quiet else print)
    except (ImportError, ValueError) as exc:
        parser.error(str(exc))
    improvement = result.improvement_percent
    print(f"Method: {result.method}; stopped by {result.termination_reason}: {result.message}")
    print(
        f"Evaluations: {result.evaluations} unique, {result.simulations} simulations, "
        f"{result.runtime_seconds:.1f} s"
    )
    for label, x, evaluation in (
        ("Baseline", result.baseline_x, result.baseline),
        ("Best", result.best_x, result.best),
    ):
        print(
            f"{label}: objective {evaluation.objective:.6g}, violation {evaluation.violation:.3g}; "
            f"{_rounded(problem.describe(x))}"
        )
    if improvement is not None:
        print(f"Improvement: {improvement:.2f}%")
    if args.plot:
        from mill_yard.optimization.plots import plot_convergence

        print(f"Convergence plot: {plot_convergence({result.method: result}, args.plot)}")
    if args.layout_plot:
        from mill_yard.optimization.plots import plot_layout

        print(f"Layout plot: {plot_layout(problem, result, args.layout_plot)}")
    if args.save:
        from mill_yard.optimization.results import save_optimization

        print(f"Saved optimization: {save_optimization(problem, result, source=config.source)}")
    return 0
