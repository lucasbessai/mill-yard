"""The fleet command: enumerate loader fleets around an optimization problem."""

from dataclasses import replace


def add_arguments(fleet):
    fleet.add_argument("config", help="Fleet study YAML")
    fleet.add_argument("--mode", choices=("screen", "optimize"), help="Override the study mode")
    fleet.add_argument("--budget", type=int, help="Override the per-fleet evaluation budget")
    fleet.add_argument(
        "--workers", type=int, help="Simulation processes (0 = one per CPU); overrides the file"
    )
    fleet.add_argument("--save", action="store_true", help="Save results under runs/fleet/")
    fleet.add_argument("--quiet", action="store_true", help="Suppress progress messages")


def _cell(value):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def execute(args, parser) -> int:
    """Run a fleet study and print one row per fleet."""
    from mill_yard.config.fleet import load_fleet_study

    try:
        config = load_fleet_study(args.config)
        study = config.study
        overrides = {
            key: value
            for key, value in (("budget", args.budget), ("workers", args.workers))
            if value is not None
        }
        study = replace(
            study,
            mode=args.mode or study.mode,
            settings=replace(study.settings, **overrides),
        )
        evaluations = study.run(log=None if args.quiet else print)
    except (ImportError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rows = [item.row(study.inner(item.fleet)) for item in evaluations]
    columns = [
        "fleet",
        "loaders",
        "relative_cost",
        "objective",
        "truck_wait_minutes",
        "travel_metres",
        "shortfall_tonnes",
        "unfinished_trucks",
    ]
    widths = [max(len(c), *(len(_cell(r[c])) for r in rows)) for c in columns]
    print("  ".join(c.ljust(w) for c, w in zip(columns, widths, strict=True)))
    for row in rows:
        print("  ".join(_cell(row[c]).ljust(w) for c, w in zip(columns, widths, strict=True)))
    if args.save:
        from mill_yard.optimization.results import save_fleet_study

        print(f"Saved fleet study: {save_fleet_study(study, evaluations, source=config.source)}")
    return 0
