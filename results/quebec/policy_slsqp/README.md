# Quebec log yard: SLSQP on the dispatch weights, from three starts and two steps

Does a gradient-based method work on the dispatch subsystem, and how much does it depend on
its start and finite-difference step? This repeats the archived study
([archive/quebec_policy_slsqp](../../archive/quebec_policy_slsqp/README.md)) on the current
FIFO-relative objective and training days, so its numbers compare with the other Quebec
results. Findings across the Quebec studies are summarized in
[the Quebec findings](../README.md#landscape-solvers-and-the-cost-weight-bound).

## How they were produced

```sh
uv run --extra optimization python -u scripts/studies/policy_slsqp.py --workers 3 --output-dir runs/policy-slsqp
```

- **Problem:** `policy/3areas_quebec__training4days__4weights.yaml`: the four
  feature-scored weights (three stick-breaking coordinates) at the paper's layout, the
  current fleet, the four training days, wait and travel relative to FIFO at
  `alpha = 0.5`, shortfall price 0.05. Its baseline scores 0.804, as the joint problem's
  does.
- **Starts** (truck, mill, inventory, cost): baseline (0.30, 0.45, 0, 0.25), truck-led
  (0.50, 0.30, 0.05, 0.15) and mill-led (0.20, 0.55, 0.05, 0.20).
- **Solver:** SLSQP with forward differences of `1e-4` and `1e-2` in the stick
  coordinates (which span [0, 1]), `maxiter` 20, `ftol` 1e-6, no design budget.
- **Code version:** commit `dfb7a9b`. About 7 minutes. Deterministic apart from timings.

## Results

| Start | Step | Start objective | Final objective | Iterations | Evaluations | SciPy's verdict |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 1e-4 | 0.804 | 0.763 | 2 | 14 | converged |
| baseline | 1e-2 | 0.804 | 0.764 | 2 | 22 | converged |
| truck-led | 1e-4 | 3.883 | 3.883 (no change) | 1 | 4 | converged |
| truck-led | 1e-2 | 3.883 | 0.794 | 5 | 46 | converged |
| mill-led | 1e-4 | 0.967 | 0.960 | 2 | 17 | converged |
| mill-led | 1e-2 | 0.967 | 0.954 | 2 | 22 | converged |

- **Every run reports successful convergence, and none gets below 0.76.** Pattern
  searches on the same problem reach 0.663–0.676
  ([solver_comparison](../solver_comparison/README.md)), and the bound design 0.623.
- **The truck-led start with step 1e-4 reports success without moving at all**: every
  difference quotient was zero, because the objective is flat on a plateau at that scale.
- **The result depends on the start and step.** From the truck-led start, step 1e-2 finds
  0.794 and step 1e-4 nothing; from the mill-led start both stop near 0.95–0.96.

The archived study, on the older fixed-reference objective, found the same behaviour
(two of three starts converged without improving at step 1e-4); its peak-day
generalization result does not carry over, because the current training set includes the
peak day.

## Files

| File | Contents |
| --- | --- |
| `results.csv` | One row per start and step: start and final weights and stick coordinates, objectives, iterations, evaluations, simulations, seconds, termination. |
| `history.csv` | Every unique evaluation, with the incumbent. |
| `experiment.json` | Problem metadata, starts, steps and SciPy settings. |
| `final_objectives.png`, `objective_history.png` | The script's plots. |
| `run_log.txt` | The printed progress. |
