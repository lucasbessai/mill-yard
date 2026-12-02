"""Matplotlib figures for optimization runs, saved without opening a window.

Figures use the MECH559 course notebooks' style: their ``rcParams`` (font size
11, light grid) and their colour palette. The meanings follow the L12 Pareto
notebooks: grey for sampled designs, blue for the (best known) front, green for
weighted-sum results, yellow for epsilon-constraint results, and red for
problems (here, shortfall). The style applies only while a figure is drawn.
"""

from functools import wraps
from math import isfinite
from pathlib import Path

# The course notebooks' palette and plot settings.
COLORS = {
    "blue": "#1D5FA8",
    "red": "#D1495B",
    "green": "#2A9D5C",
    "yellow": "#EDAE49",
    "purple": "#7B2CBF",
    "teal": "#2A9D8F",
    "dark": "#264653",
    "sample": "#9AA0A6",
    "light": "#C9CCD1",
}
SERIES = tuple(
    COLORS[name] for name in ("blue", "red", "green", "yellow", "purple", "teal", "dark")
)
STYLE = {"font.size": 11, "figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.25}
SHORTFALL = COLORS["red"]  # Edge colour of designs that leave demand unmet.
EDGE = COLORS["dark"]


def _styled(function):
    """Draw ``function``'s figure with the course style, then restore the defaults."""

    @wraps(function)
    def wrapper(*args, **kwargs):
        import matplotlib

        matplotlib.use("Agg")
        from cycler import cycler

        with matplotlib.rc_context({**STYLE, "axes.prop_cycle": cycler(color=SERIES)}):
            return function(*args, **kwargs)

    return wrapper


def _figure(**kwargs):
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


def _edges(points):
    return [SHORTFALL if p.shortfall_tonnes > 0 else EDGE for p in points]


@_styled
def plot_convergence(results, path):
    """Best feasible objective against unique evaluations for one or more runs.

    ``results`` maps a legend label to a SolverResult; all runs should share one
    problem so the baseline line applies to each of them.
    """
    plt, figure, axes = _figure(figsize=(7.5, 4.5))
    baseline = None
    for index, (label, result) in enumerate(results.items()):
        points = [p for p in result.history if p.best_violation == 0 and isfinite(p.best_objective)]
        axes.step(
            [p.evaluation for p in points],
            [p.best_objective for p in points],
            where="post",
            lw=2,
            color=SERIES[index % len(SERIES)],
            label=label,
        )
        baseline = result.baseline.objective if result.baseline.feasible else baseline
    if baseline is not None:
        axes.axhline(baseline, linestyle="--", color=COLORS["sample"], label="baseline")
    axes.set(
        xlabel="unique evaluations",
        ylabel="best feasible objective",
        title="Best objective vs budget",
    )
    axes.legend(fontsize=9)
    return _save(plt, figure, path)


@_styled
def plot_layout(problem, result, path):
    """Fixed assets, loader starts, and each moved asset's incumbent path.

    Hollow diamonds mark baseline locations and stars the best layout; dashed
    rectangles show each moved asset's bounds.
    """
    from matplotlib.patches import Rectangle

    plt, figure, axes = _figure(figsize=(11, 8))
    moved = {(a.kind, a.id) for a in problem.assets}
    styles = {"stop": ("^", "truck stops"), "pile": ("s", "piles"), "infeed": ("D", "infeeds")}
    for kind, (marker, label) in styles.items():
        fixed = [item for item in getattr(problem.yard, kind + "s") if (kind, item.id) not in moved]
        for index, item in enumerate(fixed):
            axes.scatter(
                item.location.x,
                item.location.y,
                marker=marker,
                color=COLORS["sample"],
                s=60,
                label=f"fixed {label}" if index == 0 else None,
            )
            axes.annotate(
                item.id, (item.location.x, item.location.y), (4, 4), textcoords="offset points"
            )
    for index, loader in enumerate(problem.initial.loaders):
        axes.scatter(
            loader.location.x,
            loader.location.y,
            marker="P",
            color=COLORS["yellow"],
            edgecolors=EDGE,
            s=70,
            label="loader starts" if index == 0 else None,
        )
    incumbents, best_so_far = [result.baseline_x], None
    for point in result.history:
        current = (point.best_violation, point.best_objective)
        if best_so_far is not None and current != best_so_far:
            incumbents.append(point.x)  # This evaluation replaced the incumbent.
        best_so_far = current
    for i, asset in enumerate(problem.assets):
        color = SERIES[i % len(SERIES)]
        xs = [x[2 * i] for x in incumbents]
        ys = [x[2 * i + 1] for x in incumbents]
        axes.plot(xs, ys, "o-", ms=3, lw=1.4, color=color, label=f"{asset.id} path")
        axes.scatter(xs[0], ys[0], marker="D", s=80, facecolors="none", edgecolors=color)
        axes.scatter(xs[-1], ys[-1], marker="*", s=200, color=color, edgecolors="w", zorder=5)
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
    axes.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=9)
    return _save(plt, figure, path)


