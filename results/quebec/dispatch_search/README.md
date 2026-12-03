# Quebec log yard: greedy against exhaustive dispatch search

The feature-scored policy chooses a whole set of (loader, job) pairs at each decision.
Exhaustive search scores every feasible set; greedy (`sequential`) search adds the pair
that raises the joint score most until nothing improves. How often do they disagree, how
much score does greedy lose, and how much faster is it? Findings across the Quebec
studies are summarized in [the Quebec findings](../README.md#other-studies).

## How they were produced

```sh
uv run python -u scripts/studies/dispatch_search.py --workers 6
```

- **Policy:** the log-yard profile at its baseline weights (0.30, 0.45, 0, 0.25), the
  paper's layout.
- **Agreement:** the exhaustive policy runs each reference day; at every decision it
  visits, the greedy search is asked too, and the two sets are compared. When they
  differ, the loss is the exhaustive set's joint score minus the greedy set's.
- **Timing:** each search alone over a whole day, run six at a time on the 6-core laptop
  of [timing](../timing/README.md).
- **Fleets:** the current fleet (2 heavy + 1 light) and heavy3+light1 on reference days
  1–3; heavy3+light2 timed on reference day 1 only.
- **Code version:** commit `4c7326f`. About 3 minutes. Decisions are deterministic;
  timings vary.

## Results

| Fleet | Day | Decisions | Different | Largest score loss | Exhaustive (s) | Greedy (s) | Speed-up |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 heavy + 1 light | reference 1 | 649 | 0 (0.0%) | 0 | 2.3 | 1.0 | 2.4× |
| 2 heavy + 1 light | reference 2 | 634 | 3 (0.5%) | 0.0001 | 2.4 | 0.9 | 2.7× |
| 2 heavy + 1 light | reference 3 | 687 | 1 (0.1%) | 0.0000 | 2.1 | 1.0 | 2.2× |
| 3 heavy + 1 light | reference 1 | 635 | 6 (0.9%) | 0.0015 | 11.9 | 1.2 | 10.0× |
| 3 heavy + 1 light | reference 2 | 618 | 8 (1.3%) | 0.0000 | 16.4 | 1.1 | 14.4× |
| 3 heavy + 1 light | reference 3 | 652 | 5 (0.8%) | 0.0015 | 11.5 | 1.1 | 10.0× |
| 3 heavy + 2 light | reference 1 | | | | 125.3 | 1.5 | 86× |

- **Greedy almost always picks the exhaustive set**: at 0–0.5% of decisions with three
  loaders and 0.8–1.3% with four, and the sets it picks score at most 0.0015 lower (joint
  scores are of order 0.1–1), so the disagreements are near-ties.
- **The cost of exhaustive search grows exponentially with the fleet**: 2–3× slower than
  greedy with three loaders, 10–14× with four, 86× with five. With five loaders one day
  takes about two minutes, which would make the fleet sweeps impractical. Every fleet and
  design in the Quebec studies therefore uses greedy search.
- The comparison is made at the baseline weights only, and a few near-tie flips can still
  send a day down a different path; optimized weights belong to the search they were
  trained with.

These replace the timings quoted in `docs/feature_scored_policy.md` (7–8× and 21–34×,
measured earlier on another machine), which are of the same order but not reproducible
from a saved study.

## Files

| File | Contents |
| --- | --- |
| `dispatch_search.json` | Per fleet and day: decisions, differing decisions, each differing decision's score loss, and both searches' times. |
| `run_log.txt` | The printed summary. |
