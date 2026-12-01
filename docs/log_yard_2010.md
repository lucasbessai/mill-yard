# The `3areas_quebec` log yard

The `3areas_quebec` configurations approximate a real Quebec softwood sawmill log
yard within this project's simplified model. The source is:

> D. Beaudoin, L. LeBel and M. A. Soussi (2012). "Discrete Event Simulation to
> Improve Log Yard Operations." *INFOR* 50(4):175-185. doi:10.3138/infor.50.4.175

The mill is Les Produits Forestiers DG at Saint-Aurélie, QC. It consumes
600 000 m³ a year and serves up to 140 log trucks a day. The paper's simulation
reproduced the yard's measured truck cycle time (32.4 min simulated, 32.5 min
observed). The values below come from the paper unless marked *assumed*. This is
a plausibility-checked approximation, not a calibration of this model.

## Files

| Input | File |
| --- | --- |
| Yard | `configs/yards/3areas_quebec__5bays_4piles_2mills_3loaders_mixed.yaml` |
| Initial conditions | `configs/initial_conditions/3areas_quebec__5bays_4piles_2mills_3loaders_mixed__winter_stock.yaml` |
| Truck schedules | `configs/truck_schedules/3areas_quebec__*.yaml` (eight sampled days) |
| Experiments | `configs/experiments/log_yard/` (one per schedule) |
| Feature-scored profile | `configs/policies/feature_scored__v4_4weights_log_yard.yaml` |
| Optimization problems | `configs/optimization/policy/3areas_quebec__*.yaml`, `configs/optimization/layout/3areas_quebec__*.yaml` |
| Sampler | `src/mill_yard/scenarios/log_yard_2010.py`, `scripts/generate_log_yard_schedules.py` |

## From the paper to the model

| Quantity | Paper | Model |
| --- | --- | --- |
| Operating day | 840 min (14 h); queues empty each morning | `horizon: 840`; empty queues; no overtime |
| Truck arrivals, paved road | Gamma inter-arrivals, shape 0.83, scale 29.36 min | Sampled from the same gamma |
| Truck arrivals, dirt road | Empirical CDF (Figure 5) | Digitized CDF, mean gap 26.1 min |
| Trucks per day | 481 in a 7-day reference week (about 69/day); up to 140 at peak | 66.7 expected (68.5 sampled mean); peak days use 2.1× the rates |
| Trailer mix, paved | 59% tree-length, 30% shortwood, 11% flatbed | Same; selects the unloading area and load distribution |
| Trailer mix, dirt | 62% off-road tree-length, 38% off-road shortwood | Same |
| Loads | Burr XII (standard tree-length); empirical CDFs (Figures 6, 7) | Same; means 37, 36, 26, 59, and 60 t |
| Mill demand | 90 t/h: slasher 58.5 t/h, wave 31.5 t/h | `consumption_rate` 0.975 and 0.525 t/min |
| Feeding decks | Capacity 300 t (slasher), 100 t (wave); reorder points 20 t and 10 t | `capacity`; `low` = reorder point; `target` half full (*assumed*) |
| Loaders | Tanguay, Liebherr at 25 km/h; Volvo at 40 km/h | `speed` 416.667 and 666.667 m/min |
| Truck unloading | Uniform times (Table 2), about 3.7 t/min (Tanguay/Liebherr) and 3.2 t/min (Volvo) | See handling rates below |
| Retrieval | 35 t trailer; loading about 6.8 t/min, unloading about 4.7 t/min (Figure 8) | Tanguay/Liebherr `capacity: 35` |
| Layout | Figure 1, scale bar 300 m | Coordinates read by eye, ±20 m; origin at the scale; spread slightly for the GUI (below) |

**Handling rates.** The model uses one pickup rate and one deposit rate for both
truck unloading and retrieval. The real yard is faster at unloading than at
retrieval, so the rates are a compromise. Tanguay and Liebherr use 7.5 and
5.5 t/min, which is 0.315 min/t. A 35 t retrieval then takes 11 min, against the
paper's 11.8–13.5 min. A 37 t standard truck takes 12 min of handling, against the
paper's 8–9.5 min. The Volvo unloads about 15% slower than the others (Table 2),
so it gets 6.5 and 4.5 t/min. The paper gives no Volvo retrieval data, so the
Volvo's 15 t carry capacity is *assumed*.

