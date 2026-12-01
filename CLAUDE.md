# CLAUDE.md

Guidance for Claude Code when working in this repository. The [README](README.md) is the
user-facing manual (full CLI options, GUI controls, policy descriptions). This file covers what a
contributor needs before changing code.

## Project

`mill-yard` is a MECH559 (McGill) course project: a SimPy discrete-event simulation of a forestry
mill yard. Trucks arrive, queue in unloading areas, and occupy bays. Loaders move wood from trucks
to piles and infeeds, and mills consume from the infeeds. Dispatch policies decide loader
assignments. The model is deterministic, and the example data is illustrative, not calibrated.
Policy weights and yard layout can be optimized separately or jointly (`mill-yard optimize`), and
loader fleets are enumerated around any problem (`mill-yard fleet`). The objective is wait and
travel relative to FIFO with a Pareto weight, plus priced shortfall. Stochastic inputs and
backward replay are not built yet.

Units are fixed everywhere: **minutes, metres, tonnes**. Speeds are m/min, and handling and
consumption rates are t/min.

## Commands

The project uses uv and Python 3.12 (`.python-version`). Run commands from the repo root. On
Windows/PowerShell, use `uv run` or activate `.venv\Scripts\Activate.ps1`.

```powershell
uv sync --all-extras --group dev          # full dev environment (Arcade GUI + OMADS/SciPy extras)
uv run pytest                             # all tests; pytest-xdist runs them in parallel (-n auto)
uv run pytest tests/policies/test_fifo.py # one file
uv run pytest tests/simulation/test_engine.py -k horizon -n 0   # one test, no xdist (easier debugging)
uv run ruff check --fix . ; uv run ruff format .                # what the pre-commit hooks run
uv run mill-yard run configs/experiments/traffic/1area_shared__003trucks_1loader_180min.yaml --policy fifo --validate
uv run --extra gui mill-yard gui <experiment.yaml> [--backend tkinter] [--human]
uv run mill-yard gui <experiment.yaml> --policy fifo --gif runs/fifo.gif   # headless GIF, no window
uv run mill-yard optimize configs/optimization/layout/1area_multi_mill__004trucks__2piles.yaml --budget 20
uv run mill-yard fleet configs/optimization/fleet/3areas_quebec__training4days__heavy_fleets.yaml --workers 8
uv run mill-yard pareto configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml --method coordinate --budget 40 --workers 8
uv run python scripts/compare_traffic.py  # policy comparison batches; these scripts print CSV
```

`scripts/` holds standalone tools over the Python API: `compare_traffic.py`,
`compare_queues.py`, `compare_feature_profiles.py`, `compare_objectives.py` (rank automated
policies by objective), `compare_optimizers.py` (same problem, several solvers),
`sweep_policy_weights.py` (one-at-a-time weight sensitivity), and
`generate_log_yard_schedules.py` (see Configuration). `scripts/studies/` holds the script
behind each `results/` folder, named after it, and `scripts/presentation/` the GIF recorder.
Scripts resolve paths from the repo root (`ROOT = Path(__file__).resolve().parents[N]`) or
expect to be run from it. Study code that works on only one problem stays in its script
(for example SLSQP in `studies/policy_slsqp.py`), not in `mill_yard`.

`results/` holds finished studies (`quebec/`, plus superseded ones in `archive/`), indexed
by [results/README.md](results/README.md); `results/quebec/README.md` summarizes the
findings. Studies write to `runs/` and are copied to `results/` once finished, with a
README giving the command and commit. Some saved results are inputs to later studies
(`pareto.json`), so don't edit them by hand.

- The full test suite is slow (~7 min, ~510 tests). Run the relevant test file first. A
  "tk wasn't installed properly" message and one skipped test are expected when Tk is unavailable.
- Ruff uses line length 100, targets py312, and enables rules `E,F,I,B,UP,SIM,C4,NPY,PT,RUF`
  (E501 ignored). `mill_yard` is first-party for isort.
- `--validate` turns on `model.invariants.check_invariants` at every transition. Use it when you
  change engine or feasibility code.
- `runs/` (saved outputs) and `docs/dev_materials/` (team notes, course material, and the
  presentation build) are gitignored; don't commit them unless asked.

## Architecture

