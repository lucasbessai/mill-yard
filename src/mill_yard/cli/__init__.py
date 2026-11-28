"""Command-line entry point: run or watch a scenario, or solve an optimization problem."""

import argparse

from mill_yard.cli import optimize, simulate


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch to the selected command."""
    parser = argparse.ArgumentParser(prog="mill-yard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run a YAML scenario, optionally with terminal input")
    gui = commands.add_parser("gui", help="Watch or operate a yard in a desktop window")
    solve = commands.add_parser(
        "optimize", help="Optimize policy parameters or a yard layout from a problem YAML"
    )
    simulate.add_arguments(run, gui)
    optimize.add_arguments(solve)
    args = parser.parse_args(argv)
    if args.command == "optimize":
        return optimize.execute(args, parser)
    return simulate.execute(args, parser)
