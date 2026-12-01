"""Command-line entry point: run or watch a scenario, solve an optimization problem,
sweep its Pareto weight, or enumerate loader fleets."""

import argparse

from mill_yard.cli import fleet, optimize, pareto, simulate


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch to the selected command."""
    parser = argparse.ArgumentParser(prog="mill-yard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run a YAML scenario, optionally with terminal input")
    gui = commands.add_parser("gui", help="Watch or operate a yard in a desktop window")
    solve = commands.add_parser(
        "optimize", help="Optimize policy parameters or a yard layout from a problem YAML"
    )
    fleets = commands.add_parser(
        "fleet", help="Screen or optimize loader fleets around an optimization problem"
    )
    sweep = commands.add_parser(
        "pareto", help="Sweep the wait-travel weight of a relative-objective problem"
    )
    simulate.add_arguments(run, gui)
    optimize.add_arguments(solve)
    fleet.add_arguments(fleets)
    pareto.add_arguments(sweep)
    args = parser.parse_args(argv)
    if args.command == "optimize":
        return optimize.execute(args, parser)
    if args.command == "fleet":
        return fleet.execute(args, parser)
    if args.command == "pareto":
        return pareto.execute(args, parser)
    return simulate.execute(args, parser)
