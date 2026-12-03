# Quebec log yard: solvers compared on the joint problem at the same budget

How do coordinate search, OMADS (three seeds, with and without a search step) and SLSQP
compare on the full nine-variable joint problem when each gets the same budget from the
same start? Findings across the Quebec studies are summarized in
[the Quebec findings](../README.md#landscape-solvers-and-the-cost-weight-bound).

## How they were produced

```sh
uv run --extra optimization python -u scripts/studies/solver_comparison.py \
    --runs cs policy layout slsqp --workers 11
# The OMADS runs poll one design at a time, so they ran side by side, 3 workers each:
uv run --extra optimization python -u scripts/studies/solver_comparison.py --runs omads42 --workers 3
uv run --extra optimization python -u scripts/studies/solver_comparison.py --runs omads1 --workers 3
uv run --extra optimization python -u scripts/studies/solver_comparison.py --runs omads2 --workers 3
uv run --extra optimization python -u scripts/studies/solver_comparison.py --runs mads42 --workers 3
```

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml` (current fleet,
  four training days, `alpha = 0.5`, shortfall price 0.05), from the baseline design.
- **Budget:** 150 unique designs per run (each is four simulated days).
- **Solvers:** coordinate search (exhaustive poll, initial step 25% of each range);
  OMADS 2612.1 poll step (`ORTHO 2N`, opportunistic, initial frame 20%, seeds 42, 1, 2);
  OMADS with a Latin hypercube search step (seed 42); SLSQP with forward differences
  (`eps` 1% of each range, `maxiter` 50). The policy-only and layout-only runs are
  coordinate search on one block with the other at the baseline.
- **Held-out check:** each result re-scored on validation days 1–3.
- **Runtime:** under 10 minutes on the laptop of [timing](../timing/README.md).
  Deterministic apart from the timings.
- **Code version:** commit `e78cc49`, recorded in each file. `git_dirty` is true because
  the results READMEs were being edited during the run; no code changed. A first run of
  the same studies (before the scripts were split into `scripts/studies/`) produced
  identical files.

## Results

Lower is better; the baseline design scores 0.804 on training and 0.719 held out.

| Run | Training | Wait | Travel | Held out | Designs | Simulations | Iterations | Stop | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `cs` coordinate search | 0.673 | 0.394 | 0.952 | 0.660 | 137 | 452 | 10 | budget | 87 |
| `omads42` OMADS poll | 0.729 | 0.508 | 0.951 | 0.753 | 150 | 376 | 11 | budget | 295 |
| `omads1` OMADS poll | **0.661** | 0.377 | 0.944 | **0.659** | 150 | 344 | 11 | budget | 271 |
| `omads2` OMADS poll | 0.715 | 0.395 | 1.034 | 0.705 | 150 | 404 | 13 | budget | 315 |
| `mads42` OMADS + search | 0.716 | 0.420 | 1.011 | 0.707 | 150 | 336 | 10 | budget | 296 |
| `slsqp` SLSQP | 0.750 | 0.520 | 0.980 | 0.711 | 38 | 152 | 2 | converged | 53 |
| `policy` (weights only) | 0.676 | 0.405 | 0.947 | 0.659 | 66 | 264 | 14 | step tolerance | 54 |
| `layout` (decks only) | 0.770 | 0.517 | 0.997 | 0.727 | 149 | 564 | 14 | budget | 109 |

- **The coordinate-search, policy-only and layout-only runs reproduce the
  [formulation study](../formulations/README.md) exactly** (0.673, 0.676, 0.770), and the
  SLSQP run reproduces [slsqp_polish](../slsqp_polish/README.md) (0.750).
- **OMADS is strongly seed-dependent here.** The three poll-only runs differ only in their
  random directions and end at 0.661, 0.715 and 0.729: the best result and two of the
  worst. On a plateau-ridden objective, which plateau a direction finds first decides where
  the search goes. A search step did not help at this budget (0.716).
- **Coordinate search is deterministic and competitive.** It came within 0.012 of the best
  OMADS run on training and 0.001 held out, in about a third of the wall-clock time,
  because each poll's 18 designs run as one parallel batch.
- **SLSQP declares convergence after two iterations, 0.08 above the pattern searches.**
  Its finite differences are taken across plateaus and jumps.
- **All runs approach the cost-weight bound without reaching it**: the better runs end with
  `stick_mill` at 0.955 (coordinate search) or 0.997 (OMADS seeds 1 and 2), cost weight
  0.002–0.03. The design on the bound scores 0.623; see
  [cost_weight_bound](../cost_weight_bound/README.md).

The OMADS runs shared the machine (three workers each), so their wall-clock times are
longer than they would be alone; simulations and results do not depend on that.

## Files

| File | Contents |
| --- | --- |
| `<run>.json` | Solver settings, the free variables, baseline and best objective, relative wait, travel and shortfall, the best design (variables, deck positions, weights) and its 27 spacing constraint values, designs, simulations, iterations, stop reason, seconds, the full incumbent history, and the held-out point. |
| `run_log.txt` | The printed progress lines. |
