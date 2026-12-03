# Quebec log yard: Pareto sweeps for six loader fleets

Raw results behind the fleet comparison in
[the Quebec findings](../README.md#fleet-pareto-sweeps). Each fleet's deck layout
and feature-scored weights were optimized jointly on the four training days, at
several Pareto weights `alpha`. Each optimum was then re-scored on the three held-out
validation days.

## How they were produced

```powershell
uv run python -u scripts/studies/fleet_pareto.py configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml `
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
| `loader_breakdown.csv` | Per loader, for each fleet's baseline design and every `alpha` optimum, on the training and validation days: travel (km/day) split into truck-to-pile carries, mill retrievals, and empty driving to the next job; tonnes delivered and jobs by job type; km per tonne. Produced by `scripts/studies/fleet_loader_breakdown.py`, which re-runs the saved designs (they are deterministic). Partial legs at the horizon count in `km_total` only. |
| `fleet_fronts.png` | The comparison figure (also in `docs/images/quebec_fleet_fronts.png`). |

## Travel by loader type

Mean per loader per day on the training days, at each fleet's `alpha = 0.5` optimum
(from `loader_breakdown.csv`). Validation days give the same picture within about 10%.

| Fleet | Type | Loaders | km per loader | t per loader | km per t | Share of km: carry / retrieval / empty |
| --- | --- | --- | --- | --- | --- | --- |
| heavy2+light1 (current) | heavy | 2 | 12.7 | 1 746 | 0.0073 | 25 / 12 / 64% |
| heavy2+light1 (current) | light | 1 | 25.1 | 1 448 | 0.0173 | 15 / 29 / 56% |
| heavy3 | heavy | 3 | 13.5 | 1 687 | 0.0080 | 19 / 15 / 66% |
| heavy4 | heavy | 4 | 9.5 | 1 280 | 0.0074 | 18 / 16 / 66% |
| heavy2+light2 | heavy | 2 | 10.2 | 1 489 | 0.0069 | 20 / 9 / 72% |
| heavy2+light2 | light | 2 | 18.4 | 1 059 | 0.0174 | 12 / 26 / 63% |
| heavy3+light1 | heavy | 3 | 9.9 | 1 341 | 0.0074 | 23 / 10 / 67% |
| heavy3+light1 | light | 1 | 19.7 | 1 081 | 0.0183 | 12 / 31 / 57% |
| heavy3+light2 | heavy | 3 | 7.3 | 1 147 | 0.0064 | 23 / 7 / 70% |
| heavy3+light2 | light | 2 | 16.2 | 830 | 0.0196 | 9 / 32 / 58% |

- **A light loader drives about twice as far as a heavy one** (16–25 km/day against
  7–14) and about 2.5 times as far per tonne moved (0.017–0.020 km/t against
  0.006–0.008), because it carries 15 t a trip instead of 35 t.
- **The policy makes the light loaders the mill feeders.** Retrieval is 26–34% of
  a light loader's travel but 7–16% of a heavy loader's; the light loader in the
  current fleet delivers about 630 t/day to the mill, a heavy one about 225 t.
  Their higher speed suits the repeated pile-to-mill runs.
- **Most travel is empty driving to the next job** (55–72% for every loader): returns
  from a deck to its bay and moves between areas, which make up most of the gap to
  the paper's 21 km/day.
- **Whether light loaders pay off depends on their running cost per km.** With
  every km weighted equally, heavy loaders win. A mixed fleet matches the travel
  cost of the all-heavy fleet it competes with when a light loader's km costs about
  **0.4–0.6** of a heavy loader's. See
  [which fleet is preferable](../README.md#which-fleet-is-preferable-and-under-what-assumptions).

Fleet labels count loaders per type. `heavy` is the 35 t, 25 km/h class (Tanguay,
Liebherr). `light` is the 40 km/h class (Volvo), whose 15 t capacity is assumed.
`heavy2+light1` is the yard's current fleet. Configuration paths in `pareto.json`
are relative to the repository root.
