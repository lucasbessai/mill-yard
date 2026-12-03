# Quebec log yard: objective landscape of the joint problem

What does the joint objective look like? Coarse slices through the baseline design show
the shape of each subsystem; fine slices through the optimum show whether it is smooth,
piecewise constant, or neither. Findings across the Quebec studies are summarized in
[the Quebec findings](../README.md#landscape-solvers-and-the-cost-weight-bound).

## How they were produced

```sh
uv run python -u scripts/studies/landscape.py --workers 11
```

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml`: the current
  fleet, three decks and the feature-scored weights, the four training days, wait and
  travel relative to FIFO at `alpha = 0.5`, shortfall price 0.05. Every point is the mean
  of the four days.
- **Coarse slices, through the baseline design:**
  - each of the four weights at 41 values in [0, 1], the other weights rescaled in their
    baseline proportions, at the baseline layout;
  - each deck coordinate at 41 values between its bounds, at the baseline weights
    (feature-scored, not FIFO as in `scripts/sweep_landscape.py`);
  - 21 × 21 grids of the truck and mill weights (inventory 0, cost the remainder) and of
    `deck_1`'s position.
- **Fine slices, through the `alpha = 0.5` optimum** of the current fleet's
  [Pareto sweep](../fleet_pareto/README.md): `stick_mill` and `stick_truck` over ±0.02 and
  `deck_1.y` and `deck_3.x` over ±10 m (161 points each), and `stick_mill` over ±0.001
  (101 points).
- **Runtime:** about 25 minutes with 11 workers on the laptop of [timing](../timing/README.md).
  Deterministic.
- **Code version:** commit `3f9f341`, recorded in each file. `git_dirty` is true because
  the results READMEs were being edited during the run; no code changed. A first run of
  the same studies (before the scripts were split into `scripts/studies/`) produced
  identical files.

## Results

**Dispatch weights (coarse).** The objective spans 0.62 to 65. Extreme weights are
catastrophic: a policy that ignores trucks or the mill, or is dominated by job cost,
starves the mill or leaves loaders idle (53 at `mill = 0`; about 65 for `cost >= 0.8`).
Near the baseline the slices are shallow but jagged: samples 0.025 apart differ by up to
0.1, and the truck slice jumps from 0.80 to 2.7 between 0.30 and 0.40. Only 14% of the
truck-mill grid improves on the baseline (0.804), and 71% of it scores above 2.

**The lowest value is on the cost-weight bound.** The cost slice falls, jaggedly, toward
`cost = 0` and is lowest exactly there: 0.623 at 0 against 0.712 at 0.025. That design
(weights 0.40, 0.60, 0, 0 at the paper's layout) beats every optimizer result on this
problem; see [cost_weight_bound](../cost_weight_bound/README.md).

**Deck coordinates (coarse).** The objective stays between 0.75 and 1.13 over the whole
box. The slices are jagged at every resolution sampled (adjacent samples 3–13 m apart
differ by a median of 0.005–0.06 and by up to 0.26), and spacing cuts each deck's feasible
range into pieces (12 of 41 `deck_3.x` values are feasible). Only 4.4% of the `deck_1`
grid improves on the paper's position, scattered rather than in a basin. Far west of its
bays `deck_1` sits on a plateau (0.88 for every `x < -200`).

**Fine slices.** The two kinds of variables behave differently:

| Slice | Points | Distinct values | Largest jump | Lowest value (offset) |
| --- | --- | --- | --- | --- |
| `stick_mill` ±0.02 | 161 | 29 | 0.077 | 0.6686 (−0.0002) |
| `stick_truck` ±0.02 | 161 | 25 | 0.250 | 0.6644 (−0.0105) |
| `deck_1.y` ±10 m | 161 | 161 | 0.063 | 0.6681 (−1 m) |
| `deck_3.x` ±10 m | 138 feasible | 138 | 0.060 | 0.6639 (−0.6 m) |
| `stick_mill` ±0.001 | 101 | 2 | 0.0003 | 0.6686 |

- **In the weights the objective is piecewise constant**: plateaus separated by jumps.
  Between switching surfaces every dispatch decision, and so the whole run, is unchanged.
- **In the deck positions it is piecewise continuous**: it drifts by about 1e-4 per
  0.125 m (travel distances change smoothly) between jumps where a decision flips.
- **The optimum is not a local minimum along every axis.** Small moves of `stick_truck` or
  `deck_3.x` reach 0.664 against 0.6686; the sweep's solve stopped on its budget.
- The `deck_3.x` slice ends at +7.5 m, where the deck comes within 30 m of bay `north-2`.

**Spacing at the optimum** (`constraints.json`): the closest pair is `deck_3`–`north-2`
at 36.8 m and the next `deck_1`–`north-1` at 39.1 m, against the 30 m minimum; the
paper's layout has 45 m. No spacing constraint is active at this budget-limited optimum.

## Files

| File | Contents |
| --- | --- |
| `sweeps.json` | Coarse slices: `policy_1d` and `layout_1d` (per weight or coordinate), `policy_2d` and `layout_2d` grids. Each point has the design, objective, feasibility and, when simulated, relative wait, travel, shortfall, unfinished trucks and per-day raw totals. |
| `fine.json` | The optimum and the five fine slices, in the same row format. |
| `run_log.txt` | The printed progress lines. |
| `constraints.json` | The 27 spacing pairs and their constraint values `30 - distance` at the baseline and at the optimum. |
