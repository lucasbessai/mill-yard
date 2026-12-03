"""Plot incumbent pile locations for the controlled Quebec multi-start study."""

import argparse
import json
from itertools import pairwise
from pathlib import Path

import matplotlib
import yaml

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

COLORS = {"pile.deck_1": "#1D5FA8", "pile.deck_2": "#D1495B", "pile.deck_3": "#2A9D5C"}
STYLE = {"font.size": 11, "figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.25}


def xy(loc):
    return loc["x"], loc["y"]


def paths(run):
    result = {key: [xy(run["start"]["locations"][key])] for key in COLORS}
    best = run["start_score"]
    for row in run["history"]:
        score = row["objective"]
        if row["violation"] != 0 or score is None or score >= best:
            continue
        best = score
        for key, path in result.items():
            point = row["x"][f"{key}.x"], row["x"][f"{key}.y"]
            if path[-1] != point:
                path.append(point)
    for key, path in result.items():
        if path[-1] != xy(run["final"]["locations"][key]):
            raise ValueError(f"History does not reproduce the saved endpoint for {key}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("yard", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="Output path without extension")
    args = parser.parse_args()
    data = json.loads(args.results.read_text(encoding="utf-8"))
    yard = yaml.safe_load(args.yard.read_text(encoding="utf-8"))
    runs = data["runs"]
    if len(runs) != 6 or any("validation" not in run for run in runs):
        raise ValueError("Expected six completed and validated starts")
    control = runs[0]["final"]["locations"]
    bounds = {
        (*asset["x_bounds"], *asset["y_bounds"]) for asset in data["problem"]["layout"]["assets"]
    }

    with plt.rc_context(STYLE):
        fig, axes = plt.subplots(
            3, 2, figsize=(13, 9), sharex=True, sharey=True, layout="constrained"
        )
        budget = data["solver"]["budget"]
        fig.suptitle(
            f"Pile positions during joint optimization ({budget} evaluations per start)",
            fontsize=17,
        )
        for ax, run in zip(axes.flat, runs, strict=True):
            idx = run["start_index"]
            ax.set_title(
                f"{'Control' if idx == 0 else f'Displaced start {idx}'}  |  "
                f"training {run['final_score']:.3f}, held-out {run['validation']['objective']:.3f}"
            )
            for xmin, xmax, ymin, ymax in sorted(bounds):
                ax.add_patch(
                    Rectangle(
                        (xmin, ymin),
                        xmax - xmin,
                        ymax - ymin,
                        lw=0.8,
                        ls="--",
                        facecolor="none",
                        edgecolor="#C9CCD1",
                    )
                )
            for field, marker in [("stops", "^"), ("infeeds", "D")]:
                for asset in yard[field]:
                    ax.plot(*xy(asset["location"]), marker, color="#9AA0A6", ms=4.5, zorder=2)
            if idx:
                for loc in control.values():
                    ax.plot(*xy(loc), "+", color="#626870", ms=10, mew=1.4, zorder=3)
            for key, path in paths(run).items():
                color = COLORS[key]
                x, y = zip(*path, strict=True)
                ax.plot(x, y, color=color, lw=1.8, alpha=0.85, zorder=4)
                for start, end in pairwise(path):
                    if abs(end[0] - start[0]) + abs(end[1] - start[1]) >= 12:
                        middle = tuple((a + b) / 2 for a, b in zip(start, end, strict=True))
                        ax.annotate(
                            "",
                            xy=middle,
                            xytext=start,
                            arrowprops={"arrowstyle": "->", "color": color, "lw": 1.3},
                            zorder=4,
                        )
                ax.plot(*path[0], "s", mfc="white", mec=color, ms=8, mew=1.5, zorder=5)
                ax.plot(*path[-1], "o", color=color, ms=5.5, zorder=6)
            ax.set(xlim=(-552, 60), ylim=(0, 293), aspect="equal")
        for ax in axes[-1]:
            ax.set_xlabel("East coordinate (m)")
        fig.supylabel("North coordinate (m)")
        handles = [
            Line2D([0], [0], color=color, lw=2, label=key[-6:].replace("_", " ").title())
            for key, color in COLORS.items()
        ]
        for marker, label in [
            ("s", "Start"),
            ("o", "Final"),
            ("+", "Control final"),
            ("^", "Truck bay"),
            ("D", "Mill infeed"),
        ]:
            handles.append(
                Line2D(
                    [0],
                    [0],
                    marker=marker,
                    ls="",
                    color="#626870",
                    mfc="white" if marker == "s" else "#626870",
                    label=label,
                )
            )
        fig.legend(handles=handles, loc="outside lower center", ncols=8, frameon=False, fontsize=10)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        for suffix in (".png", ".pdf"):
            fig.savefig(args.output.with_suffix(suffix), dpi=240)
        plt.close(fig)


if __name__ == "__main__":
    main()
