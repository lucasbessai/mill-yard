# Quebec log yard: joint against single-subsystem formulations

Raw results behind the formulation comparison in
[the Quebec findings](../README.md#joint-against-decomposed-formulations).

## How they were produced

```powershell
uv run python -u scripts/studies/formulations.py --budget 150 --starts 3 --workers 8 --save
```

- **Problem:** `joint/3areas_quebec__training4days__3piles_4weights.yaml`. This is the
  current fleet, with the decks and three weight coordinates as variables, on the
  four training days, at `alpha = 0.5` and shortfall price 0.05.
- **Formulations:** policy only, layout only, sequential, alternating, joint, and
  nested.
  - All use coordinate search with about 150 designs each.
  - Nested uses 25 outer and 13 inner designs per outer design, about 270 in all.
- **Starts:** the baseline design and two random feasible designs (seed 7). Policy only
  keeps the start's weights at the baseline layout. Layout only keeps the start's
  decks with the baseline weights.
- **Runtime and code version:** about 45 minutes with 8 workers on 2026-12-01, at
  commit `c7ba0ef` plus this comparison script and the `x0` start option for
  `NestedProblem`, both committed with these results.

## Files

| File | Contents |
| --- | --- |
| `comparison.json` | The problem, `alpha`, shortfall price, budget, the three starts, and the baseline objective. For each start and formulation: the final design (variables and domain terms), training objective, relative wait and travel, shortfall, designs evaluated, new simulations, seconds, and the same design re-scored on the validation days. |
| `run_log.txt` | The printed progress lines and summary table. |

"Designs" counts every design a formulation evaluated, including ones an earlier run
had already simulated: all runs shared one outcome store. "New simulations" counts
only runs that were simulated for the first time.
