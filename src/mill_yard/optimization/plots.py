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


def plot_pareto(sweep, path, validation=None):
    """Relative wait against relative travel: every design, the front, and the optima.

    Grey dots are every feasible simulated design (red edges: some shortfall). The
    line is the wait-travel front of the designs without shortfall; blue dots are
    the full front, which also trades shortfall. Numbered markers are each alpha's
    optimum, one marker style per shortfall price. FIFO, the normalizer, is (1, 1);
    the problem's baseline design is marked separately. ``validation`` optionally maps the same
    optima to their points on held-out days (hollow markers, joined by arrows).
    The left panel shows everything (log axes when points span more than 20x);
    the right panel zooms on the optima, their validation points, and the baseline.
    """
    from mill_yard.optimization.pareto import non_dominated

    plt, figure, panels = _figure(ncols=2, figsize=(14, 6.5))
    points = sweep.points
    clean = non_dominated([p for p in points if p.shortfall_tonnes == 0])
    prices = list(dict.fromkeys(s.shortfall_price for s in sweep.solves))
    markers = "s^Dv"

    def draw(axes, labels):
        axes.scatter(
            [p.relative_wait for p in points],
            [p.relative_travel for p in points],
            s=10,
            color="0.75",
            edgecolors=["#c0392b" if p.shortfall_tonnes > 0 else "none" for p in points],
            linewidths=0.6,
            label=f"Evaluated designs ({len(points)}; red edge: shortfall)",
            zorder=1,
        )
        axes.plot(
            [p.relative_wait for p in clean],
            [p.relative_travel for p in clean],
            "-",
            color="#1f4e79",
            label=f"Front without shortfall ({len(clean)})",
            zorder=2,
        )
        axes.scatter(
            [p.relative_wait for p in sweep.front],
            [p.relative_travel for p in sweep.front],
            s=12,
            color="#1f4e79",
            label=f"Non-dominated in wait, travel, shortfall ({len(sweep.front)})",
            zorder=2,
        )
        for index, price in enumerate(prices):
            solves = [s for s in sweep.solves if s.shortfall_price == price]
            axes.scatter(
                [s.point.relative_wait for s in solves],
                [s.point.relative_travel for s in solves],
                marker=markers[index % len(markers)],
                s=55,
                color=f"C{index + 1}",
                edgecolors="black",
                label=f"Optimum per alpha (shortfall price {price:g})",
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
                    arrowprops={"arrowstyle": "->", "color": "0.5", "lw": 0.8},
                )
            axes.scatter(
                [p.relative_wait for p in validation],
                [p.relative_travel for p in validation],
                s=55,
                facecolors="none",
                edgecolors=["#c0392b" if p.shortfall_tonnes > 0 else "black" for p in validation],
                label="Same optima on validation days (red: shortfall)",
                zorder=3,
            )
        axes.scatter(
            [1],
            [1],
            marker="*",
            s=180,
            color="gold",
            edgecolors="black",
            label="FIFO (= 1, 1)",
            zorder=4,
        )
        axes.scatter(
            [sweep.baseline.relative_wait],
            [sweep.baseline.relative_travel],
            marker="P",
            s=110,
            color="white",
            edgecolors="black",
            label="Baseline design",
            zorder=4,
        )
        axes.set(
            xlabel="Truck wait relative to FIFO (mean over days)",
            ylabel="Loader travel relative to FIFO (mean over days)",
        )
        axes.grid(True, alpha=0.3)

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


