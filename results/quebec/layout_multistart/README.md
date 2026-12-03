# Quebec joint optimization from different initial pile locations

We tested whether joint optimization finds the same pile positions when it
starts from different layouts. Both budgets used the original Quebec layout as
a control and the same five feasible layouts sampled with seed 7. In each
displaced layout, every movable pile started at least 60 m from its original
location. All starts used the same initial dispatch weights, current fleet,
four training days, and FIFO denominators from the original layout. Both pile
coordinates and dispatch weights remained free after initialization. Coordinate
search used exhaustive polls, alpha = 0.5, and a shortfall penalty of 0.05 per
tonne. Each finalist was scored on the same three held-out regular days.

| Starting layout | Training, 150 ↓ | Training, 600 ↓ | Held out, 150 ↓ | Held out, 600 ↓ | Evaluations at 600 | Stop reason at 600 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Control | 0.6731 | 0.6628 | 0.6604 | **0.6624** | 589 | Budget |
| Displaced 1 | 0.6930 | 0.6675 | 0.6851 | 0.6636 | 596 | Budget |
| Displaced 2 | 0.7867 | 0.7538 | 0.7697 | 0.7487 | 589 | Step-size tolerance |
| Displaced 3 | 0.7066 | 0.6994 | 0.7077 | 0.7079 | 577 | Step-size tolerance |
| Displaced 4 | 0.7025 | **0.6625** | 0.6849 | 0.6669 | 589 | Budget |
| Displaced 5 | 0.7434 | 0.7433 | 0.7215 | 0.7214 | 404 | Step-size tolerance |

All six runs at 150 stopped when the remaining budget could not cover the next
poll. At 600, three runs reached the step-size tolerance. The control and the
two closest competitors still stopped at the budget, so their final locations
could move under a longer search.

- **Some layouts scored almost the same.** At 600 evaluations, displaced
  starts 1 and 4 finished within 0.005 of the control on both training and
  held-out scores. The other three remained farther away in score. More search
  consistently improved training scores, but held-out scores did not improve
  in every case.
- **The western decks can exchange positions.** At 600 evaluations, start 4's
  Deck 1 finished 11 m from the control's Deck 2, and its Deck 2 finished 14 m
  from the control's Deck 1. Their offsets by deck identity were 242 m and
  264 m. This is a geometric resemblance. The two decks begin with different
  stocks, so exchanging their identities changes the simulation inputs.
- **Deck 3 stayed near its own starting point.** Even at 600 evaluations it
  moved at most 30 m from its start in all five displaced runs. The final Deck
  3 positions were 62–83 m from the control's endpoint. The evidence supports
  multiple layouts with similar performance at this budget. It does not
  establish a common endpoint or a global optimum.

[600-evaluation plot (PDF)](b600_pile_paths.pdf) · [PNG](b600_pile_paths.png) ·
[150-evaluation plot (PDF)](b150_pile_paths.pdf) · [PNG](b150_pile_paths.png)

The lines connect successive feasible designs that improved the training
score. They show the optimizer's best-so-far positions rather than physical
movement or every trial point. Squares mark starts, circles mark endpoints,
and crosses mark the control endpoints. Dashed rectangles indicate coordinate
bounds. The raw [150-evaluation results](b150.json) and [600-evaluation
results](b600.json) include all evaluated points, stop reasons, and held-out
scores. The experiment used the simulation and joint setup from `8d197dc`.

## Reproduce

From the repository root, run the computation with `--budget 150` or
`--budget 600` and a distinct output file for each budget:

```sh
uv run --locked python -u scripts/studies/layout_multistart.py \
  --starts 6 --min-shift 60 --seed 7 --method coordinate --budget 600 --workers 8 \
  --output runs/layout-starts/b600.json
```

Regenerate the figure directly from saved data:

```sh
uv run --locked python scripts/studies/plot_layout_multistart.py \
  results/quebec/layout_multistart/b600.json \
  configs/yards/3areas_quebec__5bays_4piles_2mills_3loaders_mixed.yaml \
  --output runs/layout-starts/b600_pile_paths
```
