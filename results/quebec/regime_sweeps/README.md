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

### What transfers between workloads

- On held-out peak days, peak training improved the balanced score in five of
  six fleets. For the current fleet, shortfall fell from 551.55 t/day to zero.
  Relative truck wait rose from 0.303 to 0.471 and travel from 0.982 to 1.091.
  Four heavy loaders were the exception: their regular-trained design already
  had zero peak shortfall and scored better than their peak-trained design.
- On held-out regular days, all six peak-trained designs beat FIFO on truck
  wait and five had zero shortfall. Five scored worse than their own
  regular-trained counterparts. Three heavy loaders saw the largest penalty:
  their travel rose from 0.697 to 1.545 times FIFO with zero shortfall in both
  cases. The current fleet scored better after peak training because its
  regular-day shortfall fell from 12.56 t/day to zero.
- Peak training raised the mill weight and lowered the truck weight in five of
  six fleets. In the current fleet the truck weight fell from 0.613 to 0.269 and
  the mill weight rose from 0.322 to 0.379. The cost weight and layout also
  changed. These are outcomes of joint tuning on these schedules.

This supports testing dispatch settings for different workloads. Choosing a
seasonal fleet would also require ownership and operating costs and more
validation on independent peak days.

## Fleet-size sensitivity during training

Each row adds one loader and retunes both layout and dispatch at alpha = 0.5.
The percentages compare fleets within the same training workload, using that
workload's FIFO references. A negative number means the metric decreased.

| Fleet change | Regular wait | Regular travel | Regular score | Peak wait | Peak travel | Peak score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3H to 4H | −57% | −2% | −19% | −75% | −23% | −33% |
| 2H + 1L to 3H + 1L | −66% | +1% | −17% | −78% | −4% | −24% |
| 3H + 1L to 3H + 2L | −36% | +9% | +4% | −54% | +7% | +2% |

A fourth heavy loader cut truck wait substantially on both workloads. The
reduction in balanced score was larger under peak arrivals for both fourth
loader comparisons, also at alpha = 0.25 and 0.75. Adding a light loader as
the fifth machine reduced wait and increased travel, which raised the balanced
score at alpha = 0.5.

## Travel and work by loader type

The table shows light loaders' share of all kilometres, pooled over each
three-day held-out cohort for the alpha = 0.5 designs. Heavy loaders account for
the remaining distance. The 3H and 4H fleets have zero light-loader travel.

| Fleet | Regular test, regular-trained | Regular test, peak-trained | Peak test, regular-trained | Peak test, peak-trained |
| --- | ---: | ---: | ---: | ---: |
| 2H + 1L (current) | 49% | 31% | 46% | 48% |
| 2H + 2L | 66% | 66% | 63% | 64% |
| 3H + 1L | 41% | 41% | 37% | 38% |
| 3H + 2L | 58% | 57% | 53% | 55% |

A light loader typically drove 1.7 to 2.1 times as far per machine as a heavy
loader. The exception was the current fleet's peak-trained design on regular
test days: the light loader averaged 20.1 km/day, and the heavy loaders averaged
22.3 km/day each. In the other mixed fleets, changing the training workload
shifted the light share by less than two percentage points on the same test
days.

The event replays show **light loaders taking a disproportionate share of mill
work and also helping unload trucks**. In 15 of the 16 mixed-fleet comparisons,
light loaders handled a greater share of mill-feed tonnes than of truck-to-pile tonnes. For
example, the peak-trained 2H + 2L design on peak days put 80% of mill-feed tonnes
and 37% of truck-to-pile tonnes on light loaders. When light loaders picked up
wood from trucks, 65% to 100% of their truck pickup tonnage came from trucks
that at least one heavy loader also served on that day.

Heavy loaders did most of the truck unloading and moved between bays. In these
mixed fleets each heavy loader served four or five bays across the three test
days in its cohort. Its busiest bay accounted for roughly 30% to 50% of its truck
pickup tonnage.
Average loaded legs were about 40 to 60 m for truck-to-pile jobs and 150 to 300 m
for mill feeding across the combinations. Within mill feeding, the light
loaders' average loaded legs were generally shorter than the heavy loaders'.
The replays show a preference for light loaders on mill work. They do not
isolate the effects of speed, capacity, and the fitted weights.

The breakdown replays the alpha = 0.5 designs in each fleet and regime's
`pareto.json` on the schedules in [manifest.json](manifest.json). The 48 replays
reproduce the fleet travel ratios in [scores.csv](scores.csv). Loader travel
uses the horizon totals, including partial legs. Job tonnage uses completed
deposits. Shares for shared trucks and individual bays use completed pickups
joined to the truck's bay admission event. Loaded leg lengths use completed
travel to the destination.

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
uv run --locked python -u scripts/studies/regime_sweeps.py --workers 8 --output-dir runs/regime-full
uv run --locked python scripts/studies/plot_regime_sweeps.py runs/regime-full --output-dir runs/regime-full/figures
uv run --locked python scripts/studies/package_regime_sweeps.py   # verify, then write this folder
```

The Matplotlib style comes from the MECH 559 L12 Pareto Dominance and Front and L12 DMulti-MADS OMADS Running Example notebooks.
The figures summarize simulator outcomes for three held-out days per workload.
