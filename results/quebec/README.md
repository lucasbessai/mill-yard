# Quebec log yard: findings

What the optimization studies found on the `3areas_quebec` yard, an approximation of
a real Quebec sawmill yard ([log_yard_2010.md](../../docs/log_yard_2010.md)). The
methods (problems, the relative objective, solvers, the Pareto sweep) are described in
[docs/optimization.md](../../docs/optimization.md). Each section links to the folder
with its raw results, the command that produced them, and a README describing them;
[results/README.md](../README.md) indexes every folder.

Most studies optimize the joint problem
(`configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml`:
three decks and the feature-scored weights) on the four training days (reference days
1–3 and the peak day), and re-score the optima on the three held-out validation days.
Wait and travel are relative to FIFO on the baseline design, and lower is better. Each
section states its own setup.

Contents:

1. [Fleet screening at the baseline design](#fleet-screening-at-the-baseline-design)
2. [Joint against decomposed formulations](#joint-against-decomposed-formulations)
3. [Why the training set includes the peak day](#why-the-training-set-includes-the-peak-day)
4. [Fleet Pareto sweeps](#fleet-pareto-sweeps)
5. [Epsilon-constraint check of the weighted-sum front](#epsilon-constraint-check-of-the-weighted-sum-front)
6. [Which fleet is preferable, and under what assumptions](#which-fleet-is-preferable-and-under-what-assumptions)
7. [Landscape, solvers and the cost-weight bound](#landscape-solvers-and-the-cost-weight-bound)
8. [Other studies](#other-studies)

## Fleet screening at the baseline design

The two fleet studies in `configs/optimization/fleet/` enumerate fleets around the
joint problem on the four training days. Screening the mixed study at the baseline
design (sequential search; about 30 s with 8 workers):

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

## Joint against decomposed formulations

Raw results: [formulations/](formulations/README.md).

**Small simulation case.** `scripts/studies/formulations_grid_check.py` runs a full grid and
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

### Full problem: coupled against single-subsystem formulations

`scripts/studies/formulations.py` solves the current fleet's joint problem (decks and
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
The baseline design scores 0.804 on training and 0.719 on validation; lower is
better. Raw results are in
[formulations/](formulations/README.md).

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

## Why the training set includes the peak day

**Training on the reference days only failed validation.** The first Quebec sweep
trained on the three reference days, where no design ever starves the mill, so the
shortfall price never bound. Optimized weights cut the cost weight (0.25 to
0.03–0.06) and the mill weight (0.45 to 0.29) and, on the busier validation days,
left 13–22 t/day of demand unmet where the baseline left none. The training set now
includes the peak day (`training4days`): the baseline design leaves about 4 t of
shortfall there, so the price acts during training.

## Fleet Pareto sweeps

**Fleet sweeps on the four training days** (`scripts/studies/fleet_pareto.py` on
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

![Pareto fronts of six loader fleets on the training days and their optima on the validation days](fleet_pareto/fleet_fronts.png)

The raw results (every design, each optimum, and its validation point) are in
[fleet_pareto/](fleet_pareto/).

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

### Travel by loader type

`scripts/studies/fleet_loader_breakdown.py` re-runs every saved design and splits
travel by loader and job type ([loader_breakdown.csv](fleet_pareto/loader_breakdown.csv);
the table is in the [results README](fleet_pareto/README.md#travel-by-loader-type)).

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

## Epsilon-constraint check of the weighted-sum front

The method (`epsilon_sweep` and `EpsilonConstraintProblem`) is described in
[docs/optimization.md](../../docs/optimization.md#epsilon-constraint-check). The check
(`scripts/studies/epsilon_constraint.py`) was first run on the current fleet (heavy2+light1)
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

![Weighted-sum front against the epsilon-constraint front, whole and zoomed on the knee](epsilon_constraint/heavy2+light1/epsilon_check.png)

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

### All six fleets

The same check ran on every fleet of the [fleet sweeps](#fleet-pareto-sweeps), with the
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
[the results folder](epsilon_constraint/README.md), and the whole table is
[summary.csv](epsilon_constraint/summary.csv).

![Each fleet's knee: weighted-sum and epsilon-constraint fronts and optima](epsilon_constraint/fleet_knees.png)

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

The raw results are in [epsilon_constraint/](epsilon_constraint/README.md).

## Which fleet is preferable, and under what assumptions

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

## Landscape, solvers and the cost-weight bound

Raw results: [landscape/](landscape/README.md), [solver_comparison/](solver_comparison/README.md),
[cost_weight_bound/](cost_weight_bound/README.md). All on the current fleet's joint
problem (four training days, `alpha = 0.5`, shortfall price 0.05).

- **The objective is piecewise constant in the weights and piecewise continuous in the
  decks.** Fine slices through the sweep optimum give 25–29 distinct values in 161 samples
  along a weight coordinate, and a new value at every sample along a deck coordinate,
  with jumps of up to 0.06–0.25 in both. Coarse dispatch slices span 0.62 to 65; layout
  slices stay within 0.75–1.13, and only 4.4% of `deck_1`'s positions beat the paper's.
- **OMADS is seed-dependent; coordinate search is competitive.** At 150 designs from the
  baseline, three OMADS poll seeds ended at 0.661, 0.715 and 0.729, OMADS with a search
  step at 0.716, coordinate search at 0.673 (in a third of the wall-clock time, with
  parallel polls), and SLSQP declared convergence at 0.750.
- **The best design found is on a bound the optimizers approach but never reach.** The
  paper's layout with weights (0.40, 0.60, 0, 0), zero cost weight, scores 0.623 on
  training and 0.617 held out, against 0.669 and 0.664 for the fleet sweep's `alpha = 0.5`
  optimum, and dominates it on wait and travel on both sets of days. Coordinate search on
  the weights from it does not improve it (a local minimum with the cost-weight bound
  active); moving the decks from it gains 0.003 on training and loses 0.013 held out.
  Compass and mesh steps from the baseline weights cannot land exactly on the bound, and
  the objective jumps down *at* the bound (0.623 at zero cost weight, 0.712 at 0.025).
- **On the dispatch weights alone the solvers agree.** OMADS with three seeds converges
  to 0.663–0.668 (held out 0.657–0.670) and coordinate search to 0.676 (0.659). SLSQP from
  three starts and two steps reports convergence every time but never gets below 0.76,
  once without moving ([policy_slsqp/](policy_slsqp/README.md)).
- **Per truck, every optimized design cuts held-out wait by 62–66% and the 95th-percentile
  wait by 50–58% against FIFO** (FIFO 20.6 min mean, 48.4 min 95th percentile; the bound
  design 6.9 and 20.2, with 11% less travel). On the peak day they still halve the mean,
  but their longest single wait (400–540 min) is about twice FIFO's (244 min): FIFO bounds
  the worst wait and the policy's saturating truck urgency does not; see
  [wait_statistics/](wait_statistics/README.md#results).
- **What this means for the studies above.** Their optima are best-found designs at a fixed
  budget, so absolute levels are upper bounds; the comparisons between fleets, `alpha`
  values and training sets were made at equal budgets but have not been re-run from the
  bound.

## Other studies

These have their own write-ups in their folders:

- [regime_sweeps/](regime_sweeps/README.md): each fleet's decks and weights tuned on
  regular-only or peak-only days, then scored on held-out days of both kinds.
- [layout_multistart/](layout_multistart/README.md): joint optimization from five
  displaced starting layouts and the original one, at budgets of 150 and 600 designs,
  to test whether the decks converge to the same positions.
- [peak_transfer_and_paper_checks/](peak_transfer_and_paper_checks/README.md): the
  fleet-sweep optima re-scored on held-out peak days, the paper's queue rules against
  FIFO and the optimized policy, and truck time valued at the paper's rate.
- [timing/](timing/README.md): 0.84–0.88 s per regular day and 1.4 s per peak day on a
  6-core laptop; process parallelism saturates at about 5× at the physical cores.
- [dispatch_search/](dispatch_search/README.md): greedy dispatch search picks a different
  set than exhaustive search at 0–0.5% of decisions with three loaders and 0.8–1.3% with
  four (near-ties, score loss at most 0.0015), and is 2–3×, 10–14× and 86× faster with
  three, four and five loaders.
- [slsqp_polish/](slsqp_polish/README.md): the gradient-based `slsqp` method from
  the current fleet's joint optimum and from the baseline. From the optimum it gains
  0.4% at most on training; from the baseline it stops early at about 0.75, against
  0.669 for coordinate search.

An earlier dispatch-policy comparison (tuned FIFO, MADS, and SLSQP) used a
fixed-reference objective that is no longer the default; it is kept in
[archive/quebec_policy_slsqp/](../archive/quebec_policy_slsqp/README.md).