def plot_fleet_fronts(sweeps, path, validations=None):
    """One wait-travel front per fleet, all relative to the reference fleet's FIFO.

    ``sweeps`` maps a fleet label to its SweepResult; ``validations`` optionally
    maps the same labels to each fleet's optima on held-out days. Left: the
    training fronts (designs without shortfall) and each fleet's optima. Right:
    the optima on the held-out days (red edges: shortfall there).
    """
    from mill_yard.optimization.pareto import non_dominated

    plt, figure, (train, held) = _figure(ncols=2, figsize=(14, 6.5))
    for index, (label, sweep) in enumerate(sweeps.items()):
        color = f"C{index}"
        clean = non_dominated([p for p in sweep.points if p.shortfall_tonnes == 0])
        train.plot(
            [p.relative_wait for p in clean],
            [p.relative_travel for p in clean],
            "-",
            color=color,
            label=f"{label}: front without shortfall",
        )
        train.scatter(
            [s.point.relative_wait for s in sweep.solves],
            [s.point.relative_travel for s in sweep.solves],
            marker="s",
            s=40,
            color=color,
            edgecolors=[
                "#c0392b" if s.point.shortfall_tonnes > 0 else "black" for s in sweep.solves
            ],
            zorder=3,
        )
        train.scatter(
            [sweep.baseline.relative_wait],
            [sweep.baseline.relative_travel],
            marker="P",
            s=90,
            color="white",
            edgecolors=color,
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
                edgecolors=["#c0392b" if p.shortfall_tonnes > 0 else "black" for p in points],
                linewidths=[1.8 if p.shortfall_tonnes > 0 else 0.8 for p in points],
                label=label,
                zorder=3,
            )
            held.scatter(
                [base.relative_wait],
                [base.relative_travel],
                marker="P",
                s=90,
                color="white",
                edgecolors=color,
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
        (train, "Training days: fronts and optima (+: baseline design)"),
        (held, "Validation days: the same optima (red edge: shortfall)"),
    ):
        axes.scatter([1], [1], marker="*", s=180, color="gold", edgecolors="black", zorder=4)
        axes.set(
            title=title,
            xlabel="Truck wait relative to the current fleet's FIFO",
            ylabel="Loader travel relative to the current fleet's FIFO",
        )
        axes.grid(True, alpha=0.3)
        axes.legend(fontsize=8)
    return _save(plt, figure, path)


def plot_epsilon_check(points, alpha_front, full_front, optima, epsilons, path, zoom=None):
    """Wait against travel: the weighted-sum front against the epsilon-constraint one.

    ``points`` are the alpha sweep's designs (grey); the two fronts are drawn
    over designs without shortfall. ``optima`` maps a method label (``alpha``,
    then one per epsilon sweep) to its optima; epsilons are dotted travel caps.
    Left: the whole front (log wait). Right: ``zoom`` ((travel low, high), (wait
    low, high)), by default around the optima without shortfall.
    """
    plt, figure, panels = _figure(ncols=2, figsize=(14, 6))
    markers = {"alpha": "s", "coordinate": "o", "omads": "^"}
    fronts = []
    for front, style, color, label in (
        (alpha_front, "-", "#1f4e79", "front from the alpha sweep"),
        (full_front, "--", "#c0392b", "front with the epsilon sweeps"),
    ):
        clean = sorted(
            (p for p in front if p.shortfall_tonnes == 0), key=lambda p: p.relative_travel
        )
        fronts.append((clean, style, color, label))
    for axes in panels:
        axes.scatter(
            [p.relative_travel for p in points],
            [p.relative_wait for p in points],
            s=8,
            color="0.75",
            label="alpha-sweep designs (any shortfall)",
        )
        for clean, style, color, label in fronts:
            axes.step(
                [p.relative_travel for p in clean],
                [p.relative_wait for p in clean],
                style,
                where="post",
                color=color,
                label=f"{label} (no shortfall)",
            )
        for index, (label, solved) in enumerate(optima.items()):
            axes.scatter(
                [p.relative_travel for p in solved],
                [p.relative_wait for p in solved],
                marker=markers.get(label, "D"),
                s=55,
                color=f"C{index + 1}",
                edgecolors=["#c0392b" if p.shortfall_tonnes > 0 else "black" for p in solved],
                label=f"{label} optima",
                zorder=3,
            )
        for epsilon in epsilons:
            axes.axvline(epsilon, color="0.5", linestyle=":", linewidth=0.8)
        axes.set(
            xlabel="Loader travel relative to FIFO (capped)",
            ylabel="Truck wait relative to FIFO (minimized)",
        )
        axes.grid(True, alpha=0.3)
    whole, detail = panels
    whole.set_yscale("log")
    whole.set_xlim(min(epsilons) - 0.25, max(epsilons) + 0.05)
    whole.set_title("Whole front (dotted: travel caps; red edge: shortfall)")
    whole.legend(fontsize=8)
    if zoom is None:
        good = [p for solved in optima.values() for p in solved if p.shortfall_tonnes == 0]
        good = [p for p in good if p.relative_wait < 1.5 * min(q.relative_wait for q in good)]
        travel = [p.relative_travel for p in good]
        wait = [p.relative_wait for p in good]
        zoom = (
            (min(travel) - 0.01, min(max(travel), max(epsilons)) + 0.01),
            (min(wait) - 0.01, max(wait) + 0.02),
        )
    detail.set_xlim(*zoom[0])
    detail.set_ylim(*zoom[1])
    detail.set_title("The knee, zoomed")
    return _save(plt, figure, path)
