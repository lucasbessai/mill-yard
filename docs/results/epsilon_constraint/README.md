# Quebec log yard: epsilon-constraint check of the weighted-sum front

Raw results behind
[the epsilon-constraint check](../../optimization.md#epsilon-constraint-check-of-the-weighted-sum-front)
in docs/optimization.md. The study covers the current fleet (heavy2+light1) on
the joint Quebec problem: three decks plus the feature-scored weights, trained
on reference days 1–3 and the peak day.

## How they were produced

```powershell
uv run python -u scripts/epsilon_constraint.py --workers 8 --save
```

1. **The alpha sweep was re-run** with alpha = 1, 0.75, 0.5, 0.25, 0.1. It used
   coordinate search with 120 designs per alpha, exactly as in
   [quebec_fleet_sweeps](../quebec_fleet_sweeps/README.md), and reproduced all five
   saved optima.
2. **Two epsilon sweeps** minimized relative wait plus 0.05 per tonne of
   shortfall, subject to relative travel <= epsilon, for epsilon = 0.90, 0.92,
   0.93, 0.94, 0.95, 0.96, 0.98, 1.00, 1.10 and 1.30. Each cap had 120 designs and
   warm-started from the best design within it in a copy of the alpha sweep's
   outcome store.
   - *Coordinate search* ranks designs by violation, then objective.
   - *OMADS 2612.1 (poll step)* treats the travel cap as a progressive barrier
     (`PB`) and the spacing and weight constraints as extreme barriers (`EB`).
3. **Validation.** Every optimum was re-scored on validation days 1–3, relative to
   the current fleet's FIFO on those days.

The run made 1 864 simulations for the alpha sweep, 4 032 for the coordinate
epsilon sweep and 2 340 for the OMADS one. It took about 45 minutes with 8
workers on 2026-12-01, on commit `fb91c54` plus the uncommitted OMADS 2612.1
upgrade and epsilon-constraint code (committed together with these files).

## Files

| File | Contents |
| --- | --- |
| `comparison.json` | Settings and the check of the reproduced alpha optima. Each alpha optimum and each epsilon solve, with its design, training point, validation point, evaluations, new simulations, reused designs and stop reason. The alpha sweep's best design within each cap. |
| `designs.csv` | Every simulated feasible design: variables, relative wait, relative travel, shortfall (t/day), which sweep found it (`alpha`, `coordinate` or `omads`), and whether it is non-dominated among the alpha sweep's designs (`alpha_front`) or among all designs (`front`). Dominance uses wait, travel and shortfall. |
| `run_log.txt` | The printed log and summary table. |
| `epsilon_check.png` | Both fronts (without shortfall), every optimum and the travel caps. Left: the whole front, with wait on a log scale. Right: zoomed on the knee. |

Wait and travel are relative to the current fleet's FIFO on the baseline layout,
per day, averaged over days.
