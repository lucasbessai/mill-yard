# Results

Saved outputs of finished studies, one folder per study. Each folder's README gives
the question, the exact command, the code version, and what every file holds. The
findings across the Quebec studies are summarized in
[quebec/README.md](quebec/README.md); the methods are in
[docs/optimization.md](../docs/optimization.md).

Some saved files are also inputs: later studies and the presentation GIFs read saved
`pareto.json` files from the fleet and regime sweeps. Don't edit saved results by
hand; re-run the study instead.

## Index

| Folder | Question | Script (in `scripts/studies/`) |
| --- | --- | --- |
| [quebec/fleet_pareto/](quebec/fleet_pareto/README.md) | What wait-travel trade-off does each of six loader fleets reach with jointly optimized decks and dispatch weights, and how is travel split by loader type? | `fleet_pareto.py`, `fleet_loader_breakdown.py` |
| [quebec/epsilon_constraint/](quebec/epsilon_constraint/README.md) | Does the weighted-sum alpha sweep miss any part of each fleet's front? | `epsilon_constraint.py` |
| [quebec/formulations/](quebec/formulations/README.md) | Does optimizing layout and policy together beat optimizing either alone, or decomposed formulations? | `formulations.py` (`formulations_grid_check.py` is the small grid check; it prints its table) |
| [quebec/regime_sweeps/](quebec/regime_sweeps/README.md) | How do designs tuned on regular-only or peak-only days hold up on held-out days of both kinds? | `regime_sweeps.py`, `plot_regime_sweeps.py`, `package_regime_sweeps.py` |
| [quebec/layout_multistart/](quebec/layout_multistart/README.md) | Does joint optimization find the same deck positions from different starting layouts? | `layout_multistart.py`, `plot_layout_multistart.py` |
| [quebec/peak_transfer_and_paper_checks/](quebec/peak_transfer_and_paper_checks/README.md) | Do the fleet-sweep optima hold on held-out peak days, and how do the paper's queue rules compare? | `peak_transfer_and_paper_checks.py` |
| [quebec/slsqp_polish/](quebec/slsqp_polish/README.md) | Does SLSQP improve the current fleet's joint optimum, and how does it do from the baseline? | `slsqp_polish.py` |
| [quebec/landscape/](quebec/landscape/README.md) | What does the joint objective look like: coarse slices through the baseline, fine slices through the optimum? | `landscape.py` |
| [quebec/solver_comparison/](quebec/solver_comparison/README.md) | How do coordinate search, OMADS (three seeds, with and without search) and SLSQP compare on the joint problem at the same budget? | `solver_comparison.py` |
| [quebec/cost_weight_bound/](quebec/cost_weight_bound/README.md) | Is the design on the zero-cost-weight bound, found by the landscape sweep, better than the optimizers' results, and a local minimum? | `cost_weight_bound.py` |
| [quebec/timing/](quebec/timing/README.md) | How long does one simulated day take, and how does a batch scale with worker processes? | `timing.py` |
| [quebec/wait_statistics/](quebec/wait_statistics/README.md) | What do FIFO and each cited design do per truck: mean, 95th-percentile and maximum wait, cycle time, travel? | `wait_statistics.py` |
| [quebec/dispatch_search/](quebec/dispatch_search/README.md) | How often does greedy dispatch search pick a different set than exhaustive search, and how much faster is it? | `dispatch_search.py` |
| [quebec/policy_slsqp/](quebec/policy_slsqp/README.md) | Does SLSQP work on the dispatch weights (current objective), and how much does it depend on start and step? | `policy_slsqp.py` |
| [archive/quebec_policy_slsqp/](archive/quebec_policy_slsqp/README.md) | (Archived, earlier objective) Tuned FIFO, MADS, and SLSQP dispatch policies; superseded by `quebec/policy_slsqp/`. | Run on `feature-mdo-smoothness`; the current runner is `policy_slsqp.py` |

## Adding a study

1. Write the script in `scripts/studies/`, named after the study. Run it from the
   repository root, and have it write to `runs/` (gitignored) by default.
2. When the study is finished, copy its outputs to `results/<family>/<study>/`, with a
   README covering the question, the exact command, the commit, the setup, and each
   file.
3. Add a row to the index above, and summarize what it found in the family's README
   (for example [quebec/README.md](quebec/README.md)).

Studies that are superseded (a changed objective or model) move to `archive/` with a
note saying why.

## Moved paths

These folders lived under `docs/results/` until 2026-12-02, and some scripts had
other names. Logs and manifests saved before then (`run_log.txt`, `manifest.json`)
still show the old paths.

| Old | New |
| --- | --- |
| `docs/results/quebec_fleet_sweeps/` | `results/quebec/fleet_pareto/` |
| `docs/results/epsilon_constraint/` | `results/quebec/epsilon_constraint/` |
| `docs/results/formulations/` | `results/quebec/formulations/` |
| `docs/results/quebec_regime_sweeps/` | `results/quebec/regime_sweeps/` |
| `docs/results/quebec_layout_multistart/` | `results/quebec/layout_multistart/` |
| `docs/results/quebec_quick_additions/` | `results/quebec/peak_transfer_and_paper_checks/` |
| `docs/results/quebec-policy/` | `results/archive/quebec_policy_slsqp/` |
| `scripts/pareto_fleets.py` | `scripts/studies/fleet_pareto.py` |
| `scripts/loader_breakdown.py` | `scripts/studies/fleet_loader_breakdown.py` |
| `scripts/epsilon_constraint.py` | `scripts/studies/epsilon_constraint.py` |
| `scripts/compare_formulations.py` | `scripts/studies/formulations.py` |
| `scripts/verify_joint_formulations.py` | `scripts/studies/formulations_grid_check.py` |
| `scripts/run_regime_sweeps.py`, `plot_regime_sweeps.py` | `scripts/studies/regime_sweeps.py`, `plot_regime_sweeps.py` |
| `scripts/run_layout_multistart.py`, `plot_layout_multistart.py` | `scripts/studies/layout_multistart.py`, `plot_layout_multistart.py` |
| `scripts/quebec_quick_additions.py` | `scripts/studies/peak_transfer_and_paper_checks.py` |
| `scripts/run_policy_slsqp.py` | `scripts/studies/policy_slsqp.py`, which now uses the general `slsqp` solver (`mill_yard/optimization/slsqp.py`) |
| `scripts/record_presentation_gifs.py` | `scripts/presentation/record_gifs.py` |
| `docs/images/quebec_fleet_fronts.png` | `results/quebec/fleet_pareto/fleet_fronts.png` |

## Rewritten commits

On 2026-12-03 the commit messages of `feature/mdo` from `1e4da84` onward were rewritten to
remove co-author trailers; the files are unchanged, but those commits have new hashes.
Saved outputs written before then (`git_revision` in `.json` files, `run_log.txt`) still
show the old hashes. The ones cited in this folder:

| Old | New | Commit |
| --- | --- | --- |
| `1e4da84` | `4aee8d4` | Check Quebec optima on held-out peak days and compare queue rules with the paper |
| `dc256f7` | `286058e` | Add the SLSQP polish study script |
| `8b53547` | `57b0ff1` | Record the SLSQP polish study on the joint Quebec problem |
| `e78cc49` | `3f9f341` | Add the timing, landscape, solver comparison and cost-weight bound studies |
| `4c7326f` | `dfb7a9b` | Add dispatch-only OMADS runs, per-truck wait statistics and the dispatch search study |

