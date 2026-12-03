# Quebec log yard: SLSQP from the joint optimum and from the baseline

Does the gradient-based `slsqp` method improve the current fleet's joint optimum,
and how does it do from the baseline design? Findings across the Quebec studies are
summarized in [the Quebec findings](../README.md#other-studies).

## Setup

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml`, the
  current fleet (heavy2+light1). Nine variables: the coordinates of three decks and
  three stick-breaking weight coordinates. Four training days (reference days 1–3
  and the peak day), relative objective at `alpha = 0.5` with shortfall price 0.05.
- **Starts:**
  - *optimum*: the `alpha = 0.5` optimum of the
    [fleet Pareto sweep](../fleet_pareto/README.md) for this fleet, found by
    coordinate search. It stopped on its budget (113 designs), not by converging. It
    re-evaluates to its saved objective exactly (0.668597) before anything runs.
  - *baseline*: the yard file's deck positions and the baseline weights.
- **Solver:** `method: slsqp`, finite-difference steps (`eps`) of 0.01 and 0.05 of
  each variable's range, `maxiter: 50`, 150 unique designs per run.
- **Held-out check:** every start and result is re-scored on validation days 1–3,
  relative to FIFO on those days.

```sh
uv run --extra optimization python -u scripts/studies/slsqp_polish.py --workers 12
```

The run took about 8 minutes with 12 workers on 2026-12-02, at commit `dc256f7`.
`designs.json` records `git_dirty: true` because the results index was being edited
during the run; no code had changed since that commit. Apart from the timings, the
run is deterministic.

## Results

Lower is better. "Training" is the mean over the four training days, and "held out"
is the mean over the three validation days.

| Start | `eps` | Training objective | Held-out objective | Held-out wait / travel | Designs | Stop |
| --- | --- | --- | --- | --- | --- | --- |
| optimum | 0.01 | 0.6686 → 0.6660 (−0.4%) | 0.6636 → 0.6475 (−2.4%) | 0.357 → 0.336 / 0.970 → 0.958 | 150 | budget |
| optimum | 0.05 | 0.6686 → 0.6683 (−0.05%) | 0.6636 → 0.6634 (−0.04%) | 0.357 / 0.970 | 150 | budget |
| baseline | 0.01 | 0.8036 → 0.7500 (−6.7%) | 0.7187 → 0.7106 (−1.1%) | 0.468 → 0.461 / 0.970 → 0.960 | 38 | converged |
| baseline | 0.05 | 0.8036 → 0.7491 (−6.8%) | 0.7187 → 0.7191 (+0.06%) | 0.468 → 0.469 / 0.970 → 0.969 | 32 | converged |

For comparison, coordinate search took the same problem from 0.8036 to 0.6686 on
training (0.6636 held out) in 113 designs.

## What it shows

- **From the optimum, SLSQP barely moves on training.** With `eps = 0.05` the best
  design moved 0.2% of a range in 150 designs. With `eps = 0.01` it moved up to 4.5%
  and gained 0.0026 on training. The objective is piecewise constant in most
  variables, so finite-difference gradients are mostly zero or dominated by one
  jump.
- **The `eps = 0.01` design does better on the held-out days (−2.4%), but treat that
  as day-to-day variation.** Its held-out gain (0.016) is six times its training gain,
  so the training improvement doesn't explain it. The
  [epsilon-constraint check](../README.md#all-six-fleets) saw the same pattern: a
  0.004 training gain in relative wait came with a 0.015 held-out gain, and differences
  of this size
  across three held-out days could not be told apart from variation. Confirming it
  would need more held-out days.
- **From the baseline, SLSQP stops early.** It reports convergence after two
  iterations at about 0.75, against 0.6686 for coordinate search, having used
  32–38 of its 150 designs. With `eps = 0.05` its best design is the baseline with
  one deck moved 12 m: a point sampled for the gradient, not a step it took. Its
  training gain mostly does not carry over to the held-out days.
- **In this problem SLSQP is not a useful main solver, and as a polish it adds
  little that the training days can resolve.** More coordinate-search budget from
  the optimum is the more promising polish, since the sweep stopped on its budget.

## Files

| File | Contents |
| --- | --- |
| `results.csv` | One row per start and `eps`: training and held-out objectives, wait, travel, and shortfall; designs, simulations, iterations, stop reason, the largest move as a fraction of a variable's range, and seconds. |
| `designs.json` | The problem, saved optimum, `alpha`, shortfall price, validation days, both starts, and each run's solver settings and best design (deck positions and weights). |
| `run_log.txt` | The printed progress and held-out lines. |
