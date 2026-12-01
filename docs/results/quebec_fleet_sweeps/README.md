# Quebec log yard: Pareto sweeps for six loader fleets

Raw results behind the fleet comparison in
[docs/optimization.md](../../optimization.md#pareto-sweep). Each fleet's deck layout
and feature-scored weights were optimized jointly on the four training days, at
several Pareto weights `alpha`. Each optimum was then re-scored on the three held-out
validation days.

## How they were produced

```powershell
uv run python -u scripts/pareto_fleets.py configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml `
  --fleets heavy2+light1 heavy3 heavy4 heavy2+light2 heavy3+light1 heavy3+light2 `
  --method coordinate --budget 120 --workers 8 `
  --validate configs/experiments/log_yard/3areas_quebec__081trucks_validation_day1_840min.yaml `
             configs/experiments/log_yard/3areas_quebec__078trucks_validation_day2_840min.yaml `
             configs/experiments/log_yard/3areas_quebec__075trucks_validation_day3_840min.yaml `
  --plot runs/pareto/quebec_fleets.png --save
```

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml`. It has
  9 variables: the coordinates of three decks and three stick-breaking weight
  coordinates. It trains on reference days 1–3 and the peak day.
- **Objective:** wait and travel relative to the **current fleet's** FIFO on the
  baseline layout, per day. The shortfall price is 0.05 per tonne.
- **Pareto weights:** `alpha` = 1, 0.75, 0.5, 0.25, 0.1, solved in that order.
- **Solver:** coordinate search with 120 designs per `alpha`, 8 workers. The run took
  about 50 minutes on 2026-12-01.
- **Code version:** commit `99b7546` plus the uncommitted work that became `c328fcd`.
  That's why `git_dirty` is true in each `pareto.json`.

The run is deterministic, so the same command on `c328fcd` reproduces these files
(apart from timestamps).

## Files

| File | Contents |
| --- | --- |
| `<fleet>/pareto.json` | The problem definition and variables, simulation counts, the baseline design, and each `alpha` optimum with its validation-day point. Also the non-dominated front and the baseline design on the validation days. |
| `<fleet>/designs.csv` | Every feasible simulated design: its variables, relative wait, relative travel, shortfall (t/day), unfinished trucks per day, and whether it is non-dominated (`front`). |
| `run_log.txt` | The printed summary table for each fleet. |
| `fleet_fronts.png` | The comparison figure (also in `docs/images/quebec_fleet_fronts.png`). |

Fleet labels count loaders per type. `heavy` is the 35 t, 25 km/h class (Tanguay,
Liebherr). `light` is the 40 km/h class (Volvo), whose 15 t capacity is assumed.
`heavy2+light1` is the yard's current fleet. Configuration paths in `pareto.json`
are relative to the repository root.
