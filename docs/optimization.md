# Optimization subsystems

The repository optimizes two subsystems, separately or together:

- **Dispatch policy:** the parameters of any parameterized policy. By default these
  are the trainable weights of `feature-scored`; FIFO thresholds, scored weights,
  or feature scales can be chosen instead.
- **Yard layout:** the coordinates of selected piles, truck stops, or infeeds.

A third, discrete level, the **loader fleet**, is enumerated around either
problem rather than optimized by a solver (see [Loader fleets](#loader-fleets)).

A joint problem composes the two without changing either, and decomposed
formulations (alternating, nested) solve the same function for comparison (see
[Joint optimization](#joint-optimization-mdo)).

## Structure

Every subsystem is a **problem**: bounded design variables mapped to an objective
and inequality constraints `g <= 0`. This is the discipline/blackbox form used in
the MECH559 L11 notebooks (`[f, [g_1, ...]]` for OMADS). Solvers see only that
contract, so every solver works on every problem.

| Module | Responsibility |
| --- | --- |
| `evaluations/objective.py` | `ObjectiveParameters` (fixed references), `RelativeObjective` (baseline-relative with a Pareto weight), and `evaluate_objective`. |
| `evaluations/runs.py` | `PolicyRun` (one policy, scenario, and seed, scored), `RunPool` (serial or process-parallel, order-preserving), and `baseline_totals`. Also used by the comparison scripts. |
| `optimization/problem.py` | `DesignVariable`, `Evaluation`, the `Problem` protocol, `CachedProblem` (cache, budget, incumbent, history, batched evaluation), `OutcomeStore`, and `with_relative_objective`. |
| `optimization/policy.py` | `PolicyParameterProblem`: one policy's parameters, evaluated on one or more scenarios and seeds. |
| `optimization/parameter_space.py` | The `ParameterSpace` protocol and `FieldSpace` (bounded numeric fields of any parameter dataclass). |
| `optimization/layout.py` | `LayoutProblem`: asset coordinates on a `YardDesign`, with spacing constraints. |
| `optimization/weight_space.py` | `FeatureWeightSpace`: trainable and fixed weights, and the stick-breaking unit-cube encoding. |
| `optimization/solve.py` | `SolverSettings`, the per-method settings, `SolverResult`, and `solve(problem, settings)`. |
| `optimization/omads.py`, `coordinate_search.py`, `differential_evolution.py`, `slsqp.py` | One solver each. |
| `optimization/fleet.py` | `LoaderType`, `FleetCatalogue`, `Fleet`, `problem_with_fleet`, and `FleetStudy` (screen or optimize each fleet). |
| `optimization/joint.py` | `JointProblem` (layout and policy together), `RestrictedProblem`, `alternate` (block coordinate descent), and `NestedProblem` (bilevel). |
| `optimization/pareto.py` | `pareto_sweep` (alpha sweep sharing one outcome store), `non_dominated`, `DesignPoint`, and `validate_designs` (re-score designs on held-out days). |
| `optimization/sweeps.py` | Objective landscape slices: `policy_sweeps`, `layout_sweeps`, `evaluate_sweeps`, and `redistribute_weights` (see [landscape sweeps](#objective-landscape-sweeps)). |
| `optimization/results.py`, `plots.py` | `optimization.json` and `history.csv`; fleet study records; convergence and layout figures. |
| `config/optimization.py`, `config/fleet.py` | Strict loaders for problem and fleet study YAML. |
| `cli/optimize.py`, `cli/pareto.py`, `cli/fleet.py` | The `mill-yard optimize`, `pareto`, and `fleet` commands. |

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

### Relative objective

Fixed references hide an exchange rate between outcomes (for example, the old
Quebec references made 1 t of shortfall worth 60 truck-minutes or 4 km of
travel). `RelativeObjective` replaces them with data and an explicit preference:

```text
total = alpha * W / W_s + (1 - alpha) * D / D_s + shortfall_price * S
```

- **`W_s`, `D_s`** are a baseline policy's truck wait and travel on scenario `s`
  (FIFO, the current practice, by default), run once on the **baseline design**
  with the problem's seeds. Each scenario is normalized by its own baseline, then
  runs are averaged, so a heavy day does not dominate. The baseline design scores
  1 plus its priced shortfall at every `alpha`.
- **`alpha`** in `[0, 1]` trades wait against travel. It is a Pareto weight to be
  swept, not a calibrated value.
- **`shortfall_price`** prices shortfall per tonne in objective units (0.05 means
  1 t costs 5% of the baseline's wait at `alpha = 1`). Shortfall can't be
  normalized by FIFO (FIFO has none on the reference days), and a hard
  constraint would make every design infeasible when shortfall is unavoidable.
  A large finite price behaves like a constraint whenever zero shortfall is
  reachable and still ranks designs when it is not.

The baselines are fixed when the problem is built and stored in its metadata, so
the normalization never moves with the design (or the fleet).
`with_relative_objective(problem, alpha, shortfall_price)` builds them in Python.

**Re-scoring and outcome reuse.** Jobs record raw totals only, and each
problem's `reduce` scores them with its objective. An `OutcomeStore` passed to
`solve(..., outcomes=store)` keeps every design's raw outcomes, so solving the
same problem at another `alpha` re-scores designs it has already simulated. The
store binds to a signature of everything but the objective (metadata, variables,
and scenarios) and rejects other problems. Reused designs still count toward the
solver's budget, but not toward `simulations`; `SolverResult.reused` counts them.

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
  calling `compose_scenario` with the unchanged schedule and initial conditions. It
  therefore passes the same validation as a YAML yard.
- **Days:** the problem's own `schedule`, horizon, and wake settings are its first
  day (ID `scenario_id`). `additional_scenarios`, a tuple of
  `LayoutScenario(id, schedule, horizon, wake_mode, wake_interval)`, adds more days
  on the same yard and initial conditions. Every candidate runs on every day and
  seed, and the objective is the mean. With more than one day, the evaluation's
  details also give each day's results under `scenarios`, as in a policy problem.
  `layout_scenarios` lists every day, and `with_layout_scenarios(days)` returns the
  problem on other days. A `JointProblem` takes its days from its policy problem,
  so it rejects a layout problem with more than one.
- **Constraints:** one per pair of located assets that includes a moved asset,
  `min_spacing - distance <= 0`. This covers stops, piles, and infeeds, not just
  pile pairs. A layout that violates spacing is **not simulated**; its objective
  is reported as infinite.
- **Dispatch** uses any automated built-in policy with its normal parameter file,
  held fixed while the layout changes. `seeds` works as in the policy problem.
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
# or several days on one yard:  experiments: [day1.yaml, day2.yaml, ...]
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
  coordinate: {poll: exhaustive}      # also omads: {...}, de: {...}, slsqp: {...}
```

A relative objective replaces the `objective` block:

```yaml
objective:
  mode: relative                      # default: weighted (fixed references)
  alpha: 0.5
  shortfall_price: 0.05
  baseline_policy: fifo
  baseline_policy_config: ../../policies/fifo.yaml
  # baselines: {<scenario id>: {truck_wait_minutes: ..., travel_metres: ...}}
```

A layout file takes either `experiment` (one day) or `experiments` (a list). Listed
experiments must use the same yard and initial conditions files; each keeps its own
truck schedule, horizon, and wake settings.

Without explicit `baselines`, loading the file runs the baseline policy (with the
solver's `workers`). Scenario IDs are experiment file stems for policy problems and
for layout problems with `experiments`, and `scenario` for a layout problem with a
single `experiment`.

The file names follow `<family>__<workload>__<variables>.yaml`.

| File | Variables | Notes |
| --- | --- | --- |
| `policy/1area_shared__015trucks_2loaders__4weights.yaml` | 3 | One traffic case. |
| `policy/1area_shared__traffic6__4weights.yaml` | 3 | Mean over the six traffic cases. |
| `policy/2areas_uneven__012trucks__fifo_thresholds.yaml` | 3 | FIFO replenishment thresholds (`parameter_bounds`). |
| `layout/1area_multi_mill__004trucks__2piles.yaml` | 4 | Small, quick (about 0.2 s per simulation). |
| `layout/3areas_central__042trucks__4piles.yaml` | 8 | Eight-hour, three-area yard. |
| `policy/3areas_quebec__training4days__4weights.yaml` | 3 | Real log yard: three sampled 14-hour reference days and the peak day (about 1 s each). Relative objective. |
| `policy/3areas_quebec__training4days__fifo_thresholds.yaml` | 3 | FIFO (the yard's current practice) on the same days. Relative objective. |
| `layout/3areas_quebec__070trucks__3piles.yaml` | 6 | Stocking decks, each bounded to its real zone, on reference day 1. Relative objective. |
| `layout/3areas_quebec__training4days__3piles.yaml` | 6 | The same decks on the four training days. Relative objective. |

The Quebec problems use `shortfall_price: 0.05` as a placeholder (about
35 truck-minutes of FIFO's roughly 700 per day, per tonne) until costs are sourced.

## Solvers

`SolverSettings(method, budget, seed, workers, omads=..., coordinate=..., de=..., slsqp=...)`. OMADS
and SciPy come from the optional `optimization` extra (`uv sync --extra
optimization`). `solve` imports only the selected solver and fails before any
simulation if its package is missing; coordinate search has no extra
dependencies. Every method starts by evaluating the baseline. `budget` counts **unique** designs;
cache hits are free.

**Parallel evaluation.** `workers` (CLI `--workers`, `0` = one per CPU) runs the
independent simulations of each batch in worker processes. A batch is everything
a solver evaluates at once: every scenario and seed of one design, plus every
design in an exhaustive coordinate poll, a DE generation, or an SLSQP gradient. Jobs are recorded in
submission order, so results don't depend on the worker count (the tests check
this). OMADS polls one design at a time, so it parallelizes only across scenarios
and seeds. For example, on the six-case traffic batch, 6 workers sped up
coordinate search 2.2× but OMADS only 1.4×. On Windows, starting the worker
processes costs a few seconds, so use `workers` for runs longer than about a
minute.

- **`omads`** (`OmadsSettings`): the OMADS 2612.1 poll step (the version the
  course notebooks use), or full MADS with Latin hypercube search
  (`full_mads: true`). The adapter passes the problem's own bounds with
  `scaling: 1`. OMADS 2612 polls in units of `(ub - lb) / scaling` per variable, so
  `psize_init` and `tol` are fractions of each range. (OMADS 2610 ignored
  per-variable scaling, so the adapter used to map every variable to `[0, 1]`.)
  Other details:
  - **Constraints** go through OMADS's `[f, [g]]` form with an explicit barrier
    each (`constraints_type`), as in the course notebooks. A problem declares
    them in `constraint_barriers`. `EB` (extreme barrier) marks a priori
    constraints that reject a design outright, often before simulating it: deck
    spacing and invalid policy parameters. It is the default. `PB` (progressive
    barrier) marks relaxable constraints on simulated outputs, such as the
    epsilon-constraint travel cap. Coordinate search makes no such distinction:
    it ranks every design by violation, then objective.
  - **Process-wide side effects.** OMADS 2612.1 still replaces the root logger's
    handlers, leaves its log file open (locked on Windows), resets warning
    filters, and seeds NumPy's global RNG. The adapter restores all of these.
  - **Stop reason.** The poll step logs "evaluation budget is exhausted" on every
    exit, but 2612.1 ends its log with one stop code (`MIN_MESH_REACHED` or
    `MAX_BB_EVAL_REACHED`); the adapter reads that code.
- **`coordinate`** (`CoordinateSettings`): Ben's compass search, generalized.
  - Steps start at `initial_step` (25%) of each range and halve after a poll that
    finds no improvement. The search stops when every step is below `tol` of its
    range.
  - `exhaustive` evaluates all `2n` in-bounds moves and takes the best one; it stops
    if the budget can't cover a whole poll. `opportunistic` takes the first move
    that improves.
  - Designs are ranked by violation, then objective.
  - Moves that would leave the bounds are skipped, not projected. A search therefore
    approaches a bound in shrinking steps but lands on it only if the distance is a
    multiple of a step. On the joint Quebec problem the best design found lies exactly on
    the zero-cost-weight bound, which no solver reached
    ([cost_weight_bound](../results/quebec/cost_weight_bound/README.md)); check bounds
    explicitly when a solve ends close to one.
- **`de`** (`DifferentialEvolutionSettings`): SciPy differential evolution, seeded
  with the baseline plus a Latin hypercube population. It evaluates each generation
  as one batch (`updating: deferred`). It accepts unconstrained problems only and is
  useful as a global comparison for the policy problem.
- **`slsqp`** (`SlsqpSettings`): SciPy sequential quadratic programming from the
  baseline, with the problem's constraints `g <= 0` as inequality constraints.
  - It works in the unit cube, so `eps` (default 0.01) is the finite-difference
    step as a fraction of each range. Gradients are forward differences (backward
    at the upper bound); each one evaluates the design and its `n` neighbours as
    one batch. `maxiter` (100) and `ftol` (1e-6) are SciPy's options. `budget`
    may be `null`; SciPy's iteration limit then ends the run.
  - A design that is not simulated (infinite objective, for example a layout that
    breaks spacing) is reported to SciPy as worse than any seen so far, with a
    zero objective gradient. Gradients never difference across into such a
    design, so its constraint values steer the search back.
  - It assumes a smooth objective. Simulation objectives are often piecewise
    constant in the parameters (small changes flip dispatch choices or do
    nothing), so gradients can be zero or dominated by one jump. Forward
    differences are also biased by about `eps * f'' / 2`. Use it as a local
    comparison, try several `eps`, and check the result against the start. On the
    joint Quebec problem it barely improves the coordinate-search optimum and stops
    early from the baseline ([slsqp_polish](../results/quebec/slsqp_polish/README.md)).
  - Stop reasons: `converged`, `iteration_limit`, `evaluation_budget`, or
    `solver_stopped` (any other SciPy exit; the message says which).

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

`scripts/sweep_landscape.py` samples the objective along slices through the
baseline design, without an optimizer. Run it from the repository root:

```sh
uv run python scripts/sweep_landscape.py policy --workers 4
uv run python scripts/sweep_landscape.py layout --workers 4
```

By default, policy mode uses `policy/3areas_quebec__training4days__4weights.yaml`
and layout mode `layout/3areas_quebec__training4days__3piles.yaml`: the Quebec
yard on the four training days (three reference days and the peak day), with each
file's fixed simulation seeds (seed 0). Each point is the problem's own objective
(relative to FIFO for both defaults), averaged over the selected days and seeds.
Lower values are better.

- Policy mode fixes the layout and sweeps each of the four trainable weights
  at 51 values across its full range. Its 21 by 21 grid defaults to `truck`
  and `mill`. Unswept trainable weights retain their baseline proportions
  and fixed weights retain their configured values. Cells outside the
  available weight budget are masked.
- Layout mode fixes the problem's dispatch policy (FIFO in the default file) and
  sweeps each movable pile's x and y coordinates at 31 values between the
  configured bounds in metres. Its 15 by 15 grid defaults to the first movable
  pile (`deck_1` for the Quebec preset). Each slice fixes the other coordinates
  at baseline. The optimizer's spacing check masks infeasible layouts before
  simulation.

Use `--pair WEIGHT WEIGHT` or `--pile PILE` to change the 2D slice.
Both modes accept `--points-1d`, `--points-2d` (points per axis),
`--scenarios` (experiment YAML stems from the selected file; default: all),
`--workers` (0 uses all CPUs), `--config` (an alternative optimization YAML;
a layout file may list several `experiments`), and `--output-dir`. For a smaller
trial:

```sh
uv run python scripts/sweep_landscape.py policy --pair mill inventory --points-1d 5 --points-2d 5 --scenarios 3areas_quebec__070trucks_reference_day1_840min --output-dir runs/optimization/landscape-preview
```

Expect up to 1,740 policy and 1,644 layout simulations for the default
grids across the four days, before allowing for cached or spacing-infeasible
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

`--method slsqp` works on any problem. This study script runs it on the
four-weight feature-scored policy from several named starting weights and step
sizes. It defaults to the Quebec training preset (the three reference days and the
peak day with the FIFO-relative objective).

```sh
uv run --extra optimization python scripts/studies/policy_slsqp.py --baseline-only
uv run --extra optimization python scripts/studies/policy_slsqp.py
```

The second command adds truck-led and mill-led starting weights. Each start uses
finite-difference steps of `1e-4` and `1e-2` in the stick-breaking coordinates,
which span [0, 1], so the steps are absolute. Those coordinates keep the weights
nonnegative and summing to one while the solver evaluates the original simulation
objective. A start other than the baseline becomes the solve's baseline through
`RestrictedProblem`. Changes in dispatch can produce flat stretches or abrupt jumps
in the score, so compare the final objective with the start as well as the stop
reason.

Use `--config` to select another four-weight policy problem and `--scenarios` to
select experiment stems from that config. All configured scenarios are used by
default. Use `--start NAME=TRUCK,MILL,INVENTORY,COST` to replace the two additional
starts, and `--steps`, `--maxiter`, `--ftol`, or `--workers` to adjust the experiment.

The script saves `results.csv` (one row per start and step: the start and final
weights and objectives, iterations, evaluations, simulations, and stop reason),
`history.csv` (every unique evaluation), `experiment.json`, and two plots under
`runs/optimization/slsqp/` or the path passed to `--output-dir`. The final design is
the best one evaluated, as for every solver; simulations are deterministic, so it
is not re-run.

## Loader fleets

A fleet is a count per loader type. Counts are small integers, so fleets are
**enumerated** around an inner problem instead of being given to a continuous
solver (rounding would create plateaus, and the OMADS adapter declares every
variable real).

- **`LoaderType`** holds a loader's capacity, speed, and handling rates, its
  parking positions, and an optional `relative_cost`. Loader `k` of a type is
  named `<type>_<k>` and starts at that type's `k`-th parking position, so a
  type's positions do not depend on other types' counts.
- **`FleetCatalogue`** builds fleets (`fleet({"heavy": 2})`, or `grid(ranges,
  extra)` for every combination of inclusive count ranges) and their loaders. A
  catalogue with one type gives homogeneous fleets; several give mixed ones.
- **`problem_with_fleet`** rebuilds an inner problem with a fleet. Layout problems
  replace their `YardDesign` and `InitialConditions` loaders. Policy problems
  decompose each resolved scenario into its inputs, replace the loaders, and
  recompose through `compose_scenario`. A future problem can define
  `with_fleet(catalogue, fleet)` itself.
- **The objective is kept.** With a relative objective, every fleet is scored
  against the reference fleet's baselines (the yard file's fleet), so fleets
  share one scale. Feature-scored search cost grows exponentially with the number of
  loaders: use `search: sequential` (or `beam`) in the policy file for larger
  fleets, and the same search for every fleet compared.
- **`FleetStudy(problem, catalogue, fleets, mode, settings)`**:
  - `screen` evaluates every fleet at the inner problem's baseline design. All
    fleets' simulations run as one pool batch.
  - `optimize` solves the inner problem for each fleet.

Fleet cost is a separate axis, not part of the objective: results report each
fleet's composition, loader count, and (when every type has one) the sum of
relative costs.

```yaml
kind: fleet_study
schema_version: 1
problem: ../joint/3areas_quebec__training4days__3piles_4weights.yaml
mode: screen                          # or optimize
loader_types:
  - {name: heavy, capacity: 35, speed: 416.667, pickup_rate: 7.5, deposit_rate: 5.5,
     parking: [{x: 100, y: 80}, {x: -330, y: 250}], relative_cost: 1.5}   # cost optional
grid: {heavy: [1, 2]}                 # inclusive ranges; missing types are 0
fleets: [{heavy: 2, light: 1}]        # extra fleets
# solver: {...}                       # replaces the problem's solver for optimize
```

`mill-yard fleet STUDY [--mode screen|optimize] [--budget N] [--workers N] [--save]`
prints one row per fleet. `--save` writes `runs/fleet/<id>/fleet_study.json` and
`fleets.csv`.

| File | Fleets | Notes |
| --- | --- | --- |
| `fleet/3areas_quebec__training4days__mixed_fleets.yaml` | 11 | 1–3 heavy × 0–2 light, plus 1 light alone and 4 heavy. |
| `fleet/3areas_quebec__training4days__heavy_fleets.yaml` | 5 | 1–4 heavy, plus the current fleet (2 heavy + 1 light). |

Screening the mixed study at the baseline design, and what it rules out, is in
[the Quebec findings](../results/quebec/README.md#fleet-screening-at-the-baseline-design).

## Joint optimization (MDO)

Layout and policy are optimized together by composing the two problems.
`optimization/joint.py` holds the coupled problem and two decomposed formulations
that minimize the same function, so their results compare directly. Layout and
policy exchange no coupling variables (both feed one simulation), so there is no
multidisciplinary analysis loop to converge; what can differ between formulations
is only where each search stops.

- **`JointProblem(layout, policy, objective, seeds)`** (all-at-once, MDF-style).
  - Its vector is the layout coordinates followed by the policy parameters
    (`layout_indices`, `policy_indices`).
  - Each design recomposes every day (the policy problem's scenarios) with the
    candidate layout through `compose_scenario`, then runs the decoded parameters
    on it for every seed. Every day must share the layout problem's yard and
    initial conditions; the constructor checks this by recomposing each day.
  - Constraints are the layout's spacing constraints followed by the parameter
    space's. Designs that fail either are not simulated.
  - The subproblems' own objectives and seeds are ignored. A relative objective's
    baselines are FIFO on the baseline layout, per day.
  - It supports outcome reuse, parallel runs, and fleets (`with_fleet`).
- **`RestrictedProblem(problem, free, x)`**: any problem with only the `free`
  variables exposed, the rest held at `x`. Free variables start at their values in
  `x`. Outcome stores key designs by the full vector and bind to the underlying
  problem, so restricted solves share simulations with each other and with the
  full problem.
- **`alternate(problem, blocks, settings, max_cycles, tol, outcomes)`**: block
  coordinate descent. Each block is solved with the others fixed, starting from the
  incumbent; solvers never return a worse design, so the objective never increases.
  It stops when a cycle improves by at most `tol`, when the design stops changing,
  or after `max_cycles`. The stopping point is optimal for each block alone.
- **`NestedProblem(problem, outer, inner_settings)`** (bilevel): a problem over the
  `outer` variables whose every evaluation solves the remaining block with
  `inner_settings` and returns that solve's best evaluation. It equals the joint
  problem only if every inner solve finds its true optimum. Its cost is the outer
  budget times the inner budget, so use it on small cases.

The tests check the decomposed formulations on analytic problems with known optima:

- a convex, coupled quadratic, where alternation reaches the joint optimum and the
  nested problem finds it too;
- a nonsmooth problem, `2|x - y| + (x - 1)^2 + (y - 1)^2`, where the origin is
  optimal along each axis, so alternation stops there (value 2) while the joint
  optimum is (1, 1) (value 0). One-variable-at-a-time moves can't follow the
  diagonal valley.

`scripts/studies/formulations_grid_check.py` checks them on a small simulation case
against a full grid, and `scripts/studies/formulations.py` compares the coupled and
single-subsystem formulations on the full Quebec problem. Both results are in
[the Quebec findings](../results/quebec/README.md#joint-against-decomposed-formulations).

```yaml
kind: joint_optimization
schema_version: 1
experiments: [...]                    # training days; the first supplies yard and initial
assets: [{kind: pile, id: deck_1, x: [-540, -20], y: [40, 280]}]   # as in a layout problem
min_spacing: 30
policy: feature-scored                # as in a policy problem
policy_config: ../../policies/feature_scored__v4_4weights_log_yard.yaml
weight_space: ../feature_scored__4trainable_weights.yaml           # or parameter_bounds
objective: {mode: relative, alpha: 0.5, shortfall_price: 0.05}
solver: {method: omads, budget: 300, workers: 3}
```

| File | Variables | Notes |
| --- | --- | --- |
| `joint/3areas_quebec__training4days__3piles_4weights.yaml` | 9 | Three decks and feature-scored weights on the four training days (about 1.7 s per design with 4 workers). |
| `joint/3areas_quebec__training4days__3piles_fifo_thresholds.yaml` | 9 | Three decks and FIFO thresholds, for comparison. |

## Pareto sweep

`optimization/pareto.py` traces the wait-travel trade-off of any problem with a
relative objective (policy, layout, or joint); `mill-yard pareto` runs it.

- **One solve per `alpha`** (and per shortfall price, with `--prices`). Each solve
  starts at the best design simulated so far under its own `alpha` and price,
  re-scored from the store at no cost (`--cold-start` uses the baseline instead).
  Starting from the previous solve's optimum stranded solves at extremes: the
  `alpha = 0` (travel-only) optimum parks the loaders, with trucks waiting 28 times
  longer than under FIFO. The default alphas are 1, 0.75, 0.5, 0.25, and 0.1.
- **One `OutcomeStore`** for the whole sweep. Its signature excludes the
  objective, so a design simulated at one `alpha` or price is re-scored at every
  other.
- **The front is built from every simulated feasible design**, not only each
  solve's optimum. A design is non-dominated when no other design is at least as
  good in relative wait, relative travel, and shortfall, and better in one. This
  fills gaps a weighted sum can't reach and often beats budget-limited optima.
  `epsilon_sweep` checks the front with the epsilon-constraint method (see
  [the check](#epsilon-constraint-check)).
  Shortfall below 1e-6 t (float noise) counts as zero.
- **Validation** (`--validate EXPERIMENT ...`, policy and joint problems): each
  optimum is re-scored on held-out days, with FIFO baselines recomputed on those
  days. The baseline design is reported on both sets for reference.
- **Outputs:** `--plot` draws every design, the front without shortfall, the full
  front, each optimum, and its validation point (left: everything, on log axes when
  needed; right: zoomed on the optima). `--save` writes `runs/pareto/<id>/pareto.json`
  and `designs.csv` (every design, flagged when non-dominated).

```powershell
uv run mill-yard pareto configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml `
  --method coordinate --budget 40 --workers 8 --prices 0.05 0.5 `
  --validate configs/experiments/log_yard/3areas_quebec__081trucks_validation_day1_840min.yaml `
             configs/experiments/log_yard/3areas_quebec__078trucks_validation_day2_840min.yaml `
             configs/experiments/log_yard/3areas_quebec__075trucks_validation_day3_840min.yaml `
  --plot runs/pareto/quebec_joint_feature.png --save
```

The Quebec fleet sweeps, why their training set includes the peak day, and the
loader breakdown are in
[the Quebec findings](../results/quebec/README.md#fleet-pareto-sweeps).

### Epsilon-constraint check

A weighted sum `alpha * W + (1 - alpha) * D` only reaches points on the convex hull
of the front (the L12 course notebooks show it missing the non-convex Fonseca-Fleming
front). The epsilon-constraint method doesn't have that limit: it minimizes one
objective with the other capped. `epsilon_sweep` in `optimization/pareto.py` does
this with `EpsilonConstraintProblem`:

```text
minimize    W/W_s + shortfall_price * S        (the relative objective at alpha = 1)
subject to  the problem's own constraints       (EB: deck spacing, valid weights)
            D/D_s - epsilon <= 0                (PB: a simulated output)
```

Its simulations are the problem's own, so it shares the alpha sweep's outcome store,
and each cap warm-starts from the best stored design within it.
`scripts/studies/epsilon_constraint.py` runs the check per fleet; what it found is in
[the Quebec findings](../results/quebec/README.md#epsilon-constraint-check-of-the-weighted-sum-front).

## Results

Results live outside the docs, under [results/](../results/README.md), one folder per
study with its command and raw outputs. The Quebec log yard findings (fleet
screening, formulations, fleet Pareto sweeps, the epsilon-constraint check, and which
fleet is preferable) are summarized in [results/quebec/README.md](../results/quebec/README.md).

## Decision-sequence benchmark

A benchmark that searches over dispatch decisions for one scenario is planned but
not built. A first attempt was removed; its lessons and the redesign options are in
[tree_search.md](tree_search.md). Where earlier branches' code went is recorded in
[history.md](history.md).
