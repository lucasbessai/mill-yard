"""The run and gui commands: select inputs and a policy, then simulate or open a window."""

from dataclasses import fields, replace
from math import isfinite

from mill_yard.config.loader import select_scenario_files
from mill_yard.config.policy import load_feature_policy_parameters, load_fifo_policy_parameters
from mill_yard.evaluations.metrics import summary
from mill_yard.policies.factory import (
    OPERATOR_POLICY_NAMES,
    POLICY_NAMES,
    create_policy,
    policy_spec,
)
from mill_yard.policies.feature_scored import FeatureScoredParameters
from mill_yard.policies.features import FeatureWeights
from mill_yard.policies.fifo import FifoParameters
from mill_yard.policies.scored import ScoredParameters
from mill_yard.records.persistence import create_run_directory, save_run
from mill_yard.simulation.engine import run_yard


def add_arguments(run, gui):
    """Add the shared scenario, policy, and recording options to run and gui."""
    for command in (run, gui):
        command.add_argument(
            "scenario", nargs="?", help="Experiment preset or legacy combined scenario"
        )
        command.add_argument("--yard", help="Yard definition YAML")
        command.add_argument(
            "--truck-schedule", help="Truck schedule YAML (includes default horizon)"
        )
        command.add_argument(
            "--initial-conditions", help="Initial stocks and loader positions YAML"
        )
        command.add_argument("--horizon", type=float, help="Override the truck schedule's horizon")
        policies = command.add_mutually_exclusive_group()
        policies.add_argument("--policy", choices=POLICY_NAMES, default="threshold")
        policies.add_argument(
            "--human",
            dest="policy",
            action="store_const",
            const="human",
            help="Operate the loaders manually",
        )
        for item in fields(ScoredParameters):
            command.add_argument(
                "--" + item.name.replace("_", "-"),
                type=float,
                default=None,
                help="Override scored policy parameter " + item.name,
            )
        command.add_argument("--feature-config", help="Feature-scored policy YAML settings")
        command.add_argument(
            "--feature-version",
            type=int,
            choices=(2, 3, 4),
            help="2: legacy; 3: local backlog; 4: local backlog and area waiting urgency",
        )
        command.add_argument(
            "--feature-search",
            choices=("exhaustive", "sequential", "beam"),
            help="Feature-scored assignment search (default: the config's, else exhaustive)",
        )
        command.add_argument(
            "--beam-width", type=int, help="Partial sets kept per loader in beam search"
        )
        command.add_argument("--fifo-config", help="Operator-style FIFO policy YAML settings")
        command.add_argument(
            "--feature-weights",
            nargs="+",
            type=float,
            metavar="WEIGHT",
            help="Simplex weights TRUCK MILL INVENTORY COST [BAY_RELEASE]; four or five values",
        )
        command.add_argument("--seed", type=int, default=0, help="Random-policy seed")
        command.add_argument(
            "--wake-mode", choices=("interval", "policy"), help="Override scenario wake mode"
        )
        command.add_argument("--wake-interval", type=float, help="Override interval in minutes")
        command.add_argument(
            "--record",
            choices=("summary", "events", "snapshots"),
            default="snapshots" if command is run else "events",
        )
        command.add_argument(
            "--validate", action="store_true", help="Check physical invariants at each transition"
        )
    run.add_argument("--trace", action="store_true", help="Print events during the run")
    run.add_argument("--trace-state", action="store_true", help="Include state in the live trace")
    run.add_argument("--save", action="store_true", help="Save results under runs/")
    gui.add_argument(
        "--backend",
        choices=("arcade", "tkinter"),
        default="arcade",
        help="Desktop frontend (default: %(default)s)",
    )
    gui.add_argument(
        "--speed",
        type=float,
        default=None,
        help="Playback speed in simulation minutes per real second "
        "(default: 5 in a window, 20 in a GIF)",
    )
    gui.add_argument(
        "--gif",
        metavar="PATH",
        help="Record playback to an animated GIF instead of opening a window "
        "(automated policies only; no display needed)",
    )
    gui.add_argument(
        "--gif-window",
        nargs=2,
        type=float,
        metavar=("START", "END"),
        help="Simulation minutes to record (default: the whole horizon)",
    )
    gui.add_argument("--gif-fps", type=int, default=10, help="GIF frames per second")
    gui.add_argument("--gif-width", type=int, default=1280, help="GIF width in pixels")