The execution path is `config.loader` → `YardScenario` → `YardSimulation` (SimPy) ↔
`DispatchPolicy` → `Recorder` → `YardResult`. UML diagrams live in `docs/`:
`uml_simulation.dot` (simulation), `uml_optimization.dot` (optimization), and `uml.dot`
(combined reference), each rendered to `docs/images/<name>.png`. When classes change, update
the affected focused diagram and the combined one, then re-render with
`dot -Tpng -Gdpi=150 docs/<name>.dot -o docs/images/<name>.png` (Graphviz).

`src/mill_yard/` packages:

- `model/`: no SimPy here.
  - `scenario.py`: immutable specs (`YardScenario`, `StopSpec`, `PileSpec`, `InfeedSpec`,
    `LoaderSpec`, `UnloadingAreaSpec`).
  - `configuration.py`: the split-input dataclasses (`YardDesign`, `TruckSchedule`,
    `InitialConditions`) and `compose_scenario`, which resolves them into a `YardScenario`.
  - `types.py`: shared value types (`Point`, `Arrival`, `ConfigurationSource`).
  - `queues.py`: queue and truck-wait helpers shared by policies and metrics.
  - `state.py`: mutable `YardState` and `Assignment`.
  - `feasibility.py`: `candidates`, `reserve`, and `validate_joint`.
  - `timing.py`: travel and handling durations. Policies and execution both use it.
  - `invariants.py`: conservation and capacity checks.
- `simulation/`:
  - `engine.py`: `YardSimulation` and `run_yard`.
  - `loaders.py`: job phases (travel → handling slot → pickup → travel → slot → deposit).
  - `trucks.py`: area-specific arrivals and bay admission.
  - `consumption.py`: analytical infeed consumption plus boundary/starvation events.
  - `result.py`: `YardResult`, the value returned by a finished run.
- `policies/`: one module per policy. `factory.py` is the registry: one `PolicySpec` per name
  (builder, parameter type, FIFO-family flag, automated flag). `POLICY_NAMES` and
  `create_policy` derive from it. Registered names: `threshold`, `random`, `scored`, `human`,
  `feature-scored`, `fifo`, `empty-queue-first`, `longest-queue-first`. Shared helpers live in `features.py`, `bay_release.py`, and
  `truck_dispatch.py`.
- `config/`: strict YAML adapters. `loader.py` composes split inputs. `policy.py` loads
  policy/feature YAML. `optimization.py` loads problem YAML (`kind: policy_optimization`,
  `layout_optimization`, or `joint_optimization`). `fleet.py` loads `kind: fleet_study`.
- `records/`: `Recorder` (summary/events/snapshots), event schema (`SCHEMA_VERSION = 4` in
  `events.py`), and `persistence.py`, which writes `runs/<id>/{metadata,summary}.json` and
  `events.jsonl`.
- `evaluations/`: `metrics.py` (pure metric functions), `objective.py` (the objective
  shared by every optimization problem: fixed-reference `ObjectiveParameters` or
  FIFO-relative `RelativeObjective`), and `runs.py`. `runs.py` has `PolicyRun`
  (one picklable, scored policy run) and `RunPool` (serial or process-parallel, in order).
  Problems and the comparison scripts all run simulations through it.
- `optimization/`: see [docs/optimization.md](docs/optimization.md). Problems
  (`policy.py`, `layout.py`) implement the `Problem` protocol in `problem.py`. Each maps a
  bounded design vector to an `Evaluation` (objective, constraints `g <= 0`). Solvers (`omads.py`,
  `coordinate_search.py`, `differential_evolution.py`) are selected by `solve.py` and must work
  on any problem. Simulation-backed problems expose `jobs(x)` (PolicyRuns) and `reduce(x,
  outcomes)`, so `CachedProblem` can batch and parallelize them (`SolverSettings.workers`).
  `policy.py` optimizes any parameterized policy through a `ParameterSpace`. The two spaces are
  `weight_space.py` (feature weights, stick breaking) and `parameter_space.py` (`FieldSpace`,
  bounded fields of any parameter dataclass). `fleet.py` enumerates loader fleets around
  any problem (`FleetStudy`: screen or optimize each fleet). `joint.py` composes layout and
  policy into `JointProblem` and provides the decomposed formulations (`RestrictedProblem`,
  `alternate`, `NestedProblem`) used to check it. `pareto.py` sweeps the relative objective's
  `alpha` (`mill-yard pareto`), builds the front from every simulated design, and re-scores
  optima on held-out days. `sweeps.py` samples objective landscape slices
  (`scripts/sweep_landscape.py`). `results.py` writes `runs/optimization/...` output, and
  `plots.py` draws convergence and layout figures (matplotlib).