@_styled
def plot_pareto(sweep, path, validation=None):
    """Relative wait against relative travel: every design, the front, and the optima.

    Grey dots are every feasible simulated design (red edges: some shortfall). The
    blue line is the wait-travel front of the designs without shortfall; red dots
    are the full front, which also trades shortfall. Green markers are each alpha's
    optimum (weighted sums), one marker style per shortfall price. FIFO, the
    normalizer, is (1, 1); the problem's baseline design is marked separately.
    ``validation`` optionally maps the same optima to their points on held-out days
    (hollow markers, joined by arrows). The left panel shows everything (log axes
    when points span more than 20x); the right panel zooms on the optima, their
    validation points, and the baseline.
    """
    from mill_yard.optimization.pareto import non_dominated

    plt, figure, panels = _figure(ncols=2, figsize=(13, 5.5))
    points = sweep.points
    clean = non_dominated([p for p in points if p.shortfall_tonnes == 0])
    prices = list(dict.fromkeys(s.shortfall_price for s in sweep.solves))
    markers = "o^Dv"
    colors = (COLORS["green"], COLORS["yellow"], COLORS["purple"], COLORS["teal"])

    def draw(axes, labels):
        axes.scatter(
            [p.relative_wait for p in points],
            [p.relative_travel for p in points],
            s=8,
            color=COLORS["sample"],
            alpha=0.6,
            edgecolors=[SHORTFALL if p.shortfall_tonnes > 0 else "none" for p in points],
            linewidths=0.6,
            label=f"evaluated designs ({len(points)}; red edge: shortfall)",
            zorder=1,
        )
        axes.plot(
            [p.relative_wait for p in clean],
            [p.relative_travel for p in clean],
            "-",
            lw=2,
            color=COLORS["blue"],
            label=f"front without shortfall ({len(clean)})",
            zorder=2,
        )
        axes.scatter(
            [p.relative_wait for p in sweep.front],
            [p.relative_travel for p in sweep.front],
            s=16,
            color=COLORS["red"],
            label=f"non-dominated in wait, travel, shortfall ({len(sweep.front)})",
            zorder=2,
        )
        for index, price in enumerate(prices):
            solves = [s for s in sweep.solves if s.shortfall_price == price]
            axes.scatter(
                [s.point.relative_wait for s in solves],
                [s.point.relative_travel for s in solves],
                marker=markers[index % len(markers)],
                s=60,
                color=colors[index % len(colors)],
                edgecolors=EDGE,
                label=f"weighted-sum optimum per alpha (shortfall price {price:g})",
                zorder=3,
            )
            if labels:
                # One label per distinct optimum, listing every alpha that reached it.
                groups = {}
                for solve in solves:
                    groups.setdefault(solve.point.x, []).append(solve)
                for group in groups.values():
                    axes.annotate(
                        ", ".join(f"{s.alpha:g}" for s in group),
                        (group[0].point.relative_wait, group[0].point.relative_travel),
                        textcoords="offset points",
                        xytext=(6, 4),
                        fontsize=8,
                    )
        if validation:
            for solve, point in zip(sweep.solves, validation, strict=True):
                axes.annotate(
                    "",
                    (point.relative_wait, point.relative_travel),
                    (solve.point.relative_wait, solve.point.relative_travel),
                    arrowprops={"arrowstyle": "->", "color": COLORS["sample"], "lw": 0.8},
                )
            axes.scatter(
                [p.relative_wait for p in validation],
                [p.relative_travel for p in validation],
                s=60,
                facecolors="none",
                edgecolors=_edges(validation),
                label="same optima on validation days (red: shortfall)",
                zorder=3,
            )
        axes.plot(1, 1, "*", color=COLORS["yellow"], ms=16, mec="k", label="FIFO (= 1, 1)")
        axes.plot(
            sweep.baseline.relative_wait,
            sweep.baseline.relative_travel,
            "s",
            color="k",
            ms=7,
            label="baseline design",
            zorder=4,
        )
        axes.set(
            xlabel="truck wait relative to FIFO (mean over days)",
            ylabel="loader travel relative to FIFO (mean over days)",
        )

    full, zoom = panels
    draw(full, labels=False)
    for values, scale in (
        ([p.relative_wait for p in points], full.set_xscale),
        ([p.relative_travel for p in points], full.set_yscale),
    ):
        positive = [v for v in values if v > 0]
        if positive and max(positive) / min(positive) > 20:
            scale("log")
    full.set_title("All evaluated designs")
    full.legend(fontsize=8)
    draw(zoom, labels=True)
    focus = [s.point for s in sweep.solves] + list(validation or ()) + [sweep.baseline]
    for values, limits in (
        ([p.relative_wait for p in focus], zoom.set_xlim),
        ([p.relative_travel for p in focus], zoom.set_ylim),
    ):
        low, high = min(values), max(values)
        margin = 0.1 * (high - low or 1)
        limits(low - margin, high + margin)
    zoom.set_title("Optima and baseline design")
    return _save(plt, figure, path)


