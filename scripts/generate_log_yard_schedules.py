"""Write 3areas_quebec truck schedules sampled from the 2010 log yard data.

Each day is one seeded sample of `mill_yard.scenarios.log_yard_2010`, so rerunning
this script rewrites identical files. Truck counts in the names are the realized
counts. The default set is the one checked into configs/truck_schedules/.

    uv run python scripts/generate_log_yard_schedules.py
"""

import argparse
from pathlib import Path

from mill_yard.scenarios.log_yard_2010 import expected_trucks, sample_arrivals, summary

# (pattern, seed, horizon, intensity, description)
DEFAULT_DAYS = (
    ("reference_day1", 1, 840.0, 1.0, "February 2010 reference rates"),
    ("reference_day2", 2, 840.0, 1.0, "February 2010 reference rates"),
    ("reference_day3", 3, 840.0, 1.0, "February 2010 reference rates"),
    ("peak_day1", 1, 840.0, 2.1, "busiest-season rates, about 140 trucks per day"),
    ("reference_morning", 4, 240.0, 1.0, "first four hours at reference rates"),
    # Held out from optimization: validate designs trained on reference_day1-3.
    ("validation_day1", 5, 840.0, 1.0, "reference rates, held out for validation"),
    ("validation_day2", 6, 840.0, 1.0, "reference rates, held out for validation"),
    ("validation_day3", 7, 840.0, 1.0, "reference rates, held out for validation"),
)


def schedule_yaml(schedule, *, seed, intensity, description):
    expected = expected_trucks(schedule.horizon, intensity)
    lines = [
        f"# Sampled 3areas_quebec day: {description}.",
        "# Source: Beaudoin, LeBel and Soussi (2012), INFOR 50(4):175-185; see",
        "# src/mill_yard/scenarios/log_yard_2010.py. Regenerate with",
        "# scripts/generate_log_yard_schedules.py (do not edit by hand).",
        f"# seed: {seed}, intensity: {intensity}, expected trucks: {expected:.1f}",
        "# Per area (trucks, tonnes): "
        + ", ".join(f"{a} {n}, {t:.0f} t" for a, (n, t) in summary(schedule).items()),
        "# Units: minutes, metres, tonnes.",
        "kind: truck_schedule",
        "schema_version: 1",
        f"horizon: {schedule.horizon:g}",
        "arrivals:",
    ]
    for a in schedule.arrivals:
        lines.append(
            f"- {{time: {a.time:g}, quantity: {a.quantity:g}, id: {a.id}, area_id: {a.area_id}}}"
        )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--out", type=Path, default=root / "configs/truck_schedules")
    args = parser.parse_args()
    for pattern, seed, horizon, intensity, description in DEFAULT_DAYS:
        schedule = sample_arrivals(seed, horizon=horizon, intensity=intensity)
        name = f"3areas_quebec__{len(schedule.arrivals):03d}trucks_{pattern}_{horizon:03.0f}min"
        path = args.out / f"{name}.yaml"
        path.write_text(
            schedule_yaml(schedule, seed=seed, intensity=intensity, description=description),
            encoding="utf-8",
        )
        print(path.relative_to(root) if path.is_relative_to(root) else path)


if __name__ == "__main__":
    main()
