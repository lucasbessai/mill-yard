"""Render the Quebec regime study in the MECH 559 L12 Matplotlib style."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

plt.rcParams.update({"font.size": 11, "figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.25})
BLUE, RED, GREEN, GOLD, PURPLE, TEAL = (
    "#1D5FA8",
    "#D1495B",
    "#2A9D5C",
    "#EDAE49",
    "#7B2CBF",
    "#007C83",
)
GREY = "#9AA0A6"
REGIMES = ("regular", "peak")
TRAIN_COLORS = {"regular": BLUE, "peak": PURPLE}
FLEET_NAMES = {
    "heavy2+light1": "2H + 1L (current)",
    "heavy3": "3H",
    "heavy4": "4H",
    "heavy2+light2": "2H + 2L",
    "heavy3+light1": "3H + 1L",
    "heavy3+light2": "3H + 2L",
}
FLEET_COLORS = dict(zip(FLEET_NAMES, (BLUE, RED, GREEN, GOLD, PURPLE, TEAL), strict=True))
METRICS = (
    ("relative_wait", "Truck wait / FIFO", 1),
    ("relative_travel", "Loader travel / FIFO", 1),
    ("shortfall_tonnes", "Mill shortfall (t/day)", 0),
)


def save(figure, output, name):
    for extension in ("png", "pdf"):
        figure.savefig(output / f"{name}.{extension}", dpi=240, bbox_inches="tight")
    plt.close(figure)


def plot_training(root, output, fleets, manifest, selected, alpha):
    figure, axes = plt.subplots(1, 2, figsize=(11.8, 5.0), sharex=True, sharey=True)
    figure.subplots_adjust(left=0.09, right=0.98, bottom=0.22, top=0.85, wspace=0.12)
    figure.suptitle("Joint layout and dispatch trade-offs by training workload", fontsize=15)
    fleet_handles = []
    for ax, regime in zip(axes, REGIMES, strict=True):
        counts = sorted(day["trucks"] for day in manifest["training"][regime].values())
        ax.set_title(f"{regime.capitalize()} training ({', '.join(map(str, counts))} trucks/day)")
        ax.set_xlabel("Loader travel / FIFO")
        ax.plot(1, 1, "kx", ms=8, mew=1.8, zorder=6)
        for fleet in fleets:
            row = selected["train", regime, regime, fleet]
            color = FLEET_COLORS[fleet]
            with (root / row["pareto_file"]).with_name("designs.csv").open(newline="") as source:
                coords = sorted(
                    {
                        (float(p["relative_travel"]), float(p["relative_wait"]))
                        for p in csv.DictReader(source)
                        if p["front"] == "True" and float(p["shortfall_tonnes"]) == 0
                    }
                )
            if coords:
                x, y = zip(*coords, strict=True)
                ax.plot(x, y, "o-", color=color, lw=1.6, ms=3, alpha=0.9)
            ax.plot(
                float(row["relative_travel"]),
                float(row["relative_wait"]),
                "s",
                color=color,
                markerfacecolor="white" if float(row["shortfall_tonnes"]) > 0 else color,
                ms=7,
                mew=1.3,
                zorder=5,
            )
            if regime == REGIMES[0]:
                fleet_handles.append(
                    Line2D([0], [0], color=color, marker="o", ms=4, label=FLEET_NAMES[fleet])
                )
    axes[0].set_ylabel("Truck wait / FIFO (symlog)")
    axes[0].set_yscale("symlog", linthresh=0.1)
    axes[0].set_ylim(bottom=0)
    figure.legend(
        handles=fleet_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.068),
        ncol=len(fleets),
        frameon=False,
    )
    figure.text(
        0.5,
        0.052,
        rf"Lines: zero-shortfall sampled fronts. Squares: $\alpha = {alpha:g}$; open if shortfall > 0. X: FIFO.",
        ha="center",
        fontsize=9,
    )
    save(figure, output, "training_fronts")


def plot_transfer(output, fleets, selected, alpha):
    figure, axes = plt.subplots(2, 3, figsize=(11.8, 6.5), sharex="col", sharey=True)
    figure.subplots_adjust(left=0.15, right=0.98, bottom=0.16, top=0.86, wspace=0.10, hspace=0.30)
    figure.suptitle(
        rf"How the designs transfer to held-out days ($\alpha = {alpha:g}$)", fontsize=15
    )
    for index, regime in enumerate(REGIMES):
        for column, (metric, title, reference) in enumerate(METRICS):
            ax = axes[index, column]
            ax.axvline(reference, color="black", ls=":", lw=1, alpha=0.65)
            for y, fleet in enumerate(fleets):
                regular, peak = (
                    float(selected["held_out", trained, regime, fleet][metric])
                    for trained in REGIMES
                )
                ax.plot([regular, peak], [y, y], color=GREY, lw=1.6, zorder=2)
                ax.plot(regular, y, "o", color=BLUE, ms=8, zorder=3)
                ax.plot(peak, y, "D", color=PURPLE, mfc="white", mew=1.5, ms=5.5, zorder=4)
            ax.grid(axis="y", visible=False)
            ax.set_yticks(range(len(fleets)), [FLEET_NAMES[fleet] for fleet in fleets])
            if index == 0:
                ax.set_title(title)
            if column == 0:
                ax.set_ylabel(f"{regime.capitalize()} test days")
    axes[0, 0].invert_yaxis()
    handles = [
        Line2D([0], [0], color=BLUE, marker="o", ls="", label="Regular-trained"),
        Line2D(
            [0], [0], color=PURPLE, marker="D", mfc="white", mew=1.5, ls="", label="Peak-trained"
        ),
        Line2D([0], [0], color="black", ls=":", label="FIFO ratios / zero shortfall"),
    ]
    figure.legend(
        handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.045), ncol=3, frameon=False
    )
    save(figure, output, "held_out_transfer")


def plot_current_fleet(output, rows, alpha):
    figure, axes = plt.subplots(1, 2, figsize=(10.6, 4.8), sharex=True, sharey=True)
    figure.subplots_adjust(left=0.10, right=0.98, bottom=0.28, top=0.84, wspace=0.12)
    figure.suptitle("Current fleet: held-out designs across objective weights", fontsize=15)
    for ax, regime in zip(axes, REGIMES, strict=True):
        ax.set_title(f"{regime.capitalize()} test days")
        ax.set_xlabel("Loader travel / FIFO")
        ax.plot(1, 1, "kx", ms=8, mew=1.8, zorder=6)
        for row in rows:
            if row["evaluated_regime"] != regime:
                continue
            color = TRAIN_COLORS[row["training_regime"]]
            marker = "s" if float(row["alpha"]) == alpha else "o"
            ax.plot(
                float(row["relative_travel"]),
                float(row["relative_wait"]),
                marker,
                color=color,
                markerfacecolor="white" if float(row["shortfall_tonnes"]) > 0 else color,
                ms=8 if marker == "s" else 5,
                mew=1.4,
                zorder=5 if marker == "s" else 3,
            )
    axes[0].set_ylabel("Truck wait / FIFO")
    max_wait = max(float(row["relative_wait"]) for row in rows)
    if max_wait > 4:
        axes[0].set_yscale("symlog", linthresh=1)
        ticks = [t for t in (0, 0.25, 0.5, 0.75, 1, 2, 5, 10, 20, 50) if t <= max_wait]
        axes[0].set_yticks(ticks, labels=[f"{t:g}" for t in ticks])
        axes[0].set_ylabel("Truck wait / FIFO (symlog)")
    axes[0].set_ylim(bottom=0)
    handles = [
        Line2D([0], [0], color=color, marker="o", ls="", label=f"{key.capitalize()}-trained")
        for key, color in TRAIN_COLORS.items()
    ]
    handles += [Line2D([0], [0], color="black", marker="x", ls="", label="FIFO")]
    figure.legend(
        handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.07), ncol=3, frameon=False
    )
    figure.text(
        0.5,
        0.055,
        rf"Squares mark $\alpha = {alpha:g}$; open markers have mill shortfall.",
        ha="center",
        fontsize=9,
    )
    save(figure, output, "current_fleet_tradeoffs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path, help="Directory with manifest.json and scores.csv")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--alpha", type=float, default=0.5)
    args = parser.parse_args()

    manifest = json.loads((args.study / "manifest.json").read_text(encoding="utf-8"))
    fleets = manifest["fleets"]
    with (args.study / "scores.csv").open(encoding="utf-8", newline="") as source:
        rows = [row for row in csv.DictReader(source) if row["alpha"] != "baseline"]
    selected = {
        (row["split"], row["training_regime"], row["evaluated_regime"], row["fleet"]): row
        for row in rows
        if float(row["alpha"]) == args.alpha
    }
    if len(selected) != 6 * len(fleets):
        parser.error("The study needs all training and held-out rows for the selected alpha")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    plot_training(args.study, args.output_dir, fleets, manifest, selected, args.alpha)
    plot_transfer(args.output_dir, fleets, selected, args.alpha)
    if current := [r for r in rows if r["fleet"] == "heavy2+light1" and r["split"] == "held_out"]:
        plot_current_fleet(args.output_dir, current, args.alpha)


if __name__ == "__main__":
    main()