@_styled
def plot_fleet_fronts(sweeps, path, validations=None):
    """One wait-travel front per fleet, all relative to the reference fleet's FIFO.

    ``sweeps`` maps a fleet label to its SweepResult; ``validations`` optionally
    maps the same labels to each fleet's optima on held-out days. Left: the
    training fronts (designs without shortfall) and each fleet's optima. Right:
    the optima on the held-out days (red edges: shortfall there).
    """
    from mill_yard.optimization.pareto import non_dominated

    plt, figure, (train, held) = _figure(ncols=2, figsize=(13, 5.5))
    for index, (label, sweep) in enumerate(sweeps.items()):
        color = SERIES[index % len(SERIES)]
        clean = non_dominated([p for p in sweep.points if p.shortfall_tonnes == 0])
        train.plot(
            [p.relative_wait for p in clean],
            [p.relative_travel for p in clean],
            "-",
            lw=2,
            color=color,
            label=f"{label}: front without shortfall",
        )
        train.scatter(
            [s.point.relative_wait for s in sweep.solves],
            [s.point.relative_travel for s in sweep.solves],
            marker="o",
            s=40,
            color=color,
            edgecolors=_edges([s.point for s in sweep.solves]),
            zorder=3,
        )
        train.scatter(
            [sweep.baseline.relative_wait],
            [sweep.baseline.relative_travel],
            marker="s",
            s=50,
            color="white",
            edgecolors=color,
            linewidths=1.5,
            zorder=3,
        )
        if validations and label in validations:
            base, points = validations[label]
            held.scatter(
                [p.relative_wait for p in points],
                [p.relative_travel for p in points],
                marker="o",
                s=45,
                color=color,
                edgecolors=_edges(points),
                linewidths=[1.8 if p.shortfall_tonnes > 0 else 0.8 for p in points],
                label=label,
                zorder=3,
            )
            held.scatter(
                [base.relative_wait],
                [base.relative_travel],
                marker="s",
                s=50,
                color="white",
                edgecolors=color,
                linewidths=1.5,
                zorder=3,
            )
    # Zoom on what matters: optima, baseline designs, and FIFO. Fronts can run far
    # out (a fleet that barely moves its loaders), which would hide everything else.
    focus = [(1.0, 1.0)]
    for label, sweep in sweeps.items():
        focus += [(s.point.relative_wait, s.point.relative_travel) for s in sweep.solves]
        focus.append((sweep.baseline.relative_wait, sweep.baseline.relative_travel))
        if validations and label in validations:
            base, points = validations[label]
            focus += [(p.relative_wait, p.relative_travel) for p in (base, *points)]
    for axes in (train, held):
        for values, limits in (
            ([w for w, _ in focus], axes.set_xlim),
            ([t for _, t in focus], axes.set_ylim),
        ):
            low, high = min(values), max(values)
            margin = 0.06 * (high - low or 1)
            limits(max(0.0, low - margin), high + margin)
    for axes, title in (
        (train, "Training days: fronts and optima (hollow square: baseline design)"),
        (held, "Validation days: the same optima (red edge: shortfall)"),
    ):
        axes.plot(1, 1, "*", color=COLORS["yellow"], ms=16, mec="k", zorder=4)
        axes.set(
            title=title,
            xlabel="truck wait relative to the current fleet's FIFO",
            ylabel="loader travel relative to the current fleet's FIFO",
        )
        axes.legend(fontsize=8)
    return _save(plt, figure, path)


# Epsilon-check markers, after the L12 notebooks: weighted sum green circles,
# epsilon constraint yellow squares (and purple triangles for the OMADS variant).
_METHOD_STYLE = {
    "alpha": ("o", COLORS["green"], "weighted-sum optima (alpha)"),
    "coordinate": ("s", COLORS["yellow"], "epsilon-constraint optima (coordinate)"),
    "omads": ("^", COLORS["purple"], "epsilon-constraint optima (OMADS, PB)"),
}


