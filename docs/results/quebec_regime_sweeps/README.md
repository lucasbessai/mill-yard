# Quebec workload study: regular-only vs. peak-only training

Each of six fleets was evaluated with a layout and feature-scored dispatch policy
tuned on either regular or peak arrivals. The nine independent variables are the
six deck coordinates and three coordinates for the four dispatch weights.

| Workload | Training truck counts | Held-out truck counts |
| --- | --- | --- |
| Regular | 68, 70, 73 | 75, 78, 81 |
| Peak | 115, 133, 143 | 132, 143, 148 |

The study used five alpha values (1, 0.75, 0.5, 0.25, 0.1), coordinate search,
and up to 120 unique designs per alpha. All days are 840 minutes. Peak days use
2.1 times the reference arrival intensity. Peak seeds 101 and 102 augment the
checked-in peak training day. Seeds 201 through 203 are reserved for validation. Both
training groups were scored on the same regular and peak held-out days. Every
FIFO reference is computed on the original yard and original fleet for that day.
Shortfall is penalized at 0.05 per tonne. Fleet ownership costs are outside this
comparison. H denotes a heavy 35 t loader and L a light 15 t loader. The light
capacity is a model assumption. The run archived 5,455 feasible designs across the
12 sweeps and made 16,365 training simulations.

## Held-out comparison at alpha = 0.5

Lower scores are better. Both values in each test cohort use the same
per-day normalization. Regular and peak columns have different reference totals.

| Fleet | Regular test, regular-trained | Regular test, peak-trained | Peak test, regular-trained | Peak test, peak-trained | Peak shortfall, regular / peak trained (t/day) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `heavy2+light1` | 1.257 | 0.798 | 28.220 | 0.781 | 551.55 / 0.00 |
| `heavy3` | 0.488 | 0.965 | 4.359 | 0.727 | 75.65 / 1.33 |
| `heavy4` | 0.371 | 0.472 | 0.479 | 0.662 | 0.00 / 3.73 |
| `heavy2+light2` | 0.582 | 0.600 | 13.488 | 0.689 | 257.05 / 0.00 |
| `heavy3+light1` | 0.494 | 0.517 | 1.529 | 0.596 | 18.50 / 0.00 |
| `heavy3+light2` | 0.497 | 0.503 | 2.641 | 0.596 | 41.56 / 0.00 |

## Files

- [Training Pareto fronts](training_fronts.pdf) show the sampled zero-shortfall
  front for each fleet and the design selected at alpha = 0.5.
- [Held-out transfer](held_out_transfer.pdf) shows wait, travel, and shortfall for
  the two training regimes on identical test days.
- [Current-fleet trade-offs](current_fleet_tradeoffs.pdf) shows the held-out
  positions of the five alpha optima. The figures also come as PNGs.
- [scores.csv](scores.csv) contains both validation cohorts and the training
  scores. Each fleet and regime folder contains its usual `pareto.json` and
  `designs.csv`. Validation is for the five selected designs and starting design.
- [manifest.json](manifest.json) preserves the full schedules, FIFO reference
  totals, solver settings, and source identities.

## Reproduce

Run from the repository root. Sweeps were recorded at `9006336` and
`a08f4d8`. The second revision adds checkpointing and preserves the same
simulation, optimizer, and experiment settings.

```sh
uv run --locked python -u scripts/run_regime_sweeps.py --workers 8 --output-dir runs/regime-full
uv run --locked python scripts/plot_regime_sweeps.py runs/regime-full --output-dir runs/regime-full/figures
```

The Matplotlib style comes from the MECH 559 L12 Pareto Dominance and Front and L12 DMulti-MADS OMADS Running Example notebooks.
The figures summarize simulator outcomes for three held-out days per workload.
