# Where earlier branch code went

The optimization code was first written on two team branches, `jessica-inbound` and
`ben-dev`, then restructured into the current packages on `feature/mdo`. This note maps
the old modules and scripts to their replacements, for anyone looking for code they
remember from those branches. A new contributor doesn't need it.

A third branch, `feature-mdo-smoothness`, holds an earlier policy study (tuned FIFO,
MADS, and SLSQP with a fixed-reference objective). Its results are archived in
[results/archive/quebec_policy_slsqp/](../results/archive/quebec_policy_slsqp/README.md),
and its SLSQP runner became `scripts/studies/policy_slsqp.py`.


## `jessica-inbound`

- `optimization/objective.py` moved to `evaluations/objective.py`, unchanged.
- `policies/optimizable.py` was replaced by the existing `feature-scored` policy,
  whose mill feature does not reward slower loaders. The branch's four-weight setup is now
  `configs/optimization/feature_scored__4trainable_weights.yaml`.
- `optimization/optimizer.py` was split:
  - stick breaking moved to `FeatureWeightSpace`;
  - caching and budget moved to `CachedProblem`;
  - OMADS and differential evolution moved to their own solver modules;
  - batch mode is a policy problem with several experiments.
- `scripts/optimize_policy.py` became `mill-yard optimize` and
  `scripts/compare_optimizers.py`.
- `scripts/study_dispatch_policy.py` was split:
  - its redistribution sweep became `scripts/sweep_policy_weights.py`;
  - its before/after operating comparison is in `optimization.json`, whose baseline
    and best `details` hold every scenario's outcomes.
- `default_traffic_paths` was removed; the six traffic cases are listed in
  `policy/1area_shared__traffic6__4weights.yaml`.

## `ben-dev`

- `layouts/` became `optimization/layout.py` (the problem) and
  `optimization/coordinate_search.py` (the solver, now usable on any problem).
- `configs/layout_optimization/` became `configs/optimization/layout/`. Those
  files now use `kind`, strict keys, an experiment reference, and the yard's own
  coordinates as the baseline (the old `initial` field matched them).
- `optimize-layout` became `mill-yard optimize`. The trajectory plot became
  `--layout-plot`.
- `searchtree/` was removed (see the lessons in [tree_search.md](tree_search.md#811-not-recommended-optimizing-a-fixed-vector-of-decision-codes)).
