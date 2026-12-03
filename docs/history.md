# Where earlier branch code went

The optimization code was first written on two team branches, `jessica-inbound` and
`ben-dev`, then restructured into the current packages on `feature/mdo`. This note maps
the old modules and scripts to their replacements, for anyone looking for code they
remember from those branches. A new contributor doesn't need it.

A third branch, `feature-mdo-smoothness`, holds an earlier policy study. It is
archived below.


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

## `feature-mdo-smoothness` (archived)

This branch compared tuned FIFO, MADS, and SLSQP dispatch policies with the earlier
fixed-reference objective. Four of its commits were not merged directly; their work
was later brought over or rebuilt, as below. The originals are kept by the
tag `archive/feature-mdo-smoothness` (at `71f0846`), so they stay reachable if the
branch is deleted. To look at them: `git log feature/mdo..archive/feature-mdo-smoothness`.

| Commit | What it holds | Status on `feature/mdo` |
| --- | --- | --- |
| `3ee84ff` Set up multi-scenario Quebec optimization cases | Standalone layout problems over several experiments (`experiments:` list, `LayoutProblem.scenarios(x)`), and a policy problem over the three reference days, the reference morning, and the peak day | Rebuilt in `419ee7b` on the current code: layout files take `experiments`, with per-day IDs and relative baselines. The policy problem is superseded by `training4days`. |
| `5d2adc7` Add policy and layout objective landscape sweeps | `optimization/sweeps.py` and `scripts/sweep_landscape.py`: one- and two-dimensional slices of the policy or layout objective | Cherry-picked as `5268eda`, adapted to the `training4days` problems. |
| `ee9247e` Add SLSQP policy optimization experiments | The SLSQP runner and its helper module | Brought over in `9d53ce8`; now `scripts/studies/policy_slsqp.py`. |
| `71f0846` Record Quebec dispatch policy comparison results | The study's results | Brought over in `979054f`; now [results/archive/quebec_policy_slsqp/](../results/archive/quebec_policy_slsqp/README.md). |