**Names.** The model carries one homogeneous material, so names describe role,
location, or load rather than wood type:

| Element | Names | Paper equivalent |
| --- | --- | --- |
| Unloading areas | `west`, `north`, `scale` | Tree-length zone (5), shortwood zone (6), measuring zone (4) |
| Bays | `west-1`, `west-2`, `north-1`, `north-2`, `scale-1` | Unloading spots beside the decks |
| Piles | `deck_1`, `deck_2`, `deck_3` (stocking decks), `temp_1` (300 t temporary pile) | Zone 5 halves, zone 6, measuring zone |
| Truck IDs | `std###` (about 36 t), `hvy###` (about 60 t), `lt###` (about 26 t) | Standard, off-road, and flatbed trailers |
| Infeeds | `slasher`, `wave` | Mill entrances 8 and 7 |

**Geometry.** Trucks unload beside a stocking deck, so each bay sits about 45 m
beside its pile.
- **Tree-length zone (5).** It spans about 520 m by 240 m west of the mill and
  becomes two piles. `deck_1` is about 190 m from the slasher and `deck_2`
  about 445 m.
- **Shortwood zone (6).** It is north of the mill and becomes `deck_3`, about
  120 m from the wave.
- **Measuring zone (4).** It sits by the scale and becomes `temp_1`, where
  flatbed loads wait to be measured.

Elements were then nudged so the GUI's fixed-size glyphs and labels do not
overlap. Bays sit east or west of their decks rather than below them, and the
mill entrances are 115 m apart rather than about 35 m. Each deck-to-entrance
distance stays within about 20 m of the map. Pile capacities (8000/6000 t) and
morning stock (about 10 500 t) are *assumed* to be days of demand. The paper
describes inventory being built up in February: a sampled day delivers about
3100 t, while the mill consumes 1260 t.

## What the simplified model cannot represent

- **One homogeneous material.**
  - In the real yard, tree-length wood feeds only the slasher and shortwood only
    the wave. Here any pile can feed either entrance.
  - Trailer type only selects the unloading area and load, so a tree-length
    truck at `west-1` could be unloaded into `deck_3`.
  - Loader-to-trailer compatibility (Table 1) is absent: every loader can unload
    every truck.
- **Bays beside decks, not unloading in place.** Real trucks park at a deck
  and are unloaded onto it. Here a loader carries each load about 45 m from the
  bay to its deck. This is deliberate: with in-place unloading, moving a pile
  would also move its bay, and the layout problem's trade-off (piles near the
  bays versus near the mill) would disappear.
- **No direct truck-to-slasher unloading.** The real yard sends tree-length
  trucks straight to the slasher when it has room. Here every load goes
  through a pile. Direct feeding would add a route type to every policy and
  make pile placement matter less, so it is left as future work.
- **No truck movement.** Scale crossings, driving in the yard, and log-by-log
  measuring are absent, so model truck time covers waiting and unloading only.
  The paper's cycle time includes about two scale crossings and driving.
- **Aggregated piles.** The 44 and 30 deck areas become three piles. Travel inside
  a zone is therefore approximate.
- **No breaks or overtime.**
  - The paper's Tanguay and Liebherr alternate a 30-minute lunch break; the model
    has no breaks.
  - The paper serves every truck at closing; here unfinished trucks stay unfinished.
- **Deterministic days.** Each schedule is one fixed sample, and handling times
  are fixed rates rather than the paper's distributions. Several sampled days
  stand in for replications.

## Plausibility check

