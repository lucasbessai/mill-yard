"""Matplotlib figures for optimization runs, saved without opening a window."""

from math import isfinite
from pathlib import Path


def _figure(**kwargs):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    return plt, *plt.subplots(layout="constrained", **kwargs)


def _save(plt, figure, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        figure.savefig(path, dpi=150)
    finally:
        plt.close(figure)
    return path


def plot_convergence(results, path):
    """Best feasible objective against unique evaluations for one or more runs.

    ``results`` maps a legend label to a SolverResult; all runs should share one
    problem so the baseline line applies to each of them.
    """
    plt, figure, axes = _figure()
    baseline = None
    for label, result in results.items():
        points = [p for p in result.history if p.best_violation == 0 and isfinite(p.best_objective)]
        axes.step(
            [p.evaluation for p in points],
            [p.best_objective for p in points],
            where="post",
            marker=".",
            label=label,
        )
        baseline = result.baseline.objective if result.baseline.feasible else baseline
    if baseline is not None:
        axes.axhline(baseline, linestyle="--", color="0.4", label="Baseline")
    axes.set(xlabel="Unique evaluations", ylabel="Best feasible objective")
    axes.grid(True, alpha=0.3)
    axes.legend()
    return _save(plt, figure, path)


def plot_layout(problem, result, path):
    """Fixed assets, loader starts, and each moved asset's incumbent path.

    Hollow diamonds mark baseline locations and stars the best layout; dashed
    rectangles show each moved asset's bounds.
    """
    from matplotlib.patches import Rectangle

    plt, figure, axes = _figure(figsize=(11, 8))
    moved = {(a.kind, a.id) for a in problem.assets}
    styles = {"stop": ("^", "Truck stops"), "pile": ("s", "Piles"), "infeed": ("D", "Infeeds")}
    for kind, (marker, label) in styles.items():
        fixed = [item for item in getattr(problem.yard, kind + "s") if (kind, item.id) not in moved]
        for index, item in enumerate(fixed):
            axes.scatter(
                item.location.x,
                item.location.y,
                marker=marker,
                color="0.55",
                s=60,
                label=f"Fixed {label.lower()}" if index == 0 else None,
            )
            axes.annotate(
                item.id, (item.location.x, item.location.y), (4, 4), textcoords="offset points"
            )
    for index, loader in enumerate(problem.initial.loaders):
        axes.scatter(
            loader.location.x,
            loader.location.y,
            marker="P",
            color="tab:orange",
            s=70,
            label="Loader starts" if index == 0 else None,
        )
    incumbents, best_so_far = [result.baseline_x], None
    for point in result.history:
        current = (point.best_violation, point.best_objective)
        if best_so_far is not None and current != best_so_far:
            incumbents.append(point.x)  # This evaluation replaced the incumbent.
        best_so_far = current
    for i, asset in enumerate(problem.assets):
        color = f"C{i}"
        xs = [x[2 * i] for x in incumbents]
        ys = [x[2 * i + 1] for x in incumbents]
        axes.plot(
            xs, ys, color=color, alpha=0.6, marker="o", markersize=4, label=f"{asset.id} path"
        )
        axes.scatter(xs[0], ys[0], marker="D", s=80, facecolors="none", edgecolors=color)
        axes.scatter(xs[-1], ys[-1], marker="*", s=160, color=color, edgecolors="black", zorder=5)
        (x0, x1), (y0, y1) = asset.x_bounds, asset.y_bounds
        axes.add_patch(
            Rectangle(
                (x0, y0), x1 - x0, y1 - y0, fill=False, linestyle="--", edgecolor=color, alpha=0.5
            )
        )
    best = result.best
    axes.set_title(
        f"Layout search ({result.method}): objective {best.objective:.4g}, "
        f"violation {best.violation:.3g}, {result.evaluations} evaluations"
    )
    axes.set(xlabel="x (m)", ylabel="y (m)")
    axes.set_aspect("equal", adjustable="datalim")
    axes.grid(True, alpha=0.2)
    axes.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
    return _save(plt, figure, path)
