# Optimization subsystems

The repository optimizes two subsystems **separately**:

- **Dispatch policy:** the parameters of any parameterized policy. By default these
  are the trainable weights of `feature-scored`; FIFO thresholds, scored weights,
  or feature scales can be chosen instead.
- **Yard layout:** the coordinates of selected piles, truck stops, or infeeds.

How the subsystems will be coupled into one MDO problem is still open. The code is
organized so that the coupling can be added without changing either subsystem.

## Structure

Every subsystem is a **problem**: bounded design variables mapped to an objective
and inequality constraints `g <= 0`. This is the discipline/blackbox form used in
the MECH559 L11 notebooks (`[f, [g_1, ...]]` for OMADS). Solvers see only that
contract, so every solver works on every problem.

| Module | Responsibility |
| --- | --- |
| `evaluations/objective.py` | `ObjectiveParameters` and `evaluate_objective`: the shared normalized end-of-run objective. |
| `evaluations/runs.py` | `PolicyRun` (one policy, scenario, and seed, scored) and `RunPool` (serial or process-parallel, order-preserving). Also used by the comparison scripts. |
| `optimization/problem.py` | `DesignVariable`, `Evaluation`, the `Problem` protocol, and `CachedProblem` (cache, budget, incumbent, history, batched evaluation). |
| `optimization/policy.py` | `PolicyParameterProblem`: one policy's parameters, evaluated on one or more scenarios and seeds. |
| `optimization/parameter_space.py` | The `ParameterSpace` protocol and `FieldSpace` (bounded numeric fields of any parameter dataclass). |
| `optimization/layout.py` | `LayoutProblem`: asset coordinates on a `YardDesign`, with spacing constraints. |
| `optimization/weight_space.py` | `FeatureWeightSpace`: trainable and fixed weights, and the stick-breaking unit-cube encoding. |
| `optimization/solve.py` | `SolverSettings`, the per-method settings, `SolverResult`, and `solve(problem, settings)`. |
| `optimization/omads.py`, `coordinate_search.py`, `differential_evolution.py` | One solver each. |
| `optimization/results.py`, `plots.py` | `optimization.json` and `history.csv`; convergence and layout figures. |
| `config/optimization.py` | Strict loader for problem YAML. |
| `cli/optimize.py` | The `mill-yard optimize` command. |

Problems depend on the model and the simulation. They never depend on a solver or
on YAML.

![UML class diagram of the optimization subsystems](images/uml_optimization.png)

