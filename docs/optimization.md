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
| `optimization/omads.py`, `coordinate_search.py`, `differential_evolution.py` | One solver each. |
| `optimization/fleet.py` | `LoaderType`, `FleetCatalogue`, `Fleet`, `problem_with_fleet`, and `FleetStudy` (screen or optimize each fleet). |
| `optimization/joint.py` | `JointProblem` (layout and policy together), `RestrictedProblem`, `alternate` (block coordinate descent), and `NestedProblem` (bilevel). |
| `optimization/pareto.py` | `pareto_sweep` (alpha sweep sharing one outcome store), `non_dominated`, `DesignPoint`, and `validate_designs` (re-score designs on held-out days). |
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

Without explicit `baselines`, loading the file runs the baseline policy (with the
solver's `workers`). Scenario IDs are experiment file stems for policy problems
and `scenario` for layout problems.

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
| `layout/3areas_quebec__070trucks__3piles.yaml` | 6 | Stocking decks, each bounded to its real zone. Relative objective. |

The Quebec problems use `shortfall_price: 0.05` as a placeholder (about
35 truck-minutes of FIFO's roughly 700 per day, per tonne) until costs are sourced.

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

## SLSQP policy experiments

Run SciPy's SLSQP as a standalone comparison for the four-weight feature-scored
policy. It defaults to the Quebec training preset, which uses the three reference
days and the peak day with the FIFO-relative objective.

```sh
uv run --extra optimization python scripts/run_policy_slsqp.py --baseline-only
uv run --extra optimization python scripts/run_policy_slsqp.py
```

The second command adds truck-led and mill-led starting weights. Each start uses
finite-difference steps of `1e-4` and `1e-2` in the bounded stick-breaking
coordinates. Those coordinates keep the weights nonnegative and summing to one
while the solver evaluates the original simulation objective. Changes in dispatch
can produce flat stretches or abrupt jumps in the score, so compare the verified
objective with the starting score as well as checking SciPy's termination status.

Use `--config` to select another four-weight policy problem and `--scenarios` to
select experiment stems from that config. All configured scenarios are used by
default. Use `--start NAME=TRUCK,MILL,INVENTORY,COST` to replace the two additional
starts, and `--steps`, `--maxiter`, `--ftol`, or `--workers` to adjust the experiment.

The script saves `results.csv`, `history.csv`, `experiment.json`, and two plots
under `runs/optimization/slsqp/` or the path passed to `--output-dir`. It scores
each feasible returned point again outside the solver cache.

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

Both studies use the joint problem on the four training days. Screening the
mixed study at the baseline design (sequential search; about 30 s with 8 workers):

| Fleet | Loaders | Objective | Wait (truck-min/day) | Travel (km/day) | Shortfall (t/day) | Unfinished trucks/day |
| --- | --- | --- | --- | --- | --- | --- |
| light1 | 1 | 15.1 | 24 500 | 27.3 | 153 | 59 |
| heavy1 | 1 | 12.1 | 21 210 | 16.5 | 120 | 51 |
| heavy1+light1 | 2 | 1.92 | 8 765 | 48.5 | 5.1 | 17 |
| heavy2 | 2 | 1.85 | 7 133 | 33.8 | 12.2 | 13.5 |
| heavy1+light2 | 3 | 0.94 | 3 415 | 58.1 | 0.45 | 5.8 |
| heavy2+light1 (current) | 3 | 0.80 | 2 399 | 52.6 | 1.0 | 3.3 |
| heavy3 | 3 | 0.72 | 1 751 | 39.4 | 2.5 | 1.5 |
| heavy2+light2 | 4 | 0.68 | 698 | 58.5 | 0 | 1.0 |
| heavy3+light1 | 4 | 0.63 | 580 | 51.9 | 0.5 | 0.5 |
| heavy3+light2 | 5 | 0.62 | 381 | 54.5 | 0.5 | 0.5 |

Values are means over the four training days; the peak day dominates wait. The
catalogue's `heavy2+light1` fleet reproduces the yard file's fleet exactly.
Fleets of one or two loaders cannot keep up; the Pareto comparison below uses the
3–5 loader fleets.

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

**Small simulation case.** `scripts/verify_joint_formulations.py` runs a full grid and
every formulation on the four-hour reference morning with four variables (deck_3's
coordinates and two weight coordinates), sharing one outcome store. One run with a
5^4 grid, budget 60 for the joint solves, and 20 per block or nested level:

| Formulation | Objective | Designs | New simulations |
| --- | --- | --- | --- |
| Grid, 5 points per variable | 0.569 | 625 | 500 |
| Joint, coordinate search | 0.538 | 55 | 44 |
| Joint, OMADS 2612.1 | 0.606 | 60 | 41 |
| Alternating (layout, then weights) | 0.524 | 150 | 94 |
| Nested (layout outer, weights inner) | 0.538 | 17 outer | 192 |

The formulations stop at different designs (0.52–0.61), and three beat the coarse
grid. (OMADS 2610 stopped at 0.590 with the unit-cube adapter; the 2612.1 poll takes
a different path on this plateau-ridden objective.) The objective is piecewise constant in the weights (small changes either flip
discrete dispatch choices or do nothing), so each local search can stop on a
different plateau. Treat agreement between formulations as a hypothesis to test with
several starts and larger budgets, not as a property of the method.

**Full Quebec problem: coupled against single-subsystem formulations.**
`scripts/compare_formulations.py` solves the current fleet's joint problem (decks and
feature-scored weights, four training days, `alpha = 0.5`, shortfall price 0.05)
six ways. All use coordinate search from the same three starts (the baseline design
and two seeded random feasible designs) with about 150 designs each:

- **policy only:** the weights, at the baseline layout;
- **layout only:** the decks, with the baseline weights;
- **sequential:** the layout first, then the weights (half the budget each);
- **alternating:** two cycles of layout, then weights;
- **joint:** all nine variables at once;
- **nested:** the decks outside, each scored by an inner weight search. It needs two
  polls per level, so it used about twice the designs.

Cost counts every design a formulation evaluated, including designs an earlier run
had already simulated. Final designs were re-scored on the three validation days.
The baseline design scores 0.804 on training and 0.766 on validation; lower is
better. Raw results are in
[docs/results/formulations/](results/formulations/README.md).

| Formulation | Baseline start | Random start 1 | Random start 2 | Validation (mean) | Designs per run |
| --- | --- | --- | --- | --- | --- |
| Policy only | 0.676 | **0.725** | **0.702** | **0.677** | 85 (converged early) |
| Layout only | 0.770 | 0.783 | 0.768 | 0.774 | 147 |
| Sequential | 0.743 | 0.733 | 0.800 | 0.751 | 141 |
| Alternating | 0.734 | 0.731 | 0.762 | 0.713 | 140 |
| Joint | **0.673** | 0.738 | 0.790 | 0.721 | 141 |
| Nested | 0.697 | 0.812 | 1.011 | 0.810 | 272 |

- **From the baseline start (the fair head-to-head), joint is best and policy only
  is within 0.003.** Their validation scores are also nearly equal (0.660 and
  0.659). The nested formulation is third (0.697) at twice the cost. Alternating and
  sequential stop earlier (0.734, 0.743), and layout alone barely moves (0.770).
- **Almost all the gain comes from the dispatch weights.** Every good design lowers
  the cost weight (0.25 to 0.03–0.15) and raises the mill weight (0.45 to
  0.5–0.68). Moving the decks alone improves the objective by about 0.03; tuning
  the weights alone improves it by about 0.13.
- **The layout–policy coupling is weak in this yard.** Coupling the two buys at most
  0.003 over optimizing the policy alone, within the noise of a single start. The
  pile-placement trade-off (piles near the bays against near the mill) is small
  next to the dispatch decisions.
- **Random starts penalize the coupled formulations.** Policy only keeps the
  baseline layout, but the others must also recover from a random deck layout. Their
  final travel (1.03–1.49 times FIFO's) shows that they often did not within 150
  designs: with nine variables, a coordinate poll costs 18 designs, so the search
  moves slowly.
- **The nested formulation is not worth its cost here.** It matched neither joint nor
  policy only, and from a poor start its small outer budget left it worst (1.011).

The theory still holds: with unlimited budgets, nested equals joint and both are at
least as good as either subsystem alone. What the comparison measures is practical.
At a fixed, modest budget, the cheapest effective formulation is to optimize the
weakly coupled subsystem that matters (here, the policy). A joint search adds little
and costs more per step. A larger layout trade-off would need a yard where deck
placement drives more of the travel, for example many more piles or longer
retrieval distances.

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
  [the check](#epsilon-constraint-check-of-the-weighted-sum-front)).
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

**Training on the reference days only failed validation.** The first Quebec sweep
trained on the three reference days, where no design ever starves the mill, so the
shortfall price never bound. Optimized weights cut the cost weight (0.25 to
0.03–0.06) and the mill weight (0.45 to 0.29) and, on the busier validation days,
left 13–22 t/day of demand unmet where the baseline left none. The training set now
includes the peak day (`training4days`): the baseline design leaves about 4 t of
shortfall there, so the price acts during training.

**Fleet sweeps on the four training days** (`scripts/pareto_fleets.py` on
`fleet/3areas_quebec__training4days__mixed_fleets.yaml`; joint decks and weights;
coordinate search, 120 designs per solve; alphas 1, 0.75, 0.5, 0.25, 0.1; price
0.05; about 1 700–1 900 simulations and 7–10 minutes per fleet with 8 workers).
Every fleet is relative to the **current fleet's** FIFO, on training and held-out
days alike, so the numbers compare across fleets. Shortfall is in tonnes per day.

| Fleet | Baseline design: training (validation) wait / travel | Optima, alpha 0.75–0.1: training wait / travel | Same optima, validation wait / travel / shortfall |
| --- | --- | --- | --- |
| heavy2+light1 (current) | 0.52 / 0.99 (0.47 / 0.97) | 0.39–0.41 / 0.92–0.95 | 0.35–0.36 / 0.96–0.97 / 0 |
| heavy3 | 0.46 / 0.73 (0.41 / 0.71) | 0.34–0.36 / 0.70–0.75 | 0.32–0.37 / 0.70–0.72 / 0.13 |
| heavy4 | 0.24 / 0.73 (0.21 / 0.68) | 0.10–0.11 / 0.68–0.72 | 0.11–0.12 / 0.68–0.70 / 0 |
| heavy2+light2 | 0.28 / 1.08 (0.27 / 1.08) | 0.13–0.14 / 1.04–1.08 | 0.15 / 1.01–1.04 / 0 |
| heavy3+light1 | 0.24 / 0.96 (0.23 / 0.87) | 0.11 / 0.89–0.92 | 0.12 / 0.86–0.88 / 0 |
| heavy3+light2 | 0.19 / 1.01 (0.18 / 0.93) | 0.06 / 0.97–1.01 | 0.06–0.07 / 0.92–0.98 / 0–0.13 |

![Pareto fronts of six loader fleets on the training days and their optima on the validation days](images/quebec_fleet_fronts.png)

The raw results (every design, each optimum, and its validation point) are in
[docs/results/quebec_fleet_sweeps/](results/quebec_fleet_sweeps/).

What it shows:

- **Adding the peak day fixed validation.** On the current fleet, every optimum's
  validation shortfall is now 0 (it was 13–22 t/day), at the cost of somewhat higher
  wait (0.35–0.36 of FIFO's on validation, against 0.31–0.35).
- **Joint optimization alone cuts wait by about a quarter on the current fleet**
  (baseline design 0.47 to 0.35–0.36 of FIFO's on validation; 0.52 to 0.39–0.41 on
  training) with about the same travel.
- **Heavy loaders beat light ones at every fleet size, when every km costs the
  same.** Three heavy loaders do better than the current two heavy plus one light on
  both wait and travel, and four heavy beat both four-loader mixes. A light loader
  carries 15 t, so it drives about 2.5 times as far per tonne (see the loader
  breakdown below). If a light loader's km costs less than about half a heavy
  loader's, the mixed fleets match or beat the all-heavy ones. (The light loader's
  capacity is an assumption; see the log yard notes.)
- **A fifth loader trades travel for wait.** Three heavy plus two light wait less
  than four heavy (0.06 against 0.10–0.11 of FIFO's wait) but travel about 40% more
  (0.97–1.01 against 0.68–0.72).
- **The wait-travel trade-off within a fleet is narrow** (a few hundredths in
  each). `alpha = 1` (travel ignored) gives slightly lower wait at up to three times
  the travel; any `alpha` from 0.75 down picks nearly the same designs. The fleet
  choice matters far more than `alpha`. The
  [epsilon-constraint check](#epsilon-constraint-check-of-the-weighted-sum-front)
  explains why: the front has a sharp knee, and every `alpha` lands on it.
- **Optima transfer to the held-out days** within about 0.04 in wait and travel.
  Shortfall stays at or near 0 (at most 0.13 t/day).

**Travel by loader type.** `scripts/loader_breakdown.py` re-runs every saved design
and splits travel by loader and job type
([loader_breakdown.csv](results/quebec_fleet_sweeps/loader_breakdown.csv); the table
is in the [results README](results/quebec_fleet_sweeps/README.md#travel-by-loader-type)).

- **A light loader drives about twice as far as a heavy one** (16–25 km/day against
  7–14) and about 2.5 times as far per tonne moved (0.017–0.020 km/t against
  0.006–0.008), because it carries 15 t a trip instead of 35 t.
- **The policy makes the light loaders the mill feeders.** Retrieval is 26–34% of
  a light loader's travel but 7–16% of a heavy loader's; the light loader in the
  current fleet delivers about 630 t/day to the mill, a heavy one about 225 t.
  Their higher speed suits the repeated pile-to-mill runs.
- **Most travel is empty driving to the next job** (55–72% for every loader): returns
  from a deck to its bay and moves between areas, which make up most of the gap to
  the paper's 21 km/day.
- **Whether light loaders pay off depends on their running cost per km.** With
  every km weighted equally, heavy loaders win. A mixed fleet matches the travel
  cost of the all-heavy fleet it competes with when a light loader's km costs about
  **0.4–0.6** of a heavy loader's. See
  [which fleet is preferable](#which-fleet-is-preferable-and-under-what-assumptions).

Fleet cost is not part of these numbers; read the table with each fleet's loader
count (and, if priced, its relative cost) as the third axis. The relative objective
weights every loader's km equally; a per-type cost per km would be needed to
optimize with the light loaders' lower operating cost.

### Epsilon-constraint check of the weighted-sum front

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
and each cap warm-starts from the best stored design within it. The check
(`scripts/epsilon_constraint.py`) was first run on the current fleet (heavy2+light1)
on the joint Quebec problem, then repeated on the other five fleets
([all six fleets](#all-six-fleets)). On the current fleet:

1. **The alpha sweep was re-run.** It reproduced all five saved optima exactly.
2. **Ten caps, epsilon = 0.90–1.30, were solved twice, each from a copy of the
   sweep's store:**
   - with coordinate search (the sweep's solver, which ranks designs by violation
     first);
   - with OMADS 2612.1, with the travel cap as a progressive barrier.

   Each solve had 120 designs. The extra search cost 4 032 and 2 340 simulations
   (about 18 minutes each with 8 workers), against 1 864 for the alpha sweep.

| Travel cap | Alpha sweep's best within the cap: wait @ travel | Coordinate epsilon solve | OMADS (PB) epsilon solve |
| --- | --- | --- | --- |
| 0.90 | none without heavy wait | 3.385 @ 0.862 | 4.582 @ 0.715 |
| 0.92 | 0.412 @ 0.918 (2.5 t shortfall) | 0.411 @ 0.919 (2.5 t) | 0.409 @ 0.920 (1.25 t) |
| 0.93 | 0.402 @ 0.930 | **0.396 @ 0.919** | 0.400 @ 0.928 |
| 0.94 | 0.387 @ 0.936 | 0.386 @ 0.935 | 0.387 @ 0.936 |
| 0.95 | 0.387 @ 0.936 | **0.376 @ 0.942** | 0.387 @ 0.936 |
| 0.96 | 0.387 @ 0.936 | **0.376 @ 0.942** | 0.376 @ 0.951 |
| 0.98–1.30 | 0.376 @ 0.961 | **0.374 @ 0.942** | 0.376 @ 0.961 |

Training days, relative to FIFO; zero shortfall unless stated. In bold: designs
that dominate everything the alpha sweep found.

![Weighted-sum front against the epsilon-constraint front, whole and zoomed on the knee](results/epsilon_constraint/heavy2+light1/epsilon_check.png)

What it shows:

- **The front has a sharp knee at about 0.92 of FIFO's travel.**
  - *Above the knee, wait barely moves.* It falls from 0.40 to 0.374 of FIFO's by
    travel 0.94, then stays flat; the lowest wait found, 0.363, needs 1.32 of FIFO's
    travel.
  - *Below the knee, wait explodes.* A cap of 0.90 already costs 3.4 times FIFO's
    wait (at travel 0.86), and travel 0.71 costs 4.6 times.
  - *This is why `alpha` barely mattered in the fleet sweeps.* Every `alpha` from
    0.1 to 0.75 lands at the knee. A weighted sum would need `alpha` below about
    0.02 to step off it.
- **The weighted sum misses no part of the front that matters.** With the epsilon
  sweeps, the front without shortfall has 28 points; 9 are supported (each
  minimizes some weighted sum).
  - *Near the knee,* the unsupported points sit within 0.001 of the convex hull:
    noise-level dents, not a hidden region.
  - *Genuine non-convexity* appears only on the low-travel branch (travel
    0.71–0.86, wait 3–10 times FIFO's), which no yard would choose.
- **The alpha sweep's optima were not fully converged.** At the knee,
  coordinate-search epsilon solves found designs that dominate them:
  - 0.374 @ 0.942 against the `alpha = 0.5` optimum's 0.395 @ 0.942, about 5% less
    wait;
  - 0.396 @ 0.919 against the `alpha = 0.25` and 0.1 optima's 0.405 @ 0.924.

  These designs are supported, so a weighted sum could have reached them. The gap
  comes from search budget (about 1 000 more designs), not the scalarization. The
  sweep's `alpha = 0.75` and 0.5 optima were also dominated by a design a later
  `alpha` found (0.387 @ 0.936). Building the front from every simulated design
  already corrects for that.
- **The training gains don't carry over to validation.**
  - The best coordinate design (0.374 training wait) scores 0.363 wait and 0.975
    travel on the held-out days, against 0.357 and 0.971 for the `alpha = 0.5`
    optimum.
  - Every optimum at the knee, from any method, validates at 0.33–0.38 wait and
    0.93–0.98 travel with zero shortfall.
  - Differences of 0.01–0.02 in training wait are below what the training days can
    resolve. For decisions, the alpha sweep's front is accurate enough.
- **The two solvers differ.** At the same budget, coordinate search improved more
  at the knee, while OMADS mostly re-found the sweep's designs. OMADS went further
  along the low-travel branch (0.715 against 0.862 travel at a cap of 0.90). Both
  met every cap. At a cap of 0.92, neither found a design without shortfall: the
  cap sits right at the knee.

#### All six fleets

The same check ran on every fleet of the [fleet sweeps](#pareto-sweep), with the
caps placed relative to each fleet's knee: 0.975, 0.995, 1.005, 1.015, 1.03, 1.04, 1.06, 1.08, 1.2 and 1.4 times it.
The knee is the least travel among the alpha sweep's designs that have no shortfall
and wait at most 1.5 times the least wait. (Without the wait condition, a design
that barely moves the loaders, at about 0.2 travel and 20 times FIFO's wait, would
count as the knee.) The multiples reproduce the current fleet's grid. Each fleet
took about 7 300–8 200 simulations, 35–60 minutes with 8 workers.

| Fleet | Knee travel | Alpha optima: wait (travel) | Least wait found | Best wait below the knee (cap 0.975–0.995 × knee) | Front points (supported) | Largest hull gap near the knee | Largest wait gain over an alpha optimum | Validation near the knee: wait (travel) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heavy2+light1 | 0.924 | 0.394–0.405 (0.924–0.952) | 0.363 | 3.39 | 32 (8) | 0.001 | 0.023 | 0.33–0.38 (0.93–0.98) |
| heavy3 | 0.700 | 0.336–0.355 (0.700–0.749) | 0.291 | 1.63 | 22 (6) | 0.032 | 0.028 | 0.31–0.37 (0.70–0.73) |
| heavy4 | 0.683 | 0.103–0.105 (0.683–0.715) | 0.094 | 1.80 | 40 (7) | 0.003 | 0.008 | 0.107–0.120 (0.68–0.73) |
| heavy2+light2 | 1.044 | 0.131–0.144 (1.044–1.082) | 0.127 | 3.28 | 12 (3) | 0.011 | 0.006 | 0.131–0.152 (1.00–1.05) |
| heavy3+light1 | 0.891 | 0.105–0.109 (0.891–0.921) | 0.096 | 2.89 | 26 (7) | 0.003 | 0.012 | 0.116–0.123 (0.85–0.88) |
| heavy3+light2 | 0.970 | 0.062–0.064 (0.970–1.012) | 0.057 | 0.25 | 31 (6) | 0.002 | 0.007 | 0.064–0.072 (0.92–0.98) |

Training days, relative to the current fleet's FIFO as in the fleet sweeps, zero
shortfall (at most 0.13 t/day on the validation days). "Alpha optima" are `alpha` =
0.75 to 0.1. The front points are the non-dominated designs without
shortfall, from every sweep. "Near the knee" means at least 0.99 of the knee's
travel and at most 1.5 times the least wait. Every fleet's alpha sweep reproduced
its five saved optima. Per-fleet tables and figures are in
[the results folder](results/epsilon_constraint/README.md), and the whole table is
[summary.csv](results/epsilon_constraint/summary.csv).

![Each fleet's knee: weighted-sum and epsilon-constraint fronts and optima](results/epsilon_constraint/fleet_knees.png)

What the other fleets add:

- **Every fleet has the same sharp knee.** Capping travel 0.5–2.5% below the knee
  multiplies wait by 4 to 30, to 1.6–3.4 times FIFO's wait on five fleets. Even
  heavy3+light2, the most forgiving fleet, goes from 0.062 to 0.25. Above the knee,
  any amount of extra travel buys only 0.01–0.06 of FIFO's wait. Every `alpha` from 0.1 to 0.75 lands
  on the knee for every fleet.
- **The weighted sum reaches the front that matters on five fleets.** Near the knee,
  unsupported points sit within 0.011 of the convex hull. The exception is heavy3:
  its front drops from 0.344 to 0.311 wait between travel 0.706 and 0.710, so the
  points just left of that step (0.70–0.71 travel) are 0.03 above the hull. No
  weighted sum picks them, but they offer about 1% less travel for 0.03 more wait,
  which no yard would want either.
- **The epsilon solves beat the alpha optima only slightly on training** (0.006–0.028
  of FIFO's wait, largest on heavy3 and heavy2+light1). With the hull gaps this
  small, the gap is search budget, as on the current fleet.
- **On the held-out days, those gains are noise.** Comparing each fleet's best epsilon
  design with its best alpha optimum (wait on validation days):

  | Fleet | Best alpha optimum | Best epsilon design |
  | --- | --- | --- |
  | heavy2+light1 | 0.351 | 0.363 |
  | heavy3 | 0.321 (0.13 t shortfall) | 0.318 |
  | heavy4 | 0.120 | 0.114 |
  | heavy2+light2 | 0.146 | 0.131 |
  | heavy3+light1 | 0.120 | 0.116 |
  | heavy3+light2 | 0.069 | 0.072 (0.13 t shortfall) |

  The epsilon design waits less on four fleets and more on two, by at most 0.015.
  The largest gain, heavy2+light2's 0.015 (about 10%), came from a training gain of
  only 0.004, so it is more likely day-to-day variation than a better design.
- **Neither solver dominates.** Above the knee, OMADS (PB) found the lowest wait on
  heavy3, heavy2+light2 and heavy3+light2, and coordinate search on heavy2+light1,
  heavy4 and heavy3+light1. Below the knee the two alternate too. That fits two
  local searches with 120 designs each.
- **The fleet ranking is unchanged.** Wait at the knee orders the fleets as in the
  fleet study (heavy3+light2 < heavy4 ≈ heavy3+light1 < heavy2+light2 < heavy3 <
  heavy2+light1), and no epsilon design moves a fleet past another.

**Bottom line.** The earlier conclusions stand for every fleet. Within a fleet there
is essentially one sensible operating point, the knee (on the current fleet, about
0.36 of FIFO's wait and 0.92–0.97 of its travel on the validation days). The weighted
sum finds it, and the epsilon-constraint method adds nothing that survives the
held-out days. The real decision is the fleet, not `alpha`.

The raw results are in [docs/results/epsilon_constraint/](results/epsilon_constraint/README.md).

### Which fleet is preferable, and under what assumptions

No costs enter this study. The fleets differ in three things: truck wait, loader
travel, and how many loaders of each type must be owned. Which fleet is
preferable depends on how those are valued. Below, `r` is a light loader's
running cost per km as a fraction of a heavy loader's (fuel, maintenance). Smaller
machines usually burn less fuel per km, so `r < 1` is likely. Waits are the optima's
range for `alpha` 0.75 to 0.1 on the training days, relative to the current fleet's
FIFO. Break-even values of `r` come from the loader breakdown and hold on the
validation days and across `alpha`.

| Fleet | Loaders | Wait | Light loaders' share of travel |
| --- | --- | --- | --- |
| heavy2+light1 (current) | 3 | 0.39–0.41 | about half |
| heavy3 | 3 | 0.34–0.36 | none |
| heavy4 | 4 | 0.10–0.11 | none |
| heavy3+light1 | 4 | 0.11 | about 40% |
| heavy2+light2 | 4 | 0.13–0.14 | about 65% |
| heavy3+light2 | 5 | 0.06 | about 60% |

- **Three loaders: replace the light loader with a heavy one** (heavy3 over the
  current fleet) unless `r` is below about **0.45–0.6**. Heavy3 waits less in every
  case. Its travel costs less unless the light loader's km are that cheap. So even
  at low `r`, the current fleet is preferable only if the light machine is also
  meaningfully cheaper to own.
- **Four loaders: heavy3+light1 if `r` is below about 0.4–0.55, heavy4 otherwise.**
  The two wait the same (0.10–0.11 of FIFO's). Below the break-even, heavy3+light1
  costs less to run, and probably to own, since one machine is smaller. Above it,
  heavy4 wins on travel.
- **Heavy2+light2 is preferable only if `r` is below about 0.4–0.55 and the second
  light machine's ownership saving outweighs slightly longer waits** (0.13–0.14
  against 0.10–0.11).
- **Five loaders (heavy3+light2) is preferable when truck wait is valued highly.** It
  cuts wait from about 0.10 to 0.06 of FIFO's. Its travel costs no more than heavy4's
  when `r` is below about 0.5. The question is whether the fifth machine's ownership
  cost is worth that 40% cut in wait.
- **Fleet size matters more than composition.** Going from three loaders to four
  cuts wait from about 0.35–0.40 to 0.10–0.11 of FIFO's; the fifth loader adds much
  less. A fourth loader is preferable whenever the value of about a quarter of
  FIFO's daily truck wait exceeds its ownership and operating cost.

These statements also assume the light loader's 15 t capacity (not given in the
paper). A larger light loader would make fewer trips, so the mixed fleets would
break even at a higher `r`. To rank fleets under real costs, give the relative objective a
per-loader-type cost per km and price loader ownership.

## Decision-sequence benchmark: lessons from the first attempt

The goal is an upper-bound benchmark: for one fixed scenario, find the best
sequence of dispatch decisions and measure how far the feature-scored policy falls
short of it. The `ben-dev` branch tried this by giving OMADS a fixed-length vector
of action codes, which a `DecisionSequencePolicy` replayed. That code was removed
here, but it is still on `ben-dev`. The redesign options (rollout, beam search,
MCTS, branch-and-bound, and the engine support each needs) are compared in
[tree_search.md](tree_search.md). Lessons for a redesign:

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
