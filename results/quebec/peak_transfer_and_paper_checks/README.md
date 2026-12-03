# Quebec log yard: peak-day transfer, queue rules against the paper, and truck-time value

Three quick checks on the existing Quebec results. None of them runs an optimizer.

- **(a)** The 30 optima from the [fleet sweeps](../fleet_pareto/README.md) are re-scored on the [regime study](../regime_sweeps/README.md)'s held-out peak days.
- **(b)** The paper's queue rules are compared with FIFO and the optimized policy.
- **(c)** Truck time is valued at the paper's rate.

The source is Beaudoin, LeBel and Soussi (2012), *INFOR* 50(4):175–185.

Run from the repository root. It takes about 70 s with 10 workers, and the run is deterministic:

```sh
uv run --locked python -u scripts/studies/peak_transfer_and_paper_checks.py --out results/quebec/peak_transfer_and_paper_checks --workers 10
```

The results were recorded on 2026-12-02 on branch `results/quebec-quick-additions` (base `8d197dc`).

**Checks (`checks.json`):**
- FIFO references recomputed on the six validation days match the regime study's `manifest.json` exactly.
- Re-scoring the 30 fleet-sweep optima on the regular validation days reproduces the saved `pareto.json` validation points exactly, with a difference of 0.

All scores below use the regime study's normalization: per day, relative to FIFO with the current fleet on the original layout. Balanced score is `0.5·wait + 0.5·travel + 0.05·shortfall(t)`, and lower is better. Peak validation days are seeds 201–203 at 2.1× arrival intensity, the same three days the regime study used.

## (a) Fleet-sweep optima on held-out peak days

The fleet sweeps trained on 3 regular days plus 1 peak day ("mixed"). The table compares it with the regime study's regular-only and peak-only designs on the **same** held-out days, at α = 0.5. Each cell is score (wait / travel / shortfall in t/day).

| Fleet | Test days | Regular-only | Mixed (fleet sweeps) | Peak-only |
|---|---|---|---|---|
| 2H+1L (current) | regular | 1.257 (0.33/0.93/12.6) | **0.664** (0.36/0.97/0.0) | 0.798 (0.41/1.19/0.0) |
| 2H+1L (current) | peak | 28.22 (0.30/0.98/551.6) | 1.036 (0.50/1.07/5.1) | **0.781** (0.47/1.09/0.0) |
| 3H | regular | **0.488** | 0.526 | 0.965 |
| 3H | peak | 4.359 (…/75.7) | 0.900 (…/6.0) | **0.727** (…/1.3) |
| 4H | regular | **0.371** | 0.411 | 0.472 |
| 4H | peak | **0.479** (…/0.0) | 0.481 (…/0.0) | 0.662 (…/3.7) |
| 2H+2L | regular | 0.582 | **0.578** | 0.600 |
| 2H+2L | peak | 13.49 (…/257.1) | **0.673** (…/0.0) | 0.689 (…/0.0) |
| 3H+1L | regular | **0.494** | 0.497 | 0.517 |
| 3H+1L | peak | 1.529 (…/18.5) | 1.217 (…/12.4) | **0.596** (…/0.0) |
| 3H+2L | regular | **0.497** | 0.520 | 0.503 |
| 3H+2L | peak | 2.641 (…/41.6) | 1.714 (…/22.3) | **0.596** (…/0.0) |

**Findings:**
- **One peak day in training does most of the protecting.** Mixed-trained designs never fail the way regular-only ones do on peak days. Current fleet: 5 t/day of shortfall instead of 552, and a score of 1.04 instead of 28.2.
- **They still don't hold zero shortfall on unseen peak days.** At α = 0.5 they leave 0–22 t/day, which is up to 1.8% of the 1,260 t/day demand.
  - On the peak day it trained on, the current-fleet optimum had zero shortfall.
  - On new peak days it has 5.1 t/day.
  - So one peak day is not enough to generalize.
  - Shortfall also varies a lot between near-identical α optima (3H+2L: 35, 20, 22, 0, 3 t/day). This is the plateau and jump behaviour again.
- **Transfer is asymmetric.**
  - Peak-trained designs lose only a little on regular days (worst case 3H: 0.965 against 0.488).
  - Regular-trained designs starve the mill on peak days in 5 of 6 fleets.
  - Judged by each fleet's worse cohort, peak-only training is best in 3 fleets and mixed in 2. Regular-only and mixed tie for 4H.
  - **Slide message: train on the hard days.**
- **On regular days the three regimes are close.** Scores are within about 0.1 except for 3H's peak-trained design and the current fleet. For the current fleet, mixed training is best because the regular-only design starves the mill on the busier validation days.
- Full table, all α values: `a_experiment1_optima_on_peak_validation.csv`.

## (b) Queue heuristics against the paper's findings (current fleet, original layout)