Grey nodes are simulation classes (see the README's simulation diagram). The DOT
source is [uml_optimization.dot](uml_optimization.dot).

## Objective

`evaluate_objective(result, ObjectiveParameters())` scores a run at its horizon.
Lower is better.

```text
total = sum_k (w_k / sum_w) * outcome_k / reference_k
```

The outcomes, with their default references:

- **Truck waiting:** completed-truck wait plus unfinished trucks' wait so far (60 min).
- **Loader travel:** total distance, including partial legs at the horizon (5,000 m).
- **Mill shortfall:** each infeed's consumption rate times its starvation minutes (10 t).

The references are illustrative scales, not calibrated costs. Keep them fixed
when comparing designs. A preference weight can be zero; for example, the four-pile
layout problem ignores travel.

## Policy-parameter problem

`PolicyParameterProblem(scenarios, policy="feature-scored", parameters, space, objective, seeds)`:

- **`policy`** is any registered policy that has a parameter type (`feature-scored`,
  `scored`, or the FIFO family).
- **`parameters`** supply every fixed value and the **baseline** design. They
  default to the policy's defaults.
- **`space`** (a `ParameterSpace`) decides which values change:
  - `FeatureWeightSpace` (the default for `feature-scored`) uses `n - 1`
    stick-breaking coordinates in `[0, 1]` for `n` trainable weights. Coordinate
    `k` is weight `k`'s share of whatever the earlier weights left over, and the
    last weight takes the remainder. Every point is a valid simplex vector, so
    there are no constraints. Fixed weights must equal the baseline's values.
  - `FieldSpace({"low_fraction": (0.05, 0.5), ...})` bounds named numeric fields
    of any parameter dataclass. Nested fields use dotted names, such as
    `features.wait_reference`. The parameter class's own validation still
    applies: a design it rejects (for example, FIFO with `low >= target`) is
    reported as infeasible through one binary constraint and is not simulated.
- **`seeds`** (default `[0]`) are replications. Each design runs once per scenario
  and seed, and the objective is the mean over all of them. Today only `random`
  uses the seed. Because the list is fixed, every design sees the same random
  numbers, which is also what keeps the design-only cache valid.

Each scenario counts equally, which in practice lets the heavy-traffic cases
dominate. The details hold each scenario's averaged outcomes.

## Layout problem

`LayoutProblem(yard, schedule, initial, assets, policy=..., min_spacing=..., ...)`:

- **Assets** are `MovableAsset(kind, id, x_bounds, y_bounds)`, where `kind` is
  `pile`, `stop`, or `infeed`. Each asset adds `kind.id.x` and `kind.id.y`
  variables. The baseline is the yard file's location.
- **Each candidate** is built by moving the selected assets in the `YardDesign` and
  calling `compose_scenario` once per experiment with its own schedule and run
  settings and the shared initial conditions. Each composed scenario passes the
  same validation as a YAML yard.
- **Constraints:** one per pair of located assets that includes a moved asset,
  `min_spacing - distance <= 0`. This covers stops, piles, and infeeds, not just
  pile pairs. A layout that violates spacing is **not simulated**; its objective
  is reported as infinite.
- **Dispatch** uses any automated built-in policy with its normal parameter file,
  held fixed while the layout changes. The objective is the arithmetic mean
  over all experiment and seed combinations. Use `scenarios(x)` to compose all
  scenarios. The existing `scenario(x)` method composes the first one.
  Python callers can supply extra `LayoutScenario` inputs via `additional_scenarios`.
- **Not modelled yet:** loader starting positions come from the initial
  conditions and do not follow moved assets. Unloading-area queue anchors are
  display-only and are not variables.

Adding another yard element (for example, unloading-area geometry) means adding
its kind to `ASSET_GROUPS`, provided it has an `id` and a `location` in
`YardDesign`.

## Problem files

Problem YAML follows the configuration catalog's rules: `kind`, `schema_version: 1`,
strict keys, and paths relative to the file. It references experiments, policy
files, and weight spaces instead of copying them.

```yaml
kind: policy_optimization
schema_version: 1
experiments: [../../experiments/traffic/1area_shared__015trucks_2loaders_180min.yaml]
policy: feature-scored                # default; any parameterized policy
policy_config: ../../policies/feature_scored__v4_4weights.yaml   # baseline + fixed values
weight_space: ../feature_scored__4trainable_weights.yaml         # feature-scored only
# or, for any policy:  parameter_bounds: {low_fraction: [0.05, 0.5], ...}
seeds: [0]                            # replications; the mean is optimized
objective: {reference_wait: 60, wait_weight: 1, distance_weight: 1, shortfall_weight: 1}
solver: {method: omads, budget: 200, seed: 42, workers: 1}
```

```yaml
kind: layout_optimization
schema_version: 1
experiment: ../../experiments/queues/3areas_central__042trucks_waves_480min.yaml
policy: fifo                          # any automated policy name
policy_config: ../../policies/fifo.yaml
assets:
  - {kind: pile, id: p1}              # optional per-asset x: [lo, hi], y: [lo, hi]
bounds: {x: [-1000, 1000], y: [-1000, 1000]}
min_spacing: 30
objective: {distance_weight: 0}
solver:
  method: coordinate
  budget: 100
  coordinate: {poll: exhaustive}      # also omads: {...}, de: {...}
```

A layout file accepts either `experiment` (one path) or `experiments` (a nonempty
list of paths). All listed experiments must reference the same yard and initial
conditions files. Each keeps its own truck schedule, horizon, and wake settings.

The file names follow `<family>__<workload>__<variables>.yaml`.

| File | Variables | Notes |
| --- | --- | --- |
| `policy/1area_shared__015trucks_2loaders__4weights.yaml` | 3 | One traffic case. |
| `policy/1area_shared__traffic6__4weights.yaml` | 3 | Mean over the six traffic cases. |
| `policy/2areas_uneven__012trucks__fifo_thresholds.yaml` | 3 | FIFO replenishment thresholds (`parameter_bounds`). |
| `layout/1area_multi_mill__004trucks__2piles.yaml` | 4 | Small, quick (about 0.2 s per simulation). |
| `layout/3areas_central__042trucks__4piles.yaml` | 8 | Eight-hour, three-area yard. |
| `policy/3areas_quebec__reference3days__4weights.yaml` | 3 | Shared weights across all five Quebec experiments. |
| `policy/3areas_quebec__reference3days__fifo_thresholds.yaml` | 3 | FIFO (the yard's current practice) on the three full reference days. |
| `layout/3areas_quebec__070trucks__3piles.yaml` | 6 | Stocking decks bounded to their zones, evaluated on the three full reference days. |

Both Quebec feature-scored problems use the same geometry, winter initial
conditions, and reference totals of 600 truck-minutes, 40,000 metres, and
10 tonnes. Layout uses the 70-, 68-, and 73-truck days. Policy adds the 22-truck
reference morning and the 133-truck peak day. Each scenario has equal weight in
the mean, but the objective uses cumulative totals at each horizon with common
reference scales. The 240-minute morning has less time to accumulate wait,
travel, and shortfall than the 840-minute days. Longer or busier runs can
therefore have a larger influence on the fitted weights.

## Solvers

`SolverSettings(method, budget, seed, workers, omads=..., coordinate=..., de=...)`. OMADS
and SciPy come from the optional `optimization` extra (`uv sync --extra
optimization`). `solve` imports only the selected solver and fails before any
simulation if its package is missing; coordinate search has no extra
dependencies. Every method starts by evaluating the baseline. `budget` counts **unique** designs;
cache hits are free.

**Parallel evaluation.** `workers` (CLI `--workers`, `0` = one per CPU) runs the
independent simulations of each batch in worker processes. A batch is everything
a solver evaluates at once: every scenario and seed of one design, plus every
design in an exhaustive coordinate poll or a DE generation. Jobs are recorded in
submission order, so results don't depend on the worker count (the tests check
this). OMADS polls one design at a time, so it parallelizes only across scenarios
and seeds. For example, on the six-case traffic batch, 6 workers sped up
coordinate search 2.2× but OMADS only 1.4×. On Windows, starting the worker
processes costs a few seconds, so use `workers` for runs longer than about a
minute.

- **`omads`** (`OmadsSettings`): the OMADS 2610 poll step, or full MADS with
  Latin hypercube search (`full_mads: true`). The adapter maps every variable to
  `[0, 1]` because OMADS 2610 ignores per-variable scaling. As a result,
  `psize_init` and `tol` are fractions of each range. The adapter also does three
  things OMADS doesn't:
  - It isolates OMADS's process-wide side effects (root logging reconfigured with
    `force=True`, an open log file, and NumPy's global RNG).
  - It works out the stop reason from the evaluation count, because the poll step
    always logs "budget exhausted".
  - It passes OMADS a budget and handles constraints through OMADS's own `[f, [g]]`
    form.
- **`coordinate`** (`CoordinateSettings`): Ben's compass search, generalized.
  - Steps start at `initial_step` (25%) of each range and halve after a poll that
    finds no improvement. The search stops when every step is below `tol` of its
    range.
  - `exhaustive` evaluates all `2n` in-bounds moves and takes the best one; it stops
    if the budget can't cover a whole poll. `opportunistic` takes the first move
    that improves.
  - Designs are ranked by violation, then objective.
- **`de`** (`DifferentialEvolutionSettings`): SciPy differential evolution, seeded
  with the baseline plus a Latin hypercube population. It evaluates each generation
  as one batch (`updating: deferred`). It accepts unconstrained problems only and is
  useful as a global comparison for the policy problem.

## Outputs and Python API

`mill-yard optimize CONFIG --save` writes `runs/optimization/<id>/optimization.json`
and `history.csv`:

- **`optimization.json`** has the problem metadata and configuration-source hashes,
  the solver settings, the stop reason, counts, the baseline and best designs in
  domain terms, and the Git revision.
- **`history.csv`** has one row per unique evaluation, with the incumbent alongside.

```python
from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.solve import solve

config = load_optimization_config(
    "configs/optimization/layout/1area_multi_mill__004trucks__2piles.yaml"
)
result = solve(config.problem, config.solver, log=print)
print(result.best.objective, config.problem.describe(result.best_x))
```

Problems can also be built directly from Python objects, without YAML. For
example, `PolicyParameterProblem({"case": scenario})`,
`PolicyParameterProblem(scenarios, "fifo", space=FieldSpace({...}))`, or
`LayoutProblem(yard, schedule, initial, assets)`.

## Objective landscape sweeps

Run the two analyses from the repository root:

```sh
uv run python scripts/sweep_landscape.py policy --workers 4
uv run python scripts/sweep_landscape.py layout --workers 4
```

Both use the Quebec yard, the 70-, 68-, and 73-truck full reference days, and
the fixed simulation seeds in each optimization YAML (seed 0 by default).
Each objective is the mean of the existing normalized, weighted score across
the selected scenarios and seeds. Lower values are better.

- Policy mode fixes the layout and sweeps each of the four trainable weights
  at 51 values across its full range. Its 21 by 21 grid defaults to `truck`
  and `mill`. Unswept trainable weights retain their baseline proportions
  and fixed weights retain their configured values. Cells outside the
  available weight budget are masked.
- Layout mode fixes the feature-scored policy and sweeps each movable pile's
  x and y coordinates at 31 values between the configured bounds in metres.
  Its 15 by 15 grid defaults to `tl_east` for the Quebec preset. Each slice
  fixes the other coordinates at baseline. The optimizer's spacing check
  masks infeasible layouts before simulation.

Use `--pair WEIGHT WEIGHT` or `--pile PILE` to change the 2D slice.
Both modes accept `--points-1d`, `--points-2d` (points per axis),
`--scenarios` (experiment YAML stems from the selected preset, or `all`),
`--workers` (0 uses all CPUs), `--config` (an alternative optimization YAML),
and `--output-dir`. With a custom YAML, the default is to use all its
scenarios. For a smaller trial:

```sh
uv run python scripts/sweep_landscape.py policy --pair mill inventory --points-1d 5 --points-2d 5 --scenarios 3areas_quebec__070trucks_reference_day1_840min --output-dir runs/optimization/landscape-preview
```

Expect up to 1,305 policy and 1,233 layout simulations for the default
grids across the three days, before allowing for cached or spacing-infeasible
layout designs and cached policy designs. No optimizer budget applies.

Each slice writes a same-named CSV and PNG under
`runs/optimization/landscape/policy` or `runs/optimization/landscape/layout`.
CSV rows report the sampled design, feasibility, mean objective, number of runs
underlying the score, mean raw components (truck-minutes, metres and tonnes),
scenario IDs, and seeds. Infeasible rows have blank objective and component
fields and zero simulations. Line plots show samples and the swept baseline
coordinate. Heatmaps show sampled scores, mask infeasible cells in grey, and
overlay contours where the grid supports them.

Use flat stretches, abrupt changes between neighbouring samples, and irregular
contours to locate regions worth inspecting at finer resolution. These
baseline slices can reveal plateaus and sharp transitions at the sampled
scale. The plotted lines and contours interpolate between evaluations, so
they cannot establish a mathematical discontinuity on their own.

## SLSQP policy experiments

Run the baseline first, then run the multi-start experiment from the repository
root. Both commands try steps of `1e-4` and `1e-2` for each starting point.

```sh
uv run --extra optimization python scripts/run_policy_slsqp.py --baseline-only
uv run --extra optimization python scripts/run_policy_slsqp.py
```

The default study uses the same three full Quebec reference days as the
landscape sweeps. Each run uses the objective and simulation seeds from the
policy optimization YAML. The baseline is the YAML's feature-scored profile.
The multi-start defaults add `truck_led` (0.50, 0.30, 0.05, 0.15) and
`mill_led` (0.20, 0.55, 0.05, 0.20) in truck, mill, inventory, cost order.

SciPy's `minimize(method="SLSQP")` approximates derivatives using its
absolute finite-difference step `eps` in the three bounded stick-breaking
coordinates. The existing weight space maps every probe and line search
trial to four nonnegative weights that sum to one, with bay release fixed
at zero. The step is measured in stick-breaking coordinates, so the resulting
changes in individual policy weights depend on the current vector. Each score
comes from the original simulation and optimization objective.

- Repeat `--start NAME=TRUCK,MILL,INVENTORY,COST` to replace the two extra
  default starts. The configured baseline is always included. Starts must
  be distinct, nonnegative, and sum to one.
- Use `--steps` for the finite-difference steps, `--maxiter` for the iteration
  limit (default 20), and `--ftol` for SciPy's stopping tolerance (default `1e-6`).
- Use `--workers` to change the number of parallel scenario/seed simulation
  processes (default 3, or 0 for one per CPU). Use `--config` for an alternate
  policy optimization YAML, and `--scenarios` to select experiment stems or
  `all`. A custom config defaults to all its scenarios.
- Use `--output-dir` to save a run to a separate directory. For example:

```sh
uv run --extra optimization python scripts/run_policy_slsqp.py --start balanced=0.25,0.25,0.25,0.25 --start truck=0.55,0.25,0.05,0.15 --maxiter 12 --ftol 1e-6 --steps 1e-4 1e-2 --output-dir runs/optimization/slsqp/custom
```

Outputs default to `runs/optimization/slsqp/baseline` and
`runs/optimization/slsqp/multistart`.

- `results.csv` contains one row per start and step. It saves SciPy's returned
  weights and objective, exact termination message, status, iterations,
  objective calls, timings, and constraint residuals. Each feasible returned
  point is simulated again outside the solver cache. The independently
  verified score drives `objective_decrease`. `objective_improved` is true
  when that score is strictly lower than the initial score.
  `solver_success` is SciPy's separate stopping assessment and can be true
  when the run returns at the initial weights. `returned_initial_weights`
  tests for agreement within `1e-9` per weight.
- `history.csv` and `objective_history.png` show the raw objective calls,
  including finite-difference probes and rejected line-search trials.
  Repeated calls can use the per-run cache. `final_objectives.png` shows the
  independently verified final scores and starting scores by start and step.
- `experiment.json` records the scenario and policy inputs, objective
  settings, seeds, starts, solver options, and software versions.

The [Quebec dispatch policy results](results/quebec-policy/README.md) include
reference-day, held-out, and five-scenario comparisons.

## Toward MDO

The coupling is undecided. What exists now for it:

- **A uniform problem contract.** Every subsystem exposes the same contract, so an
  MDF-style formulation can be a new `Problem` whose vector concatenates layout and
  weight variables and whose `jobs` build the layout's scenario and run the policy
  weights on it. It inherits batching, parallel runs, and seeds. An IDF- or ATC-style formulation can instead wrap each
  subsystem with target variables.
- **The same solvers.** Any new problem works with all three without changes.
- **A path for a fleet-size subsystem.** It would edit `YardDesign.loaders` and
  `InitialConditions.loaders` the same way the layout problem edits locations.
  Integer variables would need a solver that supports them; OMADS has integer
  types, but the current adapter declares every variable real.

Things to resolve when coupling:

- Whether the policy is re-optimized for each layout (nested) or optimized jointly.
- Which scenarios each subsystem sees.
- Whether one objective is shared or each subsystem has its own.

## Decision-sequence benchmark: lessons from the first attempt

The goal is an upper-bound benchmark: for one fixed scenario, find the best
sequence of dispatch decisions and measure how far the feature-scored policy falls
short of it. The `ben-dev` branch tried this by giving OMADS a fixed-length vector
of action codes, which a `DecisionSequencePolicy` replayed. That code was removed
here, but it is still on `ben-dev`. Lessons for a redesign:

- **Action codes are categorical.** Rounding continuous OMADS variables to codes
  means neighbouring codes are unrelated actions, so mesh search behaves like
  random search.
- **Fixed-index codes are mostly infeasible.** Codes indexed into a fixed table of
  every loader/truck/pile route rarely match a feasible action at the time they are
  used, so many decisions became idles. Branching over the engine's **current
  feasible candidates** avoids that.
- **A short sequence ends the run idle.** Once the vector ran out, loaders idled
  for the rest of the horizon. A benchmark has to make decisions until the horizon,
  or fall back to a base policy after a prefix.
- **One assignment per decision ignores multi-loader joint choices.**
- **Searching a decision tree needs to branch from intermediate states.** Today a
  `YardSimulation` can be stepped but not copied or restored, because SimPy
  processes can't be checkpointed. Options are:
  - deterministic replay of a decision prefix from time zero (simple, quadratic
    cost);
  - a policy-driven rollout from each branch point (for example, beam search or
    Monte Carlo tree search over the next `k` decisions, with feature-scored
    completing the rollout);
  - engine support for cloning state at decision points.
- **Normalize with fixed references, not random paths.** The first attempt
  normalized each objective component by statistics from random sequences, so its
  scores were not comparable with policy scores. Use the shared
  `evaluate_objective` instead.

## Where the earlier branch code went

**`jessica-inbound`**

- `optimization/objective.py` moved to `evaluations/objective.py`, unchanged.
- `policies/optimizable.py` was replaced by the existing `feature-scored` policy,
  whose mill feature does not reward slower loaders. Her four-weight setup is now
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

**`ben-dev`**

- `layouts/` became `optimization/layout.py` (the problem) and
  `optimization/coordinate_search.py` (the solver, now usable on any problem).
- `configs/layout_optimization/` became `configs/optimization/layout/`. Those
  files now use `kind`, strict keys, an experiment reference, and the yard's own
  coordinates as the baseline (the old `initial` field matched them).
- `optimize-layout` became `mill-yard optimize`. The trajectory plot became
  `--layout-plot`.
- `searchtree/` was removed (see the lessons above).
