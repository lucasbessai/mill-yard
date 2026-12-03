"""Record the presentation's animated GIFs of the Quebec yard.

- ``yard_fifo.gif``: one pane, today's FIFO dispatch on the original layout, during a
  busy stretch of a held-out day (the motivation slide).
- ``fifo_vs_optimized.gif``: two panes on the same held-out day. Left: FIFO on the
  original layout. Right: the saved joint optimum (tuned dispatch weights and moved
  decks) of the current fleet's alpha sweep. Dashed squares mark the decks' original
  positions.

The optimum comes from a saved ``pareto.json`` (default: the current fleet's sweep in
docs/results/quebec_fleet_sweeps), decoded through the joint problem that produced it.

    uv run python scripts/record_presentation_gifs.py --output-dir runs/gifs
"""

import argparse
import json
from functools import partial
from math import hypot
from pathlib import Path

from mill_yard.config.loader import select_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.config.policy import load_fifo_policy_parameters
from mill_yard.gui.animation import FOREST, RUST, Pane, record_gif
from mill_yard.model.configuration import compose_scenario
from mill_yard.optimization.fleet import decompose
from mill_yard.policies.factory import create_policy

PROBLEM = Path("configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml")
PARETO = Path("docs/results/quebec_fleet_sweeps/heavy2+light1/pareto.json")
DAY = Path("configs/experiments/log_yard/3areas_quebec__081trucks_validation_day1_840min.yaml")
FIFO = Path("configs/policies/fifo.yaml")


def optimized(problem, pareto, alpha, day):
    """The saved optimum at `alpha`, as a scenario on `day` and a policy factory."""
    solve = next(s for s in json.loads(pareto.read_text())["solves"] if s["alpha"] == alpha)
    x = tuple(solve["x"][v.name] for v in problem.variables)
    layout_x, policy_x = problem.split(x)
    _, schedule, initial = decompose(day)
    scenario = compose_scenario(
        problem.layout.yard_design(layout_x),
        schedule,
        initial,
        wake_mode=day.wake_mode,
        wake_interval=day.wake_interval,
    )
    parameters = problem.policy.policy_parameters(policy_x)
    weights = solve["design"]["weights"]
    shares = " · ".join(f"{k} {v:.2f}" for k, v in weights.items() if v >= 0.005)
    before = {p.id: p.location for p in day.piles}
    moves = ", ".join(
        f"{p.id.replace('_', ' ')} {hypot(p.location.x - before[p.id].x, p.location.y - before[p.id].y):.0f} m"
        for p in scenario.piles
        if p.id in before and p.location != before[p.id]
    )
    subtitle = f"weights {shares};  moved {moves}"
    return scenario, partial(create_policy, problem.policy.policy, parameters=parameters), subtitle


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output-dir", type=Path, default=Path("runs/gifs"))
    parser.add_argument("--problem", type=Path, default=PROBLEM)
    parser.add_argument("--pareto", type=Path, default=PARETO)
    parser.add_argument("--alpha", type=float, default=0.5)
    parser.add_argument("--day", type=Path, default=DAY, help="Experiment to replay")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--fps", type=int, default=12)
    parser.add_argument("--speed", type=float, default=30.0, help="Sim minutes per GIF second")
    parser.add_argument(
        "--motivation-window", nargs=2, type=float, default=(250.0, 400.0), metavar=("START", "END")
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    day = select_scenario_files(args.day).load()
    trucks = len(day.arrivals)
    fifo = partial(create_policy, "fifo", parameters=load_fifo_policy_parameters(FIFO))
    problem = load_optimization_config(args.problem).problem
    scenario, policy, subtitle = optimized(problem, args.pareto, args.alpha, day)

    today = Pane(
        day,
        fifo,
        "Today: first-in, first-out dispatch",
        "FIFO",
        "original deck layout, current fleet (2 heavy + 1 light loader)",
        color=RUST,
    )
    start, end = args.motivation_window
    frames = record_gif(
        [today],
        args.output_dir / "yard_fifo.gif",
        title=f"Quebec log yard, one {day.horizon / 60:g}-hour day with {trucks} trucks",
        start=start,
        end=end,
        speed=args.speed / 2,
        fps=args.fps,
        width=1280,
    )
    print(f"yard_fifo.gif: {frames} frames", flush=True)

    tuned = Pane(
        scenario,
        policy,
        "Optimized: tuned dispatch weights and deck layout",
        "Optimized",
        subtitle,
        reference=day,
        color=FOREST,
    )
    frames = record_gif(
        [today, tuned],
        args.output_dir / "fifo_vs_optimized.gif",
        title=f"Held-out day, {trucks} trucks: same arrivals, same fleet",
        speed=args.speed,
        fps=args.fps,
        width=args.width,
    )
    print(f"fifo_vs_optimized.gif: {frames} frames", flush=True)


if __name__ == "__main__":
    main()