All policies are pooled per truck over each cohort. The three operator rules use `configs/policies/fifo.yaml`. "Cycle" is time in the yard for completed trucks: arrival to departure, including service. The paper's cycle time also includes scale crossings and driving, which the model omits.

| Days | Policy | Wait (min/truck) | Cycle (min/truck) | Travel (km/day) | Shortfall (t/day) |
|---|---|---|---|---|---|
| Training, regular (3) | FIFO | 14.0 | 20.5 | 46.7 | 0 |
| | Empty-queue-first | 10.7 (−24%) | 17.2 (**−16%**) | 44.2 (**−5%**) | 0 |
| | Longest-queue-first | 12.0 (−14%) | 18.6 (−9%) | 47.0 (+0.5%) | 0 |
| | Feature-scored start | 7.2 (−49%) | 13.6 (−34%) | 46.1 (−1%) | 0 |
| | Joint optimum, α = 0.5 | 5.1 (−64%) | 11.5 (−44%) | 43.6 (−7%) | 0 |
| Validation, regular (3) | FIFO | 20.6 | 27.6 | 54.8 | 0 |
| | Empty-queue-first | 18.7 (−9%) | 25.4 (**−8%**) | 52.4 (**−4%**) | 0 |
| | Longest-queue-first | 21.9 (+7%) | 29.1 (+5%) | 55.2 (+1%) | 0 |
| | Feature-scored start | 9.6 (−53%) | 16.3 (−41%) | 53.0 (−3%) | 0 |
| | Joint optimum, α = 0.5 | 7.3 (−64%) | 14.0 (−49%) | 53.2 (−3%) | 0 |
| Peak validation (3) | FIFO | 126 | 133 | 73.4 | 0 |
| | Empty-queue-first | 123 (−3%) | 125 (−6%) | 64.0 (−13%) | 0 |
| | Joint optimum, α = 0.5 | 64 (−50%) | 66 (−50%) | 78.3 (+7%) | 5.1 |

Paper (Beaudoin et al. 2012, 12 scenarios × 30 replications): empty-queue-first beat FIFO by 14.6% in cycle time (5.04 min) and **18.4% in travel**. Longest-queue-first's cycle time was significantly different from FIFO's in 8 of 12 scenarios. The paper's means imply it was about 7% better. Its travel showed no significant difference in 10 of 12.

**Findings:**
- **The model reproduces the direction of the paper's result.**
  - Empty-queue-first beats FIFO on cycle time, wait, and travel on every cohort.
  - Its cycle-time gain on the training days (−16%) matches the paper's −14.6%.
  - Longest-queue-first matches the paper on travel (no change). Its cycle-time effect is mixed: −9% on the training days and −6 to −11% on peak days, but +5% on the validation days. The paper found it modestly better than FIFO in most scenarios.
- **The travel saving is smaller on regular days** (−4 to −5% against −18%). The model's extra empty driving between areas probably dilutes it: FIFO drives 44–55 km/day against the paper's 21. On peak days the travel saving is 13%, and 24% on the training peak day.
- **The optimized policy far outperforms the paper's best heuristic.** On held-out regular days it cuts wait by 64% and cycle time by 49%, against about 9% and 8% for empty-queue-first.

## (c) Value of truck time at the paper's $150 per truck-hour

The value is computed from saved **wait** minutes, which is the avoidable part of yard time. The cycle-based figure differs by less than $2 per truck.

| Days | Policy | Saved per truck vs FIFO | Saved per day vs FIFO | FIFO's wait cost per day |
|---|---|---|---|---|
| Training, regular | Empty-queue-first | $8.29 | $583 | $2,458 |
| | Joint optimum, α = 0.5 | **$22.23** | **$1,564** | |
| Validation, regular | Empty-queue-first | $4.69 | $366 | $4,008 |
| | Joint optimum, α = 0.5 | **$33.10** | **$2,581** | |

**Context and caveats:**
- The paper estimated **$12.50 per truck** (about $95k a year) for empty-queue-first.
- In this model, empty-queue-first saves $5–8 per truck, and the joint optimum saves $22–33 per truck, which is 2–3 times the paper's heuristic.
- The model is uncalibrated: travel is about 2× the paper's, and the model has no overtime, breaks, or truck driving.
- Treat these as order-of-magnitude figures.
- Peak-day dollar figures are omitted, because FIFO leaves about 40 trucks unfinished at the horizon.

## Files

- [`scripts/studies/peak_transfer_and_paper_checks.py`](../../../scripts/studies/peak_transfer_and_paper_checks.py) is the script.
- `run_log.txt` is the printed log.
- `checks.json` holds the two reproduction checks.
- `a_experiment1_optima_on_peak_validation.csv` has the 6 fleets × (baseline + 5 α) × 2 test cohorts.
- `b_policies_absolute_per_day.csv` has the per-day absolute metrics: 5 policies × 10 days.
- `b_c_policy_summary.csv` has the pooled cohort summary with changes against FIFO and dollar values.
