# Decision-sequence search: options and design notes

This note covers how to search over dispatch decisions for one fixed layout and
one fixed truck schedule. It is a design study: none of it is implemented yet.
It builds on the lessons from the first attempt
([section 8.11](#811-not-recommended-optimizing-a-fixed-vector-of-decision-codes))
and should be read before starting the implementation.

Contents:

1. [Purpose](#1-purpose)
2. [The decision problem](#2-the-decision-problem)
3. [How large the tree is](#3-how-large-the-tree-is)
4. [Assumptions shared by every method](#4-assumptions-shared-by-every-method)
5. [Building blocks](#5-building-blocks)
6. [Reaching a node: replay or restore](#6-reaching-a-node-replay-or-restore)
7. [Scoring a node: full rollout or partial cost](#7-scoring-a-node-full-rollout-or-partial-cost)
8. [Search methods](#8-search-methods)
9. [Comparison](#9-comparison)
10. [Recommended path](#10-recommended-path)
11. [Open decisions](#11-open-decisions)
12. [References](#12-references)

## 1. Purpose

The project's performance measure is the normalized objective in
`evaluations/objective.py`: truck waiting, loader travel (a cost proxy), and mill
shortfall (starvation time × demand rate). The feature-scored policy chooses
each decision greedily from a weighted feature sum, and its weights are tuned with
derivative-free optimization. Nothing tells us how far even the tuned policy is
from the best achievable decisions.

A decision-sequence search answers that for one scenario: it looks for the
sequence of dispatch decisions with the lowest objective. Its uses are:

- **Benchmark.** The gap between the tuned feature-scored policy and the best
  sequence found shows how much decision quality is still available.
- **Diagnosis.** Comparing the two sequences decision by decision shows *where*
  the policy loses (for example, ignoring a growing queue, or refilling an infeed
  too late). That can suggest new features.
- **Not a deployable policy.** The search sees future arrivals and is far too slow
  to run in a real yard (see [Section 4](#4-assumptions-shared-by-every-method)).

## 2. The decision problem

Written as a sequential decision problem:

- **Decision point *k*.** The engine calls the policy whenever dispatch is
  requested: after arrivals, job completions, interval wakes
  (`wake_mode: interval`, every `wake_interval` minutes), or inventory crossings
  (`wake_mode: policy`). Simultaneous events are settled first, so there is one
  decision per timestamp (`_settle_and_dispatch` in `simulation/engine.py`).
- **State *s_k*.** The `YardState` at that time: trucks and queues, stop
  occupancy, pile and infeed inventory with reservations, loader phases and
  positions, accumulated consumption and starvation.
- **Action *a_k*.** One complete set of assignments for the currently idle
  loaders, where each idle loader either gets one job (source → destination at the
  maximal feasible quantity) or stays idle. The empty set ("everyone idles") is
  always available.
- **Transition.** The engine runs deterministically from *s_k* with *a_k* until
  the next decision point *s_(k+1)*. Arrivals follow the fixed schedule.
- **Cost.** Only the end state matters: *J* = `evaluate_objective` at the
  horizon. There is no per-decision cost, although wait, travel and shortfall do
  build up over time (see [Section 7](#7-scoring-a-node-full-rollout-or-partial-cost)).
- **Goal.** Find the sequence *a_0, a_1, …* that minimizes *J*.

The number of decision points is not fixed. It depends on earlier decisions,
because job lengths move later events. Two branches at the same depth can
therefore be at different simulated times.

## 3. How large the tree is

The table below came from one feature-scored run per scenario (checked-in v4
profiles; the log-yard profile for Quebec). At every decision point we counted
every complete set of assignments the engine would accept, including idle
choices.

| Scenario | Loaders | Decision points | With a real choice | Median options | Max options | Leaves along this path (about) | One run |
|---|---|---|---|---|---|---|---|
| `1area_shared__003trucks_1loader_180min` | 1 | 82 | 33 | 3 | 4 | 10^17 | 0.04 s |
| `1area_shared__015trucks_2loaders_180min` | 2 | 127 | 60 | 4 | 15 | 10^42 | 0.1 s |
| `1area_multi_mill__004trucks_mixed_stock_120min` | 2 | 75 | 32 | 9 | 77 | 10^33 | 0.08 s |
| `3areas_central__042trucks_waves_480min` | 3 | 128 | 128 | 23,835 | 23,920 | 10^526 | 15 s |
| `3areas_quebec__070trucks_reference_day1_840min` | 3 | 647 | 397 | 21 | 1,993 | 10^629 | 1.9 s |

"Real choice" means more than one option. "Leaves along this path" is the
product of the option counts along this one trajectory. It is a rough size
estimate only, because other branches have different decision points.

Run times are for feature-scored as the policy. FIFO-family policies are much
faster, and with the checked-in profiles they also score better on two of these
scenarios:

| Scenario | feature-scored | fifo | empty-queue-first |
|---|---|---|---|
| 1area, 15 trucks | 0.10 s, *J* = 6.38 | 0.07 s, *J* = 1.87 | 0.07 s, *J* = 1.87 |
| 3areas_central | 15 s, *J* = 79.4 | 0.31 s, *J* = 31.6 | 0.33 s, *J* = 29.3 |
| 3areas_quebec day 1 | 1.9 s, *J* = 5.64 | 0.59 s, *J* = 6.60 | 0.60 s, *J* = 6.04 |

Most of feature-scored's time in `3areas_central` goes into scoring about 24,000
sets at every decision. These profiles were not tuned for these scenarios, so the
objective values say nothing yet about which policy is better after tuning.

**Consequence:** no scenario can be searched exhaustively, even the 3-truck one.
Every practical method returns *the best sequence it found*, which is an upper
bound on the optimal objective, never a proof of optimality. The only way to
bracket the optimum is a lower bound (Section 7), and that is only plausible on
toy cases.

## 4. Assumptions shared by every method

These hold for every method in Section 8. Each one limits what a benchmark result
can claim.

1. **Fixed layout, fixed schedule.** The result belongs to one `YardScenario`.
   It says nothing directly about other schedules or layouts. Comparing over a set
   of schedules means searching each one separately.
2. **Deterministic model.** The same decisions always give the same outcome.
   Replay depends on this (Section 6). Equal-time ordering is deterministic by
   design (truck IDs, YAML order, SimPy FIFO). When stochastic inputs are added,
   every method needs to be restated as optimizing an expectation over samples.
3. **Full knowledge of the future.** The search scores options by simulating to
   the horizon, so it effectively knows every future arrival. Policies are
   deliberately denied that information (`PolicyContext` excludes future
   arrivals). The search result is therefore a *clairvoyant* benchmark: the gap
   mixes decision quality with the value of knowing the future. To isolate decision
   quality, a rollout could simulate with only the arrivals known at that time.
   That would be an online rollout policy, not a benchmark.
4. **The same action space as the policies.** Options come from the same
   generator that feature-scored searches: maximal feasible quantities, one job per
   idle loader, no preemption of running jobs, idle allowed. Smaller batches or
   cancelling jobs are not searched. The benchmark gap is then about choices within
   that space, which is what a policy comparison needs.
5. **The same decision timing as the policies.** Searching with the same
   `wake_mode` and `wake_interval` as the compared policy gives both the same
   decision opportunities. Changing the wake settings changes the problem: more
   frequent wakes add more chances to start work, and more "stay idle" branches.
6. **The objective at the horizon is the right target.** The objective ignores
   everything after the horizon (Section 7.3). A search optimizes the objective
   directly, so it will take advantage of this unless an end-of-horizon cost is
   added. [model_assumptions.md](model_assumptions.md#horizon-metrics-and-records)
   already says that onboard material and outstanding jobs must enter any future
   terminal penalty.
7. **Fixed normalization.** Scores use the shared `ObjectiveParameters`
   references, so they are directly comparable with policy scores. Normalizing by
   statistics of random sequences (as in the first attempt) breaks that comparison.

## 5. Building blocks

Every method below is built from four layers. Keeping them separate means a new
method only replaces the search strategy, and a faster way of reaching nodes only
replaces the node access.

| Layer | Question it answers | First implementation |
|---|---|---|
| Options | What can be done at this node? | `feasible_sets(state, context)` |
| Node access | How do we get the simulation to this node? | Replay from t = 0 |
| Evaluator | How good is this node? | Run a base policy to the horizon |
| Strategy | Which node next? | One-step rollout |

### 5.1 Options: `feasible_sets`

`FeatureScoredPolicy.choose` already builds every feasible complete set: one
loader at a time, with `loader_candidates` and cheap trial reservations
(`_reserved_branch`). It skips sets that only swap interchangeable loaders.

What to build:

- Move that enumeration into a shared generator, for example
  `feasible_sets(state, context) -> Iterator[tuple[Assignment, ...]]` in
  `model/feasibility.py` or a new `policies/sets.py`. Feature-scored then scores
  what this generator yields, and the search branches over the same sets.
  Feature-scored has regression tests that pin its choices, and those tests should
  continue to pass unchanged.
- **Deterministic order.** Sort the output (the existing `_assignment_key`
  ordering works). A replayed node must expand to the same children each time.
- **Identify a decision by its content, not by its position in the list.** A
  decision is stored as its assignment tuple (loader, source, destination,
  quantity). Storing "option 3" is fragile if enumeration ever changes.
- **Symmetry pruning is safe for search too.** Swapping two interchangeable
  loaders (same capacity, speed, rates and location, with no shared source or
  destination) leads to the same future. Searching one of the pair loses nothing.
- **Optional ranking for pruning.** `FeatureScoredPolicy.score_joint` can order
  options so a method can keep only the top *k*. Feature-scored's own choice is
  always ranked first, which several methods need (Section 8.2).

### 5.2 Node access: the replay policy

A node is identified by its decision prefix (the list of decisions taken so far).
A small policy reproduces it:

```python
@dataclass(frozen=True)
class ReplayParameters:
    prefix: tuple[tuple[float, tuple[Assignment, ...]], ...]  # (decision time, set)
    base_policy: str                 # registered name used after the prefix
    base_parameters: object = None


class ReplayPolicy:
    """Return stored decisions for the first len(prefix) calls, then delegate."""

    def choose(self, state, context):
        if self.index < len(self.prefix):
            time, chosen = self.prefix[self.index]
            if abs(state.time - time) > EPS:
                raise RuntimeError("Replay diverged")        # determinism check
            self.index += 1
            self.base.observe(state, context)                # see "stateful base policies"
            return list(chosen)
        return self.base.choose(state, context)
```

Implementation points:

- **Divergence check.** Store each decision's time and check it on replay. If
  the engine, a config or the option order changes, replay then fails loudly
  instead of silently scoring a different sequence.
- **Picklable.** It contains only frozen dataclasses and strings, so it can run in
  `RunPool` worker processes.
- **How it is run.** `PolicyRun` takes a *registered* policy name. There are two
  ways to fit in:
  - Register a `replay` policy in `policies/factory.py` with `ReplayParameters`.
    `PolicyRun`, `RunPool` and caching then work unchanged. The downside is that
    it appears in CLI and GUI policy lists, which is only useful for replaying
    saved benchmark sequences.
  - Add a separate picklable job type beside `PolicyRun` (for example
    `SequenceRun`) that builds a `ReplayPolicy` directly. This keeps the registry
    clean but repeats some of `PolicyRun`.
- **Stateful base policies.** `FeatureScoredPolicy` keeps no memory between
  calls, so it continues correctly from any replayed state. `FifoPolicy` and
  `ThresholdPolicy` keep refill memory (`refill_active`, `targets`) that they
  update inside `choose`. If one of them takes over after a scripted prefix, its
  memory must first be built along that prefix. For example, call its `choose`
  during replay and throw the answer away (the `observe` step above), or give it an
  explicit update method. Without this, the handover node behaves differently from
  a real FIFO run. It would also break the improvement guarantee in Section 8.2.

### 5.3 Evaluator: base-policy rollout

To score a node, replay the prefix and let a base policy finish to the horizon,
then compute `evaluate_objective` on the result. Points to settle:

- **Which base policy.** The tuned feature-scored policy is the natural choice,
  because the benchmark then measures improvement over the policy being studied.
  FIFO or empty-queue-first are 3–50× faster (Section 3) and make large scenarios
  practical. A *fortified* evaluator runs several base policies and keeps the best
  score.
- **Cost.** One full run per evaluated node, whatever the depth.
- **Caching.** Memoize scores by prefix. Exact repeats are common in beam
  search and MCTS, and costless with frozen prefixes as keys.

### 5.4 Parallel execution and outputs

- Children of a node are independent, so they are evaluated as one batch through
  `RunPool`. Results must not depend on the number of workers. That already holds
  for `PolicyRun` and should stay true here.
- Save a result in the style of the optimization outputs: the scenario source,
  the method and its settings, the decision sequence (times and assignment sets),
  the final `ObjectiveScore` and metrics summary, the base policy's own score, and
  run counts and wall time. A saved sequence should replay through the
  `replay` policy (or `SequenceRun`) so it can be inspected in the GUI next to the
  policy's own run.

## 6. Reaching a node: replay or restore

The search has to start simulations from intermediate states. A running
`YardSimulation` cannot be copied: `copy.deepcopy(sim)` fails with
`TypeError: cannot pickle 'generator' object`, because SimPy processes (arrivals,
interval wakes, each loader job) are Python generators.

### 6.1 Replay from t = 0

Run a fresh simulation with the replay policy until the node is reached.

- **Implementation:** Section 5.2 only. No engine changes.
- **Assumes:** determinism (Section 4, assumption 2).
- **Cost of reaching a node at decision depth *d*:** roughly *d / D* of a full
  run, where *D* is the total number of decision points. It is never more than one
  full run.
- **Advantages:** small and low-risk. It cannot disagree with the engine because
  it *is* the engine. It works on Windows and Linux and in worker processes.
- **Drawbacks:** cost grows with depth. Methods that expand many nodes without
  running each one to the end pay roughly (nodes × average depth) simulation
  steps (Section 6.3).

### 6.2 Restore from a saved state

Make it possible to save a simulation at a decision point and continue it later.
There are three ways to do this.

**(a) Rebuild a simulation from a `YardState` snapshot.** Create a new
`YardSimulation`, load the saved state, and restart each process partway
through.

- Most of the state needed is already in `YardState`: loader `phase`,
  `phase_completes_at`, `assignment`, `carried`, `travel_started_at`, and
  `current_leg_distance`; handling-slot users and FIFO queues (`handling`);
  `next_arrival_index`; `next_interval_at`; `scheduled_crossings`.
- Missing pieces:
  - `completed_trucks`, which lives on the engine;
  - the wake flag of each scheduled crossing;
  - the `dispatch_requested` and `coordination_pending` flags;
  - the order in which same-time SimPy events were scheduled.
- Every generator (loader job, arrivals, intervals) needs a way to start from a
  given phase with a given remaining time. That means restructuring
  `LoaderProcesses.job` into phases that can be entered directly.
- Same-time event order must match an uninterrupted run exactly, or results will
  differ from replay by tiny amounts that grow over the run.
- **Verification is required:** for many scenarios and save points, the event
  history of save → restore → finish must equal that of one uninterrupted run.

**(b) Replace SimPy generators with an explicit event list.** Rewrite the
engine as a state machine whose pending events are plain data (time, priority,
sequence number, kind, payload). The whole simulation then becomes a dataclass
tree that `deepcopy` and `pickle` can handle.

- Restore becomes simply `deepcopy`, and save points are free.
- This is a rewrite of `simulation/` and probably the GUI session. All the current
  engine semantics (same-time coordination at priority 2, horizon rules, FIFO
  handling slots, analytic consumption) must be reproduced and checked against
  the current engine's event histories.
- It is the cleanest long-term option, and the most work.

**(c) Fork the process at a node (`os.fork`).** The operating system copies the
whole Python process, generators included, at the moment of the fork.

- It needs almost no engine changes and copies are cheap (copy-on-write).
- It only works on Linux and macOS; it does not exist on Windows, which some of
  the team uses. It does not mix well with process pools, is awkward to debug, and
  each fork holds a full process. Treat it as an experiment, not as the design.

### 6.3 When replay is enough

The deciding ratio is (cost to reach a node) / (cost to score a node):

- **Scored by a rollout to the horizon** (one full run): reaching it by replay
  costs at most another full run, so the total is at most about 2×. Replay is
  enough.
- **Scored by a partial cost or heuristic** (almost free): replay dominates. On
  Quebec day 1, one decision step is about 3 ms (1.9 s / 647 decisions), but
  replaying to a mid-day node costs about 1 s, around 300× more. Restore is needed.

| Method | Needs restore? |
|---|---|
| One-step rollout, k-step rollout, iterated rollout | No |
| Beam search scored by rollouts | No |
| MCTS with rollouts to the horizon | No (about 2× saving with restore) |
| Monte Carlo evaluation under stochastic inputs | No (faster with restore + reseed) |
| Beam search ranked by partial cost | Yes |
| Branch-and-bound, depth-first search | Yes |
| Best-first search, A* | Yes |
| Dynamic programming / state merging | Yes |
| Rolling-horizon (short lookahead) search | Yes |

## 7. Scoring a node: full rollout or partial cost

### 7.1 Full rollout

Score = objective after a base policy finishes the run. This compares any two
nodes fairly, at any depth or time. It is affected by the horizon problem
(7.3), and it measures the node *together with* the base policy's later choices.
A good node followed by a poor base policy can look worse than it is.

### 7.2 Partial cost: what is valid

`result()` on a paused simulation returns metrics up to the current time, and
`evaluate_objective` works on it. All three parts only grow over time:

- **Truck wait.** For each present truck, time in the yard minus the union of its
  pickup intervals ([metrics.py](../src/mill_yard/evaluations/metrics.py)). It
  grows by one minute per minute unless a loader is serving the truck, when it
  stays flat.
- **Travel.** Finished legs plus the completed fraction of the current leg.
- **Shortfall.** Demand rate × starvation time; starvation is integrated in
  `Consumption.advance`.

The weights are fixed and non-negative, so the cost so far at a node is never
more than the final cost of any path through it. That makes it a valid lower
bound for pruning. Checked on the 15-truck scenario with feature-scored:

| t (min) | 30 | 60 | 90 | 120 | 150 | 180 |
|---|---|---|---|---|---|---|
| Cost so far | 0.43 | 1.44 | 2.75 | 4.17 | 5.51 | 6.38 |

### 7.3 Problems

1. **Costs show up long after the decision that causes them, so the bound is
   weak.** A decision that ignores a growing queue or a low infeed shows up as
   wait or starvation tens of minutes later. Early in the tree, branches have
   nearly equal cost so far, so pruning removes almost nothing until deep in the
   tree.
2. **The partial cost favours staying idle.** Travel is charged as soon as a
   loader moves. The reduced waiting and starvation it buys arrive later. Idle
   branches have the lowest cost so far until the consequences arrive, so ranking
   by cost so far keeps the wrong branches.
3. **Nodes at the same depth are at different times.** The *n*-th decision of two
   branches can be minutes apart, and a later node has had more time to build up
   cost. Ranking by depth compares unlike things.
4. **Nothing after the horizon counts. This affects full rollouts too.**
   - Trucks still waiting at the horizon count only their wait so far. Three
     trucks are still present at 180 min in the 15-truck run above.
   - Starvation after the horizon is ignored.
   - Pile and infeed stock at the horizon has no value.
   - Material on a loader at the horizon has no value.

   Near the end, a search can lower *J* by leaving trucks unserved, avoiding
   travel and running stock down. Feature-scored doesn't target the objective, so
   it does not do this deliberately. A search does, so part of the measured gap
   could come from this end effect instead of better decisions.

### 7.4 Fixes

- **Add an end-of-horizon cost (fixes 4).** Options, in rough order of effort:
  - charge tonnage still on trucks, and stock below the starting inventory (or
    below each infeed's `low` level);
  - charge outstanding jobs and material on loaders;
  - after the horizon, keep simulating with no new arrivals and a fixed policy
    until the yard is clear ("drain"), and count that wait and starvation.

  This changes the objective that policy and layout optimization use too, so it
  is a project decision (Section 11), not a search detail.
- **Count costs that are already fixed (helps 1 and 2).** The model is
  deterministic, so some future cost is certain at a node:
  - the remaining travel of every assigned job;
  - wait that queued trucks will build up before *any* loader could reach them
    (earliest finish of current jobs + travel at maximum speed);
  - starvation that will happen before *any* delivery could reach an infeed.

  Each is a lower bound, so adding them keeps pruning valid and makes the bound
  tighter. It also removes the idle bias, because an idle branch is charged for
  the wait it makes certain.
- **Compare at a common time (fixes 3).** For beam search, advance every node to
  the same checkpoint time before ranking.
- **Rank by rollout, prune by bound.** Use full rollouts for choosing between
  nodes, and keep partial cost (with fixed costs added) only for pruning in
  branch-and-bound.

## 8. Search methods

For each method: how it works, what it needs, its assumptions, advantages and
drawbacks. Costs use *D* = decisions with a real choice, *b* = options per
decision, *T* = one simulation run, all taken from Section 3.

### 8.1 Exhaustive enumeration

Try every complete sequence and keep the best.

- **Needs:** options + node access. With replay, every leaf is a full run.
- **Assumes:** nothing beyond Section 4. This is the definition of the optimum
  within the action space.
- **Advantages:** exact.
- **Drawbacks:** about 10^17 leaves on the smallest scenario. Not possible here.
  Useful only as a reference to check other methods on artificially tiny cases
  (for example, one loader, two trucks, 30 minutes).

### 8.2 One-step rollout (recommended first method)

At each decision point, try every option. Score each one by letting the base
policy finish the run, keep the best, and move on. This is the rollout algorithm
of approximate dynamic programming (Bertsekas).

```text
fixed = []
loop:
    replay `fixed` from t = 0 to the next decision point
    if the horizon is reached: stop
    for each option o (in parallel):
        score[o] = objective(replay fixed + [o], then base policy to the horizon)
    fixed.append(the option with the lowest score)
return fixed
```

- **Needs:** all four layers in their first form. No engine changes.
- **Cost:** about *D × b × T*.
  - 15-truck: 60 × 4 × 0.1 s ≈ 25 s.
  - Quebec day 1: 397 × 21 × 1.9 s ≈ 4–5 h serial, less with workers. The
    median understates this, because some decisions have up to about 2,000
    options.
  - `3areas_central`: about 24,000 options × 15 s per decision, so impossible as
    is. Needs top-*k* pruning and/or a FIFO-family base policy.
- **Assumes:**
  - Section 4.
  - **The base policy depends only on the current state.** The improvement
    guarantee below holds when the base policy, started from any state on its own
    path, continues along that same path ("sequential consistency"). Feature-scored
    keeps no memory, so it qualifies. FIFO and threshold keep refill memory, so they
    need the warm-up described in Section 5.2.
  - Feature-scored's own choice is among the options tried. True with the full
    option set. With top-*k* pruning it holds because feature-scored's choice is
    ranked first.
- **Guarantee:** the final sequence is never worse than the base policy on its
  own. At each step the base policy's own choice is one of the options, and its
  score is exactly the base policy's final result, so the minimum can only match
  or beat it.
- **Advantages:**
  - simplest method, with a guaranteed improvement;
  - easy to explain ("best next move, assuming the policy does the rest");
  - every evaluation is independent, so it parallelizes completely;
  - the full sequence plus per-decision scores show where the policy loses.
- **Drawbacks:**
  - Looks one decision ahead. Combinations that only pay off together, or
    sacrifices that only pay off much later, are missed unless the base policy
    happens to exploit them.
  - The result depends on the base policy. A poor base policy undervalues good
    options.
  - Affected by the horizon problem (7.3, item 4).

### 8.3 Iterated rollout

Use the one-step rollout as the base policy of another rollout.

- **Needs:** the same pieces, with an evaluator that itself runs a rollout.
- **Cost:** multiplies: two levels ≈ (*D × b*)² × *T*. Only practical on the
  1-area scenarios.
- **Assumes:** as 8.2. Rollout as a base policy also only depends on the current
  state (it is deterministic), so the guarantee carries to each level.
- **Advantages:** each level is never worse than the previous one, and it reuses
  everything.
- **Drawbacks:** cost grows quickly; improvements usually shrink after the first
  level.

### 8.4 k-step lookahead rollout

At each decision point, try every combination of the next *k* decisions, finish
each with the base policy, commit only the first decision of the best
combination, and repeat.

- **Needs:** the same pieces. The options for steps 2…*k* come from
  intermediate nodes, which replay reaches.
- **Cost:** about *D × b^k × T*. With *b* ≈ 4 (15-truck), *k* = 2 costs about 4×
  one-step and *k* = 3 about 16×.
- **Assumes:** as 8.2.
- **Advantages:**
  - finds two- or three-move combinations (for example, one loader refills the
    infeed while the other clears a truck) that one-step rollout misses;
  - keeps the improvement guarantee.
- **Drawbacks:** cost grows exponentially in *k*. Only *k* = 2 is realistic
  outside the 1-area cases, and even that needs top-*k* pruning on the larger
  scenarios.

### 8.5 Beam search

Keep the best *B* partial sequences. At each step, extend each by all its
options, score each child, and keep the best *B* children overall.

- **Needs:** strategy only, with rollout scoring. Ranking by partial cost instead
  needs restore and common-time comparison (7.3, item 3).
- **Cost (rollout scoring):** about *D × B × b × T*.
- **Assumes:** Section 4. With the base policy's sequence kept in the beam, the
  result is never worse than one-step rollout.
- **Advantages:** keeps several alternatives open, so it recovers from an option
  that looked best early and turned out worse. The width *B* gives direct control
  over cost.
- **Drawbacks:**
  - *B* times the cost of one-step rollout;
  - the beam fills up with near-identical sequences unless duplicates are removed;
  - children of different beam members are at different times, so ranking by
    partial cost is unreliable (7.3).

### 8.6 Monte Carlo tree search (MCTS / UCT)

Grow a search tree one simulation at a time:

1. From the root, choose children by a rule that balances good average scores
   against rarely tried children (UCT).
2. At a node with untried options, add one child.
3. Score the child with a rollout to the horizon.
4. Propagate the score back up the path.

- **Needs:**
  - a tree structure with visit counts and scores;
  - a score normalization for the exploration rule (the shared objective
    references are suitable);
  - a policy for which option to add next, for example highest feature score
    first;
  - replay (or restore, for about a 2× saving).
- **Cost:** *N* × (≤ 2 *T*) for *N* iterations; the budget is set directly.
- **Assumes:**
  - Section 4.
  - The rollout score is a useful signal for comparing early decisions.
  - In a deterministic problem, the best score below a node is more useful than
    the average. Use max-value backups or keep the best sequence found, instead
    of textbook mean backups.
- **Advantages:**
  - spends simulations on promising branches and looks deeper where it matters;
  - works with any budget, and the best sequence so far is always available;
  - carries over naturally to stochastic inputs later (average over sampled
    futures).
- **Drawbacks:**
  - Many decisions with *b* in the thousands (Quebec, `3areas_central`) spread
    the budget too thinly. Needs progressive widening (open more children only
    after a node is visited often) or top-*k* pruning.
  - Tuning (exploration constant, widening) affects results.
  - No guarantee within a finite budget unless the base policy's sequence is
    seeded as the first rollout.

### 8.7 Branch-and-bound and depth-first search

Explore the tree depth-first. At each node, compute a lower bound on any
completion (cost so far plus fixed costs, 7.4). Prune the node if that bound
already reaches the best complete sequence found so far. Start from the
rollout or feature-scored sequence as the initial best.

- **Needs:**
  - **restore** (Section 6.2), because backtracking jumps to earlier nodes;
  - a partial cost at each node, with fixed costs added for a useful bound;
  - an end-of-horizon cost, so the bound and the final score are consistent.
- **Cost:** unpredictable. It depends on bound quality. With the weak bound of
  7.3 it is close to exhaustive.
- **Assumes:** Section 4, plus that the bound is valid (never more than the true
  final cost). Cost so far is valid (7.2); every added fixed-cost term must be
  shown to be valid too.
- **Advantages:**
  - **the only route to a proven optimum.** When it finishes, the best sequence is
    optimal within the action space;
  - when stopped early, it still gives the best sequence found plus the smallest
    open bound, which brackets the optimum.
- **Drawbacks:**
  - needs the engine restore work;
  - realistic only on very small scenarios (1 loader, a few trucks, a short
    horizon), and possibly not even there without a much tighter bound.

### 8.8 Best-first search and A*

Keep a list of open nodes ranked by cost so far plus an optimistic estimate of
the rest. Always expand the lowest-ranked node. With a valid estimate, the first
complete sequence reached is optimal.

- **Needs:** restore (consecutive expansions are in unrelated parts of the tree),
  the same bound as 8.7, and memory for the open list.
- **Assumes:** as 8.7, plus a valid estimate of the remaining cost.
- **Advantages:** expands fewer nodes than depth-first branch-and-bound when the
  estimate is good, and proves optimality on completion.
- **Drawbacks:**
  - with the weak estimates available here, the open list grows very fast and
    memory runs out before time does;
  - restore is mandatory.

### 8.9 Dynamic programming and state merging

Recognise when two different decision paths reach the same state, or a state
that is no better in every respect (dominated), and continue only one of them.

- **Needs:** restore, a key that identifies a state (rounded times, positions and
  inventories), and a dominance test.
- **Assumes:** the future cost depends only on the state (true for this model,
  given the state *and* the remaining schedule), and rounding states does not
  merge states that really differ.
- **Advantages:** can cut the search space by orders of magnitude when merging
  happens often, and is exact when no rounding is used.
- **Drawbacks:**
  - exact repeats are rare, because times, positions and inventories are
    continuous;
  - rounding gives up exactness, and the result has to be checked against
    rollouts;
  - designing a correct dominance test across all state fields is hard.

### 8.10 Rolling-horizon lookahead (model-predictive style)

At time *t*, search the decisions up to *t + H* (by enumeration, beam search or
MCTS), score the leaves with partial cost plus an estimate at *t + H*, commit
the first decision, and move to the next decision point.

- **Needs:** restore (a short lookahead from a late node is much cheaper than
  replaying to it), a value estimate at the end of the lookahead window, and the
  partial-cost fixes of 7.4.
- **Assumes:** decisions beyond *H* can be summarized by the estimate. If it
  only uses arrivals known at time *t*, it does *not* assume knowledge of the
  future.
- **Advantages:**
  - cost grows with *H*, not with the whole horizon;
  - the online version could become an actual policy (for example, a GUI advisor
    or a stronger baseline), not only a benchmark;
  - matches how a yard supervisor plans the next half hour.
- **Drawbacks:**
  - results depend heavily on the estimate at *t + H*;
  - restore is effectively required;
  - not a benchmark in the strict sense once it is online.

### 8.11 Not recommended: optimizing a fixed vector of decision codes

The first attempt (on the `ben-dev` branch, where its code still is) gave OMADS a
fixed-length vector of action codes, which a `DecisionSequencePolicy` replayed.
Every method above avoids its problems by branching over the current feasible
options. Lessons for a redesign:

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

## 9. Comparison

| Method | Engine restore | Node score | Guarantee | Cost driver | Fits |
|---|---|---|---|---|---|
| Exhaustive | No | Final | Optimal | *b^D* | Toy cases only |
| One-step rollout | No | Rollout | ≥ base policy | *D·b·T* | First benchmark, all 1-area cases, Quebec with workers |
| Iterated rollout | No | Rollout | ≥ previous level | (*D·b*)^levels·*T* | 1-area cases |
| k-step rollout | No | Rollout | ≥ base policy | *D·b^k·T* | *k* = 2 on 1-area cases |
| Beam (rollout) | No | Rollout | ≥ one-step if seeded | *D·B·b·T* | Medium cases |
| MCTS | No (2× with) | Rollout | ≥ base if seeded | Budget *N* | Larger cases, later stochastic |
| Branch-and-bound / DFS | **Yes** | Bound | Optimal on completion | Bound quality | Toy cases, proofs |
| Best-first / A* | **Yes** | Bound + estimate | Optimal on completion | Memory | Toy cases |
| DP / merging | **Yes** | Varies | Exact without rounding | Merge rate | Unlikely to pay off |
| Rolling-horizon | **Yes** | Partial + estimate | None | *H* | Online advisor |

"≥ base policy" means never worse than the base policy on its own.

## 10. Recommended path

1. **Settle the end-of-horizon question** (Section 11). Otherwise the first
   benchmark numbers may partly measure the horizon cut-off.
2. **Build the shared layers:** `feasible_sets` (with feature-scored refactored
   onto it and its tests unchanged), the replay policy with divergence checks, a
   rollout evaluator, and a saved-result format.
3. **Implement one-step rollout.** Run it on the 1-area scenarios with tuned
   feature-scored weights and with a FIFO-family base policy. Report the gap
   and where it comes from (which decisions changed and what they changed).
4. **Extend with k = 2, beam search or MCTS**, reusing all of the above. Add
   top-*k* pruning for Quebec and `3areas_central`.
5. **Only if a proven optimum is wanted** on a toy case: implement engine restore
   (6.2a or b), the fixed-cost bounds (7.4), and branch-and-bound.

## 11. Open decisions

- **End-of-horizon cost.** Which terminal penalty (or post-horizon drain), and
  whether it is also adopted for policy and layout optimization, so all
  subsystems keep sharing one objective.
- **Clairvoyant or online.** Whether the benchmark may use future arrivals (a
  bound on what any policy could achieve) or only information a policy has (a
  bound on decision quality alone). The two answer different questions.
- **Decision timing.** Use the compared policy's wake settings, or search with
  more frequent decision points and report that separately.
- **Base policy.** Tuned feature-scored (measures improvement over it), the fastest
  FIFO-family policy (makes large cases feasible), or a fortified best-of-several.
- **Where the code lives.** The search does not fit the `Problem` protocol (a
  bounded vector mapped to an objective), so it should not be another optimization
  solver. A separate module such as `mill_yard/benchmarks/decision_search.py`,
  with a script or CLI command, keeps the solver layer clean. Decide whether the
  replay policy is registered in `factory.py` or run through a dedicated job type
  (Section 5.2).

## 12. References

- D. P. Bertsekas, *Rollout, Policy Iteration, and Distributed Reinforcement
  Learning*, Athena Scientific, 2020: rollout, base-policy improvement and
  sequential consistency.
- D. P. Bertsekas, J. N. Tsitsiklis and C. Wu, "Rollout algorithms for
  combinatorial optimization," *Journal of Heuristics* 3, 1997.
- L. Kocsis and C. Szepesvári, "Bandit based Monte-Carlo planning," ECML 2006:
  UCT.
- C. B. Browne et al., "A survey of Monte Carlo tree search methods," *IEEE
  Transactions on Computational Intelligence and AI in Games* 4(1), 2012.