- `scenarios/`: scenario generators. `log_yard_2010.py` samples `3areas_quebec` days from the
  published study's data.
- `gui/`: two frontends over one shared `session.SimulationSession`. `arcade_*.py` is the
  OpenGL frontend and the default (it needs the `gui` extra). `app.py` is Tkinter, selected with
  `--backend tkinter`. Each frontend is imported only when selected.
  `presentation.py` and `controls.py` hold the shared display and operator-draft logic.
  `configuration.py` (`ConfigurationDraft`) is the frontend-neutral input-file picker, and
  `tk_configuration.py` is its Tk dialog. `animation.py` is a headless third frontend: Pillow
  renders one or more sessions on a shared clock to an animated GIF (`mill-yard gui --gif`,
  `scripts/presentation/record_gifs.py`); it needs no display or `gui` extra.
- `cli/`: argparse entry point. `__init__.py` has `main`. `simulate.py` has `run`/`gui`, and
  `optimize.py` has `optimize`. It is a thin adapter over the Python API.

### Engine semantics (read before touching `simulation/`)

- **Same-time coordination:** physical events call `_wake()`. That schedules one
  `_CoordinationEvent` at SimPy priority 2, so it runs *after* all ordinary events at the same
  timestamp. It then advances consumption, admits trucks, settles starvation, and dispatches only
  if a dispatch was requested.
- **Horizon:** events at the inclusive horizon are processed, but no new jobs start at or after
  the horizon. Unfinished work stays unfinished; overtime is not simulated.
- **Dispatch:** the policy receives `deepcopy(state)` and a `PolicyContext`. The context
  deliberately **excludes future arrivals**, so never pass the scenario to a policy. The engine
  calls `validate_joint` on the whole assignment set before calling `reserve` on any assignment.
  Each job reserves source material and destination capacity up front.
- **Human/nonblocking:** a policy can return a `DecisionRequest`. `step()` then pauses with
  `pending_decision` set, and `submit_decision()` resumes. `run()` raises if input is needed.
  `TerminalHumanPolicy` is the blocking variant.
- **Single use:** `YardSimulation` instances can't be rerun. Create a new instance for each run.
- **Wake modes:** `interval` (default `wake_interval: 5`) or `policy`. In `policy` mode the policy's
  `wake_levels()` returns the inventory crossings to wake on.
- **Determinism:** equal-time arrivals are ordered by truck ID, free bays by YAML order, and
  handling slots by SimPy FIFO order. Policies must break ties deterministically. `random` is
  seeded (default 0).

### Adding or changing a policy

- Policies implement the structural `DispatchPolicy` protocol in `policies/base.py` without
  inheriting from it. They need `choose(state, context)` and `wake_levels(state, context)`. The
  optional `metadata()` method is saved in run metadata, and the optional `get_state()` method is
  recorded in snapshots.
- Register a new policy by adding a `PolicySpec` to `POLICIES` in `policies/factory.py`. The
  CLI, both GUIs, configs, and optimization read it from there. If it has a new parameter type,
  add a loader to `PARAMETER_LOADERS` in `config/policy.py` (strict YAML with its own `kind`).
  CLI parameter flags are policy-specific in `cli/simulate.py`. Passing a policy's flags with a
  different policy is an error, not silently ignored. Keep that behaviour.
- `scored` (original) and `feature-scored` are separate policies; keep `scored` unchanged.
  Feature-scored weights are ordered `truck, mill, inventory, cost, bay_release` and must sum
  to 1. Legacy profiles in `configs/policies/legacy/` must keep reproducing their versions.
  Details are in [docs/feature_scored_policy.md](docs/feature_scored_policy.md),
  [docs/fifo_policy.md](docs/fifo_policy.md), and [docs/queue_policies.md](docs/queue_policies.md).

### Optimization conventions

- Keep subsystems as separate `Problem`s, and keep solvers problem-agnostic. Coupled formulations
  (`JointProblem`, `NestedProblem`) compose problems; they don't modify them.
- Layout candidates edit `YardDesign` and go through `compose_scenario`; don't patch a
  resolved `YardScenario`.
- Optimize existing policies through a `ParameterSpace` (`FeatureWeightSpace` or `FieldSpace`);
  don't add parallel policy classes.
