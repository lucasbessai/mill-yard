# Quebec log yard: epsilon-constraint check of the weighted-sum front

Raw results behind
[the epsilon-constraint check](../../optimization.md#epsilon-constraint-check-of-the-weighted-sum-front)
in docs/optimization.md. The problem is the joint Quebec problem (three decks plus
the feature-scored weights), trained on reference days 1–3 and the peak day. It
is checked one fleet at a time, for all six fleets of
[quebec_fleet_sweeps](../quebec_fleet_sweeps/README.md); the cross-fleet findings
are under [All six fleets](../../optimization.md#all-six-fleets).

## Method

`scripts/epsilon_constraint.py` runs three stages for each fleet.

1. **Alpha sweep.** The script re-runs the alpha sweep with alpha = 1, 0.75, 0.5,
   0.25 and 0.1, using coordinate search with 120 designs per alpha, exactly as
   in [quebec_fleet_sweeps](../quebec_fleet_sweeps/README.md). The run is
   deterministic, so it must reproduce the saved optima, and the log reports
   whether it does.
2. **Two epsilon sweeps.** Each minimizes relative wait plus 0.05 per tonne of
   shortfall, subject to relative travel <= epsilon, for ten caps. Each cap gets
   120 designs and warm-starts from the best design within it, taken from a copy
   of the alpha sweep's outcome store. The two sweeps differ in solver:
   - **Coordinate search** ranks designs by constraint violation, then objective.
   - **OMADS 2612.1 (poll step)** treats the travel cap as a progressive barrier
     (`PB`) and the spacing and weight constraints as extreme barriers (`EB`).
3. **Validation.** Every optimum is re-scored on validation days 1–3, relative to
   the current fleet's FIFO on those days.

**Where the caps go.** By default the caps are multiples of each fleet's knee:
0.975, 0.995, 1.005, 1.015, 1.03, 1.04, 1.06, 1.08, 1.2 and 1.4. The knee is the
least travel among the alpha sweep's designs that have no shortfall and wait at
most 1.5 times the least wait. The wait condition matters: without it, a design
that barely moves the loaders would count as the knee. The first check, on
heavy2+light1, used the absolute caps 0.90–1.30 around its knee at 0.924; the
multiples above reproduce that grid.

## Running it

The run is deterministic, so any machine produces the same files, apart from
timing. It runs on the CPU (SimPy); a GPU doesn't help. Set `--workers` to about
the number of physical cores. With 8 workers, each fleet takes 35–60 minutes.

```powershell
uv sync --all-extras --group dev
# Re-run some fleets (all five non-current fleets took about 4 hours with 8 workers):
uv run python -u scripts/epsilon_constraint.py `
  --fleets heavy3 heavy4 heavy2+light2 heavy3+light1 heavy3+light2 --workers 8 --save `
  | Tee-Object runs/epsilon_fleets_log.txt
# Redraw every saved fleet's figure, fleet_knees.png and summary.csv (no simulation):
uv run python scripts/epsilon_constraint.py --summary
```

`--save` writes each fleet's folder as soon as that fleet finishes, then runs
the summary. To split the work across machines, give each one different
`--fleets` and copy the folders together before running `--summary`.

## Files

Each fleet's results are in `<fleet>/`:

| File | Contents |
| --- | --- |
| `comparison.json` | Settings, the knee and the caps, and the check against the saved alpha optima. Each alpha optimum and each epsilon solve, with its design, training point, validation point, evaluations, new simulations, reused designs and stop reason. The alpha sweep's best design within each cap. |
| `designs.csv` | Every simulated feasible design: its variables, relative wait, relative travel, shortfall (t/day), which sweep found it (`alpha`, `coordinate` or `omads`), and whether it is non-dominated among the alpha sweep's designs (`alpha_front`) or among all designs (`front`). Dominance uses wait, travel and shortfall. |
| `epsilon_check.png` | Both fronts (designs without shortfall), every optimum and the travel caps. Left: the whole front, with wait on a log scale. Right: a zoom on the knee. |
| `run_log.txt` | The printed log for that fleet. |

`--summary` also writes two files across fleets:

| File | Contents |
| --- | --- |
| `fleet_knees.png` | Each fleet's knee, zoomed, in one figure. |
| `summary.csv` | One row per fleet, with the columns listed below. |

`summary.csv` columns:
- **Run checks:** the reproduced alpha optima.
- **Front shape:** the knee travel, the least wait, the least wait and least travel found below the knee, and the ranges of the alpha optima.
- **Weighted sum:** the number of non-dominated points without shortfall, how many of them a weighted sum can reach (`supported`), and the largest wait gap to the convex hull near the knee.
- **Training gains:** the largest wait gain of an epsilon solve over the alpha sweep's best design within the same cap (caps at or above the knee only), and the largest gain of any design over an alpha optimum at no more travel.
- **Validation:** the ranges for designs near the knee.

Wait and travel are relative to the current fleet's FIFO on the baseline layout,
per day, averaged over days. With 8 workers on 2026-12-01, heavy2+light1 took
about 45 minutes (8 236 simulations), and the other five fleets took 37–61 minutes
each (7 292–8 152 simulations).
