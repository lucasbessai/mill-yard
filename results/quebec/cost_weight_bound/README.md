# Quebec log yard: the design on the zero-cost-weight bound

The [landscape sweep](../landscape/README.md) found its lowest objective at zero cost
weight: the paper's layout with feature-scored weights (truck, mill, inventory, cost) =
(0.40, 0.60, 0, 0). Is it really better than the optimizers' results, also on held-out
days, and is it a local minimum? Findings across the Quebec studies are summarized in
[the Quebec findings](../README.md#landscape-solvers-and-the-cost-weight-bound).

## How they were produced

```sh
uv run python -u scripts/studies/cost_weight_bound.py --workers 11
```

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml` (current fleet,
  four training days, `alpha = 0.5`, shortfall price 0.05).
- **Designs scored:** the baseline, the `alpha = 0.5` optimum of the current fleet's
  [Pareto sweep](../fleet_pareto/README.md), and designs on the bound `stick_mill = 1`
  (cost weight 0), on the training days and on validation days 1–3.
- **Polish:** coordinate search (150 designs) from the bound design, on all nine
  variables and on the three weight coordinates only.
- **Runtime:** about 5 minutes with 11 workers. Deterministic apart from the timings;
  `git_revision` in each file records the code.
- **Code version:** commit `3f9f341`, recorded in each file. `git_dirty` is true because
  the results READMEs were being edited during the run; no code changed. A first run of
  the same studies (before the scripts were split into `scripts/studies/`) produced
  identical files.

## Results

Wait and travel are relative to FIFO on the same days; shortfall in t/day.

| Design | Training: f (wait / travel / shortfall) | Held out: f (wait / travel / shortfall) |
| --- | --- | --- |
| Baseline | 0.804 (0.522 / 0.985 / 1.0) | 0.719 (0.468 / 0.970 / 0) |
| Sweep optimum (`alpha = 0.5`) | 0.669 (0.395 / 0.942 / 0) | 0.664 (0.357 / 0.970 / 0) |
| **Paper layout, weights (0.40, 0.60, 0, 0)** | **0.623 (0.373 / 0.873 / 0)** | **0.617 (0.339 / 0.896 / 0)** |
| Paper layout, weights (0.30, 0.70, 0, 0) | 0.671 (0.390 / 0.952 / 0) | 0.629 (0.345 / 0.913 / 0) |
| Optimum's layout and truck weight, cost 0 | 0.657 (0.366 / 0.923 / 0.25) | 0.629 (0.322 / 0.936 / 0) |
| Optimum's layout, weights (0.40, 0.60, 0, 0) | 0.763 (0.366 / 0.935 / 2.25) | 0.617 (0.327 / 0.905 / 0) |
| Layout-sweep minimum (`deck_1.y` = 184) | 0.748 (0.508 / 0.988 / 0) | 0.726 (0.473 / 0.979 / 0) |

| Polish from the bound design | Start | Result | Held out | Designs | Stop |
| --- | --- | --- | --- | --- | --- |
| Weights only | 0.623 | 0.623 (no improvement) | 0.617 | 49 | step tolerance |
| All nine variables | 0.623 | 0.620 (`deck_3` 10 m west) | 0.630 | 137 | budget |

- **The bound design dominates the sweep optimum on both objectives**, on training and on
  the held-out days, with no shortfall. It is the best design found on this problem.
- **It is a local minimum in the weights**: coordinate search from it stopped on its step
  tolerance without improving it. The bounds `stick_mill <= 1` (cost weight 0) and
  `stick_inventory >= 0` are active.
- **Moving the decks from it does not transfer**: the nine-variable polish gains 0.003 on
  training and loses 0.013 held out, consistent with the weak layout coupling found by
  the [formulation study](../formulations/README.md).
- **The objective jumps at the bound** (0.623 at cost 0 against 0.712 at cost 0.025 in the
  landscape slice), and the combination matters: the bound weights on the optimum's
  layout leave 2.25 t/day of shortfall in training.
- **Why the optimizers missed it.** Coordinate search skips moves that would leave the
  box, and its steps from `stick_mill = 0.643` are `0.25 × 2^-k`, which never sum to the
  exact distance 0.357 to the bound; the MADS mesh behaves similarly. Because the
  objective jumps down *at* the bound, approaching it is not enough. Trial points
  projected onto the bounds, or an explicit sample of the box faces, would find it.

**Consequence for the other studies.** The [fleet](../fleet_pareto/README.md),
[epsilon](../epsilon_constraint/README.md) and [regime](../regime_sweeps/README.md) optima
are best-found designs at a fixed budget, not optima; their absolute levels are upper
bounds on what each setting can reach. Comparisons between settings were made at equal
budgets, but they have not been re-run from the bound.

## Files

| File | Contents |
| --- | --- |
| `bound_check.json` | Each scored design: variables, training objective, wait, travel and shortfall, and the same on the held-out days. |
| `polish.json` | Both polishes: start and final design (variables, decks, weights), objectives, constraint values, designs, simulations, stop reason, incumbent history, and the held-out point. |
| `run_log.txt` | The printed progress lines. |
