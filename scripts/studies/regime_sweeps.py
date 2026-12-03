"""Jointly fit decks and dispatch weights on regular or peak Quebec schedules."""

import argparse
import csv
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.loader import load_scenario_files
from mill_yard.model.configuration import compose_scenario
from mill_yard.optimization.fleet import decompose, scenario_with_fleet
from mill_yard.optimization.pareto import held_out_baselines, pareto_sweep, validate_designs
from mill_yard.optimization.results import save_pareto
from mill_yard.scenarios.log_yard_2010 import sample_arrivals

STUDY = Path("configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml")
EXPERIMENTS = Path("configs/experiments/log_yard")
FLEETS = ("heavy2+light1", "heavy3", "heavy4", "heavy2+light2", "heavy3+light1", "heavy3+light2")
ALPHAS = (1.0, 0.75, 0.5, 0.25, 0.1)
SCORE_FIELDS = (
    "training_regime",
    "fleet",
    "alpha",
    "split",
    "evaluated_regime",
    "relative_wait",
    "relative_travel",
    "shortfall_tonnes",
    "unfinished_trucks",
    "balanced_score",
    "pareto_file",
)


def peak_days(template, seeds):
    yard, _, initial = decompose(template)
    return {
        f"peak_seed_{seed}": compose_scenario(
            yard,
            sample_arrivals(seed, horizon=840, intensity=2.1),
            initial,
            wake_mode=template.wake_mode,
            wake_interval=template.wake_interval,
        )
        for seed in seeds
    }


def describe_days(days):
    return {
        key: {
            "horizon": day.horizon,
            "trucks": len(day.arrivals),
            "sources": [asdict(source) for source in day.configuration_sources],
            "arrivals": [asdict(a) for a in day.arrivals],
        }
        for key, day in days.items()
    }