def _draw_epsilon(axes, points, alpha_front, full_front, optima, epsilons, legend=True):
    axes.scatter(
        [p.relative_travel for p in points],
        [p.relative_wait for p in points],
        s=5,
        color=COLORS["sample"],
        alpha=0.5,
        label="alpha-sweep designs (any shortfall)" if legend else None,
    )
    for front, color, lw, label in (
        (alpha_front, COLORS["green"], 1.5, "front from the alpha sweep"),
        (full_front, COLORS["blue"], 2.0, "front with the epsilon sweeps"),
    ):
        clean = sorted(
            (p for p in front if p.shortfall_tonnes == 0), key=lambda p: p.relative_travel
        )
        axes.step(
            [p.relative_travel for p in clean],
            [p.relative_wait for p in clean],
            where="post",
            color=color,
            lw=lw,
            label=f"{label} (no shortfall)" if legend else None,
        )
    for label, solved in optima.items():
        marker, color, name = _METHOD_STYLE.get(label, ("D", COLORS["teal"], label))
        axes.scatter(
            [p.relative_travel for p in solved],
            [p.relative_wait for p in solved],
            marker=marker,
            s=50,
            color=color,
            edgecolors=_edges(solved),
            linewidths=[1.8 if p.shortfall_tonnes > 0 else 0.8 for p in solved],
            label=name if legend else None,
            zorder=3,
        )
    for epsilon in epsilons:
        axes.axvline(epsilon, color=COLORS["light"], linestyle=":", linewidth=1)


def _knee_zoom(optima, epsilons):
    """Travel and wait limits around the optima without shortfall near the knee."""
    good = [p for solved in optima.values() for p in solved if p.shortfall_tonnes == 0]
    least = min(p.relative_wait for p in good)
    good = [p for p in good if p.relative_wait < 1.15 * least]
    knee = min(p.relative_travel for p in good)
    # The knee is where travel stops buying wait; show 8% of travel past it.
    good = [p for p in good if p.relative_travel <= 1.08 * knee]
    wait = [p.relative_wait for p in good]
    spread = max(wait) - min(wait) or 0.02
    return (
        (0.99 * knee, 1.08 * knee),
        (min(wait) - 0.3 * spread, max(wait) + 0.5 * spread),
    )


@_styled
def plot_epsilon_check(points, alpha_front, full_front, optima, epsilons, path, zoom=None):
    """Wait against travel: the weighted-sum front against the epsilon-constraint one.

    ``points`` are the alpha sweep's designs (grey); the two fronts are drawn
    over designs without shortfall. ``optima`` maps a method label (``alpha``,
    then one per epsilon sweep) to its optima; epsilons are dotted travel caps.
    Left: the whole front (log wait). Right: ``zoom`` ((travel low, high), (wait
    low, high)), by default around the optima without shortfall.
    """
    plt, figure, (whole, detail) = _figure(ncols=2, figsize=(13, 5.2))
    for axes in (whole, detail):
        _draw_epsilon(axes, points, alpha_front, full_front, optima, epsilons, axes is whole)
        axes.set(
            xlabel="loader travel relative to FIFO (capped)",
            ylabel="truck wait relative to FIFO (minimized)",
        )
    whole.set_yscale("log")
    whole.set_xlim(min(epsilons) - 0.25, max(epsilons) + 0.05)
    whole.set_title("Whole front (dotted: travel caps; red edge: shortfall)")
    whole.legend(fontsize=8)
    zoom = zoom or _knee_zoom(optima, epsilons)
    detail.set_xlim(*zoom[0])
    detail.set_ylim(*zoom[1])
    detail.set_title("The knee, zoomed")
    return _save(plt, figure, path)


@_styled
def plot_epsilon_fleets(checks, path):
    """One zoomed knee per fleet: weighted-sum against epsilon-constraint fronts.

    ``checks`` maps a fleet label to ``(points, alpha_front, full_front, optima,
    epsilons)``, the arguments of ``plot_epsilon_check``.
    """
    count = len(checks)
    columns = min(3, count)
    rows = -(-count // columns)
    plt, figure, grid = _figure(
        nrows=rows, ncols=columns, figsize=(4.6 * columns, 3.9 * rows), squeeze=False
    )
    panels = [axes for row in grid for axes in row]
    for index, (axes, (label, check)) in enumerate(zip(panels, checks.items(), strict=False)):
        points, alpha_front, full_front, optima, epsilons = check
        _draw_epsilon(axes, points, alpha_front, full_front, optima, epsilons, index == 0)
        zoom = _knee_zoom(optima, epsilons)
        axes.set_xlim(*zoom[0])
        axes.set_ylim(*zoom[1])
        axes.set_title(label)
        axes.set(xlabel="relative travel (capped)", ylabel="relative wait")
    for axes in panels[count:]:
        axes.set_visible(False)
    figure.legend(loc="outside lower center", ncols=3, fontsize=9)
    return _save(plt, figure, path)