These are single runs on the checked-in days. Wait is truck-minutes from arrival
to the end of unloading, summed over trucks and divided by the truck count.
Travel is the whole fleet's travel for the day. The log-yard profile uses
`search: sequential` (see [the feature-scored policy](feature_scored_policy.md#faster-approximate-searches)).

The days have three roles:

- **Training** (`reference_day1-3`, seeds 1–3): the days optimization problems use.
- **Validation** (`validation_day1-3`, seeds 5–7): held out from every problem, to
  check that an optimized design is not tuned to the training days. They are
  sampled at the same rates and happen to be busier (75–81 trucks against 68–73).
- **Stress** (`peak_day1`) and a short `reference_morning` (seed 4) for quick checks.

| Day | Policy | Mean wait (min/truck) | Travel (km) | Unfinished trucks | Mill shortfall (t) |
| --- | --- | --- | --- | --- | --- |
| reference day 1 (70 trucks) | `fifo` | 10.4 | 44.4 | 1 | 0 |
| reference day 1 | `feature-scored` (log-yard profile) | 7.2 | 45.3 | 1 | 0 |
| reference day 2 (68) | `fifo` | 14.1 | 48.1 | 0 | 0 |
| reference day 2 | `feature-scored` (log-yard profile) | 6.7 | 46.2 | 1 | 0 |
| reference day 3 (73) | `fifo` | 17.3 | 47.6 | 2 | 0 |
| reference day 3 | `feature-scored` (log-yard profile) | 7.5 | 46.8 | 0 | 0 |
| validation day 1 (81) | `fifo` | 20.5 | 57.4 | 4 | 0 |
| validation day 1 | `feature-scored` (log-yard profile) | 8.2 | 55.4 | 4 | 0 |
| validation day 2 (78) | `fifo` | 19.7 | 49.7 | 3 | 0 |
| validation day 2 | `feature-scored` (log-yard profile) | 9.1 | 50.6 | 2 | 0 |
| validation day 3 (75) | `fifo` | 21.5 | 57.4 | 1 | 0 |
| validation day 3 | `feature-scored` (log-yard profile) | 11.7 | 53.1 | 2 | 0 |
| peak day (133) | `fifo` | 127 | 73.4 | 33 | 0 |
| peak day | `feature-scored` (log-yard profile) | 61 | 72.0 | 11 | 4.0 |

The paper reports these figures under its current FIFO practice:
- truck waits with a median of about 7 min and a third quartile of about 16 min
  (Figure 11);
- loaders driving about 21 km a day (Figure 12).

The model's FIFO waits are in that range. Its travel is about twice as high.
Splitting FIFO's travel on reference day 1 by job type shows why:

| Travel | km |
| --- | --- |
| Carrying truck loads from bay to deck | 6.9 |
| Driving to the next truck: returns from a deck to its bay, and moves between areas | 26.6 |
| Retrieval from decks to the mill, both legs | 10.9 |

Putting every bay on its deck (in-place unloading) cuts about 10 km. Most of
the rest is loaders moving between areas, because FIFO sends any loader to any
truck, while the real yard pairs loaders with trailer types (Table 1). Both are
what the optimizations act on: layout changes deck-to-bay and deck-to-mill
distances, and dispatch changes how often loaders cross between areas.

At peak rates, the model has no overtime and loaders handle every tonne through a
pile. Both make the peak day much harder than in the real yard.

The bundled `feature_scored__v4_4weights` profile left 27–52 of about 70 trucks
unfinished on the reference days. Its references suit small yards whose jobs last
a few minutes. Here a job takes about 12 minutes of handling, so the cost term
outweighs a fresh truck's waiting value. The log-yard profile changes three things:
- It rescales the time, cost, and inventory references.
- It sets pile targets near the actual stock.
- It sets the inventory weight to zero, because pile balance is irrelevant within
  one day.

## Regenerating and extending

```powershell
uv run python scripts/generate_log_yard_schedules.py
```

The script rewrites the eight checked-in schedules. A test fails if a checked-in
file no longer matches its seed. To add days, extend `DEFAULT_DAYS`.
`sample_arrivals(seed, horizon=..., intensity=..., arrival_window=...)` can
also build schedules in memory for stochastic studies. Drive its seed from the
`PolicyRun` seed to keep optimization caching valid.

The paper's sensitivity analysis (Table 4) varies mill demand (80/90/100 t/h) and
loader speeds (Volvo 30/40 km/h; Tanguay and Liebherr 15/25 km/h). Model these as
yard variants by changing `consumption_rate` and `speed`.