- Results must not depend on `workers`. Keep jobs independent, pure, and picklable (top-level
  classes, no lambdas or open files), and return outcomes in submission order.
- Problems' jobs record raw totals; `reduce` scores them with the problem's objective. Keep
  it that way: an `OutcomeStore` reuses simulations across objectives (Pareto sweeps).
  Relative-objective baselines are computed once on the baseline design and must stay fixed
  across designs and fleets.
- Evaluations are cached by design vector alone, which is valid only because each problem has a
  fixed `seeds` list (common random numbers). Keep that true when adding stochastic scenario
  samplers (`mill_yard.scenarios`): drive the sample from the `PolicyRun` seed.
- OMADS and SciPy are the optional `optimization` extra. Import them only inside their solver
  (`solve.require_method` checks availability), and guard tests with `pytest.importorskip`.
- OMADS is pinned to 2612.1 (the course's version). `optimization/omads.py` passes real
  bounds with `scaling: 1` and one barrier per constraint (`constraint_barriers`: `EB` for
  a priori constraints, `PB` for relaxable simulated outputs). It still isolates OMADS's
  global side effects (it replaces root logging handlers, leaves its log file open on Windows,
  resets warning filters, and seeds NumPy's global RNG) and reads the stop reason from the
  log's final code. Re-check these if you upgrade.
- A decision-sequence (tree search) benchmark is planned but needs a redesign. Read the design
  study and the first attempt's lessons in [docs/tree_search.md](docs/tree_search.md) before
  starting.

## Configuration

Scenarios are composed from three independent YAML files plus an experiment preset:

- `configs/yards/` holds geometry, capacities, equipment, and mill rates.
- `configs/truck_schedules/` holds arrivals and the default horizon.
- `configs/initial_conditions/` holds starting stock and loader positions. These must match an
  exact yard variant.
- `configs/optimization/{policy,layout,joint}/` holds optimization problems that reference the above;
  `configs/optimization/fleet/` holds fleet studies that reference a problem.
  The top-level `configs/optimization/feature_scored__*trainable_weights.yaml` files are
  feature-weight spaces (`kind: feature_weight_space`) that policy problems reference.
- `configs/policies/` holds policy parameter profiles (`legacy/` keeps old versions).
- `configs/experiments/` holds presets that reference the three files by paths **relative to the
  experiment file**.
- The `3areas_quebec` family (`experiments/log_yard/`) approximates a real yard from a
  published study ([docs/log_yard_2010.md](docs/log_yard_2010.md)). Its schedules are generated
  by `scripts/generate_log_yard_schedules.py` from `mill_yard.scenarios.log_yard_2010`. The
  `reference_day1-3` days train optimization problems; `validation_day1-3` (seeds 5-7) are held
  out, so never add them to a problem. Don't edit the schedules by hand (a test compares them
  with the generator).

Policy choice is deliberately not part of an experiment. Every file, including policy
parameter files and weight spaces, declares `kind` and `schema_version: 1`. The loader is
strict: unknown keys and duplicate keys are errors.
Follow the naming convention in [configs/README.md](configs/README.md):
`<Narea_family>__<variant>`, with three-digit truck counts and horizons. `configs/archive/` is
historical regression data and is excluded from comparison batches. More detail is in
[docs/configuration.md](docs/configuration.md).

## Tests

Tests are organized as
`tests/{config,evaluations,gui,optimization,policies,scenarios,simulation}/` plus
`test_cli.py`. The shared fixtures in `tests/conftest.py` (`tiny_yard`, `multi_area_yard`) build `YardScenario` objects
directly in Python. Build small scenarios inline the same way, not from YAML. GUI tests cover the
session, controls, and presentation logic. The `slow` marker is registered, and markers are strict.

## Docs to keep in sync

When behaviour changes, update the README and the relevant file in `docs/`:

- `model_assumptions.md`: the model contract.
- `discrete_event_simulation.md`
- the policy docs (`feature_scored_policy.md`, `fifo_policy.md`, `queue_policies.md`).
- `optimization.md`: problems, objective, solvers, and outputs (methods only; findings go in
  `results/`).
- `configuration.md`: input ownership, defaults, and the Python configuration API.
- `log_yard_2010.md`: if the `3areas_quebec` family or its generator changes.
- `configs/README.md`.
- `results/README.md` (the index) and the family's findings README when a study is added.
- the UML diagrams (see Architecture).

If you change saved output fields, bump `SCHEMA_VERSION` in `records/events.py`.
