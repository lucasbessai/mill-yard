"""Verify the finished regime sweeps in runs/ and package them as results/quebec/regime_sweeps.

The last step of the regime study (after regime_sweeps.py). It reads
runs/regime-full and runs/regime-full.log, checks every sweep against the
manifest (fleets, alphas, solver, distinct days, FIFO baselines, recorded
revisions, and scores), then stages the files, draws the figures with
plot_regime_sweeps.py, writes the README, and moves the stage into place. It
refuses to overwrite an existing destination.

    uv run --locked python scripts/studies/package_regime_sweeps.py
"""

import argparse
import csv
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
SOURCE = RUNS / "regime-full"
RESULTS = ROOT / "results/quebec/regime_sweeps"
PLOT = ROOT / "scripts/studies/plot_regime_sweeps.py"
# The sweeps ran at RUNNER_REV and resumed at RESUMED_REV (which added checkpointing).
RUNNER_REV = "9006336"
RESUMED_REV = "a08f4d8"
REGIMES = ("regular", "peak")
STYLE_NOTE = "L12 Pareto Dominance and Front and L12 DMulti-MADS OMADS Running Example"


# Checkouts whose absolute paths are stripped from saved files: this one, plus the
# one the sweeps ran in (set from the manifest in main).
CHECKOUTS = [f"{ROOT}/"]
END_OF_RUN = "Saved cohort scores and Pareto results in runs/regime-full"


def relative_paths(value):
    if isinstance(value, dict):
        return {key: relative_paths(item) for key, item in value.items()}
    if isinstance(value, list):
        return [relative_paths(item) for item in value]
    if isinstance(value, str):
        for checkout in CHECKOUTS:
            value = value.removeprefix(checkout)
        return value
    return value


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj):
    path.write_text(json.dumps(relative_paths(obj), indent=2, allow_nan=False) + "\n", "utf-8")