def execute(args, parser) -> int:
    """Resolve policy parameters, then run the scenario or launch the desktop viewer."""
    components = (args.yard, args.truck_schedule, args.initial_conditions)
    if args.scenario is not None and any(x is not None for x in components):
        parser.error("Choose an experiment path or --yard/--truck-schedule/--initial-conditions")
    if args.scenario is None and any(x is None for x in components):
        parser.error("Provide an experiment path or all three component files")
    if args.horizon is not None and (not isfinite(args.horizon) or args.horizon <= 0):
        parser.error("Horizon must be finite and positive")
    weights = {
        item.name: getattr(args, item.name)
        for item in fields(ScoredParameters)
        if getattr(args, item.name) is not None
    }
    if weights and args.policy != "scored":
        parser.error("Scored-weight options require --policy scored")

    parameters = ScoredParameters(**weights) if args.policy == "scored" else None
    if args.fifo_config and args.policy not in OPERATOR_POLICY_NAMES:
        parser.error(
            "FIFO options require --policy fifo, empty-queue-first, or longest-queue-first"
        )
    if args.policy in OPERATOR_POLICY_NAMES:
        try:
            parameters = (
                load_fifo_policy_parameters(args.fifo_config)
                if args.fifo_config
                else FifoParameters()
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    feature_options = (
        args.feature_config,
        args.feature_weights,
        args.feature_version,
        args.feature_search,
        args.beam_width,
    )
    if any(x is not None for x in feature_options) and args.policy != "feature-scored":
        parser.error("Feature options require --policy feature-scored")
    if args.policy == "feature-scored":
        try:
            parameters = (
                load_feature_policy_parameters(args.feature_config)
                if args.feature_config
                else FeatureScoredParameters()
            )
            if args.feature_version is not None:
                # Apply version and weights together so a legacy override can clear R.
                version = args.feature_version
            else:
                version = parameters.feature_version
            if args.feature_weights is not None:
                if len(args.feature_weights) not in (4, 5):
                    raise ValueError("--feature-weights requires four or five values")
                parameters = replace(
                    parameters,
                    weights=FeatureWeights(*args.feature_weights),
                    feature_version=version,
                )
            else:
                parameters = replace(parameters, feature_version=version)
            search = {
                key: value
                for key, value in (("search", args.feature_search), ("beam_width", args.beam_width))
                if value is not None
            }
            if search:
                parameters = replace(parameters, **search)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    if args.command == "gui":
        gif_options = (args.gif_window is not None, args.gif_fps != 10, args.gif_width != 1280)
        if args.gif is None and any(gif_options):
            parser.error("GIF options require --gif")
        if args.speed is None:
            args.speed = 20.0 if args.gif else 5.0
        if not isfinite(args.speed) or args.speed <= 0:
            parser.error("Playback speed must be positive and finite")
        if args.gif:
            return _record(args, parser, parameters)
        try:
            if args.backend == "arcade":
                from mill_yard.gui.arcade_app import launch
            else:
                from mill_yard.gui.app import launch

            launch(
                args.scenario,
                **(
                    {
                        "yard": args.yard,
                        "truck_schedule": args.truck_schedule,
                        "initial_conditions": args.initial_conditions,
                    }
                    if args.scenario is None
                    else {}
                ),
                **({"horizon": args.horizon} if args.horizon is not None else {}),
                policy=args.policy,
                seed=args.seed,
                parameters=parameters,
                speed=args.speed,
                record=args.record,
                validate=args.validate,
                wake_mode=args.wake_mode,
                wake_interval=args.wake_interval,
            )
        except ImportError as exc:
            parser.error(
                f"Cannot open {args.backend} GUI: {exc}. "
                "For Arcade, launch with uv run --extra gui mill-yard gui."
            )
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(f"Cannot open {args.backend} GUI: {exc}")
        return 0

    try:
        scenario = select_scenario_files(
            args.scenario,
            yard=args.yard,
            truck_schedule=args.truck_schedule,
            initial_conditions=args.initial_conditions,
            horizon=args.horizon,
            wake_mode=args.wake_mode,
            wake_interval=args.wake_interval,
        ).load()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    policy = create_policy(args.policy, seed=args.seed, parameters=parameters, terminal=True)
    path = create_run_directory() if args.save else None
    try:
        result = run_yard(
            scenario,
            policy,
            record=args.record,
            trace=args.trace,
            trace_state=args.trace_state,
            events_path=path / "events.jsonl" if path else None,
            retain_events=not args.save,
            validate=args.validate,
        )
    except (EOFError, KeyboardInterrupt):
        print(
            "Simulation stopped by the operator. Any streamed events remain in the run directory."
        )
        return 130
    metrics = summary(result)
    print(
        f"Trucks completed: {len(result.completed_trucks)}; unfinished: {len(result.state.trucks)}"
    )
    print(
        f"Truck waiting minutes: {metrics['completed_truck_wait_total']:.2f} completed; {metrics['unfinished_truck_wait_so_far']:.2f} unfinished so far"
    )
    print(f"Consumed by infeed: {metrics['consumed']}; starvation minutes: {metrics['starvation']}")
    print(
        f"Loader travel metres: { {k: v['total_travel_distance'] for k, v in metrics['loaders'].items()} }"
    )
    if args.save:
        print(f"Saved run: {save_run(result, run_path=path)}")
    return 0


def _record(args, parser, parameters) -> int:
    """Render the run to a GIF with the headless recorder (no window, no display)."""
    from functools import partial

    from mill_yard.gui.animation import Pane, record_gif

    if not policy_spec(args.policy).automated:
        parser.error(f"--gif needs an automated policy; {args.policy} needs an operator")
    overrides = {
        key: value
        for key, value in (("wake_mode", args.wake_mode), ("wake_interval", args.wake_interval))
        if value is not None
    }
    try:
        files = select_scenario_files(
            args.scenario,
            yard=args.yard,
            truck_schedule=args.truck_schedule,
            initial_conditions=args.initial_conditions,
            horizon=args.horizon,
            **overrides,
        )
        scenario = files.load()
        start, end = args.gif_window if args.gif_window else (0.0, None)
        source = files.experiment or files.legacy or files.truck_schedule
        frames = record_gif(
            [
                Pane(
                    scenario,
                    partial(create_policy, args.policy, seed=args.seed, parameters=parameters),
                    f"Policy: {args.policy}",
                    args.policy,
                    str(source),
                )
            ],
            args.gif,
            title=f"{len(scenario.arrivals)} trucks, {scenario.horizon / 60:g}-hour day",
            start=start,
            end=end,
            speed=args.speed,
            fps=args.gif_fps,
            width=args.gif_width,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {frames} frames to {args.gif}")
    return 0