def resume_scores(output, manifest):
    """Reuse complete sweeps from a run with identical inputs and settings."""
    previous = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    manifest = json.loads(json.dumps(manifest))
    manifest["created_utc"] = previous["created_utc"]
    if previous != manifest:
        raise ValueError("The existing run uses different schedules, fleets, or solver settings")
    with (output / "scores.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    if not rows or tuple(rows[0]) != SCORE_FIELDS:
        raise ValueError("The existing score table has unexpected columns")
    counts = {}
    for row in rows[1:]:
        if len(row) != len(SCORE_FIELDS) or not (output / row[-1]).is_file():
            raise ValueError("A previous score row is incomplete or missing its Pareto file")
        key = tuple(row[:2])
        counts[key] = counts.get(key, 0) + 1
    expected = 3 * (len(manifest["alphas"]) + 1)
    if any(count != expected for count in counts.values()):
        raise ValueError("The existing score table has an incomplete sweep")
    return rows[1:], set(counts)


def save_scores(output, rows):
    pending = output / "scores.csv.tmp"
    with pending.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(SCORE_FIELDS)
        writer.writerows(rows)
    pending.replace(output / "scores.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fleets", nargs="+", default=FLEETS)
    parser.add_argument("--alphas", nargs="+", type=float, default=ALPHAS)
    parser.add_argument("--budget", type=int, default=120, help="Designs per alpha")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--training-days", type=int, choices=(1, 3), default=3)
    parser.add_argument("--output-dir", type=Path, required=True, help="Run directory")
    parser.add_argument("--resume", action="store_true", help="Skip sweeps already saved here")
    args = parser.parse_args()

    if not STUDY.is_file():
        parser.error("Run from the root of a checkout containing the MDO Quebec fleet preset")
    if args.budget < 1 or args.workers < 1 or any(not 0 <= alpha <= 1 for alpha in args.alphas):
        parser.error("Budget and workers must be positive, and alphas must lie in [0, 1]")
    if len(set(args.fleets)) != len(args.fleets) or len(set(args.alphas)) != len(args.alphas):
        parser.error("Supply distinct fleet labels and alpha values")
    if args.output_dir.exists() != args.resume:
        parser.error("Choose a new output directory or use --resume for an existing run")

    config = load_fleet_study(STUDY)
    study = config.study
    fleets = {fleet.label: fleet for fleet in study.fleets}
    if unknown := set(args.fleets) - fleets.keys():
        parser.error(f"Unknown fleet labels: {', '.join(sorted(unknown))}")
    settings = replace(
        study.settings, method="coordinate", budget=args.budget, workers=args.workers
    )
    original = study.problem
    days = original.baseline_scenarios()
    regular = {key: day for key, day in days.items() if "reference_day" in key}
    peak = {key: day for key, day in days.items() if "peak_day" in key}
    (peak_template,) = peak.values()
    if args.training_days == 1:
        regular = {key: day for key, day in regular.items() if "reference_day2" in key}
    else:
        peak.update(peak_days(peak_template, (101, 102)))
    training = {"regular": regular, "peak": peak}
    validation = {
        "regular": {
            path.stem: load_scenario_files(path).load()
            for path in sorted(
                EXPERIMENTS.glob("3areas_quebec__*trucks_validation_day*_840min.yaml")
            )
        },
        "peak": peak_days(peak_template, (201, 202, 203)),
    }
    if any(len(cohort) != args.training_days for cohort in training.values()) or any(
        len(cohort) != 3 for cohort in validation.values()
    ):
        parser.error("Expected the configured Quebec training and three regular validation days")

    # Compute each new day's FIFO reference on the original yard and fleet once.
    references = dict(original.objective.baselines)
    references.update(
        held_out_baselines(
            original,
            {
                key: day
                for cohort in (*training.values(), *validation.values())
                for key, day in cohort.items()
                if key not in references
            },
            workers=args.workers,
        )
    )
    manifest = {
        "created_utc": datetime.now(UTC).isoformat(),
        "fleet_config": asdict(config.source),
        "solver": settings.metadata(),
        "fleets": args.fleets,
        "alphas": args.alphas,
        "generated_peak_intensity": 2.1,
        "training": {key: describe_days(cohort) for key, cohort in training.items()},
        "validation": {key: describe_days(cohort) for key, cohort in validation.items()},
        "fifo_references": {key: asdict(totals) for key, totals in references.items()},
    }
    if args.resume:
        try:
            score_rows, completed = resume_scores(args.output_dir, manifest)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Resuming with {len(completed)} complete fleet/workload sweeps", flush=True)
    else:
        args.output_dir.mkdir(parents=True)
        (args.output_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", "utf-8"
        )
        score_rows, completed = [], set()
        save_scores(args.output_dir, score_rows)

    for regime, days in training.items():
        objective = replace(original.objective, baselines={key: references[key] for key in days})
        ref_problem = original.with_scenarios(days).with_objective(objective)
        regime_study = replace(study, problem=ref_problem)
        for label in args.fleets:
            if (regime, label) in completed:
                continue
            print(f"{regime} training, {label}", flush=True)
            fleet = fleets[label]
            problem = regime_study.inner(fleet)
            sweep = pareto_sweep(problem, args.alphas, settings, log=print)
            path = save_pareto(sweep, args.output_dir / regime / label, source=config.source)
            designs = [solve.point.x for solve in sweep.solves]
            cohorts = [("train", regime, (sweep.baseline, *(s.point for s in sweep.solves)))]
            for workload, examples in validation.items():
                base, points = validate_designs(
                    problem,
                    {
                        k: scenario_with_fleet(day, study.catalogue, fleet)
                        for k, day in examples.items()
                    },
                    designs,
                    workers=args.workers,
                    baselines={key: references[key] for key in examples},
                )
                cohorts.append(("held_out", workload, (base, *points)))
            for split, workload, points in cohorts:
                for alpha, p in zip(("baseline", *args.alphas), points, strict=True):
                    score_rows.append(
                        (
                            regime,
                            label,
                            alpha,
                            split,
                            workload,
                            p.relative_wait,
                            p.relative_travel,
                            p.shortfall_tonnes,
                            p.unfinished_trucks,
                            p.objective(0.5, objective.shortfall_price),
                            (path / "pareto.json").relative_to(args.output_dir),
                        )
                    )
            save_scores(args.output_dir, score_rows)
    print(f"Saved cohort scores and Pareto results in {args.output_dir}", flush=True)


if __name__ == "__main__":
    main()