def count_trucks(manifest, split, regime):
    return ", ".join(
        str(n) for n in sorted(day["trucks"] for day in manifest[split][regime].values())
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--destination", type=Path, default=RESULTS, help="Where to put the packaged results"
    )
    destination_dir = parser.parse_args().destination.resolve()
    if destination_dir.exists():
        parser.error(f"{destination_dir} already exists; remove it to package again")
    log = (RUNS / "regime-full.log").read_text(encoding="utf-8")
    assert END_OF_RUN in log, "Run is incomplete"
    manifest = read_json(SOURCE / "manifest.json")
    study = manifest["fleet_config"]["path"]
    if "/configs/" in study:
        CHECKOUTS.append(study[: study.index("/configs/") + 1])
    fleets = manifest["fleets"]
    alphas = ["baseline", *(str(a) for a in manifest["alphas"])]
    assert len(fleets) == 6
    assert len(alphas) == 6
    assert manifest["solver"]["budget"] == 120
    assert manifest["solver"]["method"] == "coordinate"
    days = [cohort for split in ("training", "validation") for cohort in manifest[split].values()]
    assert all(len(cohort) == 3 for cohort in days)
    assert len(set().union(*days)) == 12
    assert (
        len(
            {
                json.dumps(day["arrivals"], sort_keys=True)
                for cohort in days
                for day in cohort.values()
            }
        )
        == 12
    )

    with (SOURCE / "scores.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fields = reader.fieldnames
    groups = defaultdict(list)
    for row in rows:
        groups[row["training_regime"], row["fleet"]].append(row)
        score = 0.5 * (float(row["relative_wait"]) + float(row["relative_travel"]))
        score += 0.05 * float(row["shortfall_tonnes"])
        assert math.isclose(score, float(row["balanced_score"]), abs_tol=1e-10)
    assert set(groups) == {(regime, fleet) for regime in REGIMES for fleet in fleets}

    resumed_rev = RESUMED_REV
    files = {}
    for (regime, fleet), group in groups.items():
        assert len(group) == 18
        assert {(r["split"], r["evaluated_regime"], r["alpha"]) for r in group} == {
            (split, evaluated, alpha)
            for split, evaluated in (
                ("train", regime),
                ("held_out", "regular"),
                ("held_out", "peak"),
            )
            for alpha in alphas
        }
        (filename,) = {r["pareto_file"] for r in group}
        original = SOURCE / filename
        data = read_json(original)
        assert data["git_revision"].startswith((RUNNER_REV, resumed_rev))
        assert data["git_dirty"] is False
        assert data["problem"]["objective"]["baselines"] == {
            key: manifest["fifo_references"][key] for key in manifest["training"][regime]
        }
        assert [solve["alpha"] for solve in data["solves"]] == manifest["alphas"]
        train = {r["alpha"]: r for r in group if r["split"] == "train"}
        for point, key in zip([data["baseline"], *data["solves"]], alphas, strict=True):
            for metric in (
                "relative_wait",
                "relative_travel",
                "shortfall_tonnes",
                "unfinished_trucks",
            ):
                assert math.isclose(point[metric], float(train[key][metric]), abs_tol=1e-12)
        destination = Path(regime) / fleet / "pareto.json"
        files[destination] = (original, data)
        for row in group:
            row["pareto_file"] = destination.as_posix()

    # Plot and package into an ignored staging directory so an error leaves no partial results commit.
    stage = RUNS / "regime-package"
    stage.mkdir(exist_ok=False)
    write_json(stage / "manifest.json", manifest)
    with (stage / "scores.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for destination, (original, data) in files.items():
        target = stage / destination
        target.parent.mkdir(parents=True)
        write_json(target, data)
        target.with_name("designs.csv").write_text(
            original.with_name("designs.csv").read_text(encoding="utf-8"), "utf-8"
        )

    subprocess.run(
        [
            sys.executable,
            str(PLOT),
            str(stage),
            "--output-dir",
            str(stage),
        ],
        check=True,
    )
    for name in ("training_fronts", "held_out_transfer", "current_fleet_tradeoffs"):
        assert (stage / f"{name}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert (stage / f"{name}.pdf").read_bytes().startswith(b"%PDF-")
    # The log continues after the run (later commands append to it); keep the run only.
    run_log = log[log.index("regular training,") : log.index(END_OF_RUN) + len(END_OF_RUN)]
    (stage / "run_log.txt").write_text(run_log + "\n", "utf-8")

    selected = {
        (r["fleet"], r["evaluated_regime"], r["training_regime"]): r
        for r in rows
        if r["split"] == "held_out" and r["alpha"] == "0.5"
    }
    table = []
    for fleet in fleets:
        a, b, c, d = (selected[fleet, test, train] for test in REGIMES for train in REGIMES)
        scores = " | ".join(f"{float(r['balanced_score']):.3f}" for r in (a, b, c, d))
        shortfall = " / ".join(f"{float(r['shortfall_tonnes']):.2f}" for r in (c, d))
        table.append(f"| `{fleet}` | {scores} | {shortfall} |")
    simulations = sum(data["simulations"] for _, data in files.values())
    distinct_designs = sum(data["designs"] for _, data in files.values())
    readme = f"""# Quebec workload study: regular-only vs. peak-only training

Each of six fleets was evaluated with a layout and feature-scored dispatch policy
tuned on either regular or peak arrivals. The nine independent variables are the
six deck coordinates and three coordinates for the four dispatch weights.

| Workload | Training truck counts | Held-out truck counts |
| --- | --- | --- |
| Regular | {count_trucks(manifest, "training", "regular")} | {count_trucks(manifest, "validation", "regular")} |
| Peak | {count_trucks(manifest, "training", "peak")} | {count_trucks(manifest, "validation", "peak")} |

The study used five alpha values (1, 0.75, 0.5, 0.25, 0.1), coordinate search,
and up to 120 unique designs per alpha. All days are 840 minutes. Peak days use
2.1 times the reference arrival intensity. Peak seeds 101 and 102 augment the
checked-in peak training day. Seeds 201 through 203 are reserved for validation. Both
training groups were scored on the same regular and peak held-out days. Every
FIFO reference is computed on the original yard and original fleet for that day.
Shortfall is penalized at 0.05 per tonne. Fleet ownership costs are outside this
comparison. H denotes a heavy 35 t loader and L a light 15 t loader. The light
capacity is a model assumption. The run archived {distinct_designs:,} feasible designs across the
12 sweeps and made {simulations:,} training simulations.

## Held-out comparison at alpha = 0.5

Lower scores are better. Both values in each test cohort use the same
per-day normalization. Regular and peak columns have different reference totals.

| Fleet | Regular test, regular-trained | Regular test, peak-trained | Peak test, regular-trained | Peak test, peak-trained | Peak shortfall, regular / peak trained (t/day) |
| --- | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(table)}

## Files

- [Training Pareto fronts](training_fronts.pdf) show the sampled zero-shortfall
  front for each fleet and the design selected at alpha = 0.5.
- [Held-out transfer](held_out_transfer.pdf) shows wait, travel, and shortfall for
  the two training regimes on identical test days.
- [Current-fleet trade-offs](current_fleet_tradeoffs.pdf) shows the held-out
  positions of the five alpha optima. The figures also come as PNGs.
- [scores.csv](scores.csv) contains both validation cohorts and the training
  scores. Each fleet and regime folder contains its usual `pareto.json` and
  `designs.csv`. Validation is for the five selected designs and starting design.
- [manifest.json](manifest.json) preserves the full schedules, FIFO reference
  totals, solver settings, and source identities.

## Reproduce

Run from the repository root. Sweeps were recorded at `{RUNNER_REV}` and
`{resumed_rev}`. The second revision adds checkpointing and preserves the same
simulation, optimizer, and experiment settings.

```sh
uv run --locked python -u scripts/studies/regime_sweeps.py --workers 8 --output-dir runs/regime-full
uv run --locked python scripts/studies/plot_regime_sweeps.py runs/regime-full --output-dir runs/regime-full/figures
uv run --locked python scripts/studies/package_regime_sweeps.py
```

The Matplotlib style comes from the MECH 559 {STYLE_NOTE} notebooks.
The figures summarize simulator outcomes for three held-out days per workload.
"""
    (stage / "README.md").write_text(readme, "utf-8")
    stage.rename(destination_dir)
    print(
        f"Verified and packaged {len(groups)} sweeps and {len(rows)} comparison rows in {destination_dir}"
    )


if __name__ == "__main__":
    main()
