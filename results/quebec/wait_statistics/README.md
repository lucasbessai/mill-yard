# Quebec log yard: per-truck waits, cycle times and travel of the cited designs

What do FIFO and each optimized dispatch design do per truck, including the tail of the
wait distribution? The relative objective uses total wait; this study reports the mean,
95th percentile and maximum wait per truck, the cycle time of completed trucks, loader
travel, shortfall and unfinished trucks, all from one script and one set of days.
Findings across the Quebec studies are summarized in
[the Quebec findings](../README.md#landscape-solvers-and-the-cost-weight-bound).

## How they were produced

```sh
uv run python -u scripts/studies/wait_statistics.py --workers 11
```

- **Designs** (current fleet), read from saved results: FIFO and the feature-scored
  baseline weights at the paper's layout; the dispatch-only optima of coordinate search
  and OMADS seeds 42, 1, 2 ([solver_comparison](../solver_comparison/README.md)); the
  joint coordinate-search optimum; the `alpha = 0.5` optimum of the
  [fleet sweep](../fleet_pareto/README.md); and the
  [cost-weight bound design](../cost_weight_bound/README.md).
- **Days:** training regular (reference days 1–3), training peak (peak day 1), and the
  three validation days. Each set pools all its trucks.
- **Wait** is time in the yard minus time being unloaded; trucks still present at the
  horizon count with their wait so far. The 95th percentile uses linear interpolation,
  as in `evaluations.metrics`. **Cycle** is time in the yard of completed trucks.
- **Code version:** commit `4c7326f`. About 1 minute with 11 workers. Deterministic.

## Results

Held-out (validation) days, 234 trucks:

| Design | Mean wait (min) | 95th pct (min) | Max (min) | Cycle (min) | Travel (km/day) | Shortfall | Unfinished/day |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FIFO | 20.6 | 48.4 | 89.1 | 27.6 | 54.8 | 0 | 2.7 |
| Feature-scored, baseline weights | 9.6 | 27.7 | 55.2 | 16.3 | 53.0 | 0 | 2.7 |
| Policy only, coordinate search | 7.0 | 22.6 | 50.5 | 13.7 | 53.3 | 0 | 2.3 |
| Policy only, OMADS seed 42 | 7.8 | 23.6 | 54.1 | 14.5 | 52.2 | 0 | 2.3 |
| Policy only, OMADS seed 1 | 7.3 | 24.0 | 45.8 | 14.0 | 52.5 | 0 | 2.3 |
| Policy only, OMADS seed 2 | 7.3 | 21.8 | 49.1 | 14.0 | 53.8 | 0 | 2.3 |
| Joint, coordinate search | 7.2 | 20.6 | 47.3 | 13.9 | 53.1 | 0 | 2.3 |
| Joint, sweep optimum (`alpha = 0.5`) | 7.3 | 24.1 | 49.3 | 14.0 | 53.2 | 0 | 2.3 |
| Bound design (0.40, 0.60, 0, 0) | **6.9** | **20.2** | **44.1** | **13.7** | **48.9** | 0 | 2.3 |

- **Every optimized design cuts mean wait by 62–66% and the 95th-percentile wait by
  50–58% against FIFO** on the held-out days, so the gain is not bought with a long tail.
  The bound design is best on every measure, including 11% less travel.
- **The optimized designs are close to each other**: 6.9–7.8 min mean wait and
  20–24 min 95th percentile, which is within what three held-out days resolve.
- **The peak day is a different regime.** FIFO waits 126 min per truck there (95th
  percentile 238) and leaves 33 trucks unfinished; the optimized designs halve the mean
  (57–61 min) and leave 10–12 unfinished, with no shortfall except the baseline weights'
  4 t. Their maximum wait is longer than FIFO's (400–540 min against 244), because FIFO
  never lets one truck fall far behind; see `wait_statistics.json`.

**FIFO per day** (the log-yard plausibility check):

| Day | Trucks | Mean wait (min) | Travel (km) | Unfinished |
| --- | --- | --- | --- | --- |
| reference day 1 | 70 | 10.4 | 44.4 | 1 |
| reference day 2 | 68 | 14.1 | 48.1 | 0 |
| reference day 3 | 73 | 17.3 | 47.6 | 2 |
| peak day 1 | 133 | 126.5 | 73.4 | 33 |
| validation day 1 | 81 | 20.5 | 57.4 | 4 |
| validation day 2 | 78 | 19.7 | 49.7 | 3 |
| validation day 3 | 75 | 21.5 | 57.4 | 1 |

FIFO never starves the mill on these days. Its travel on reference day 1 (44.4 km) splits
into 6.9 km of loaded unloading carries (bay to deck), 6.5 km of loaded retrievals (deck to
infeed), and 31.0 km of empty driving to the next job's source. (`log_yard_2010.md` groups
the empty legs to a deck with retrieval, giving 6.9 / 10.9 / 26.6 km.)

## Files

| File | Contents |
| --- | --- |
| `wait_statistics.json` | The day sets, each design's variables, pooled statistics per design and day set, FIFO statistics per day, and FIFO's travel split on reference day 1. |
| `run_log.txt` | The printed summary. |
