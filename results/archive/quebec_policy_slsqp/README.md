# Quebec dispatch policy experiments

> **Archived.** This study scored policies with an earlier fixed-reference objective
> (wait, travel, and shortfall divided by 600 truck-minutes, 40 km, and 10 t), not
> the FIFO-relative objective of the current studies in
> [results/quebec/](../../quebec/README.md), so its objective values don't compare
> with theirs. It was run on the `feature-mdo-smoothness` branch and is kept for the
> record.

All comparisons use the same Quebec yard, winter starting inventory, and simulation
seed 0. The objective averages truck wait, loader travel, and mill shortfall with
equal weights after dividing by 600 truck-minutes, 40,000 metres, and 10 tonnes,
respectively. Each table equally averages scenario totals over their original
horizons.

MADS uses OMADS search and poll with seed 42 and a budget of 100 unique designs.
SLSQP tries the baseline, truck-led, and mill-led starts with both `1e-4` and
`1e-2` stick-coordinate steps. Each run allows 20 iterations with `ftol=1e-6`.
The comparison uses the feasible returned SLSQP weights with the lowest
independently verified objective. Both studies selected the truck-led start
with step `1e-2`. The study's runner and configuration are preserved at
`71f0846` (tag `archive/feature-mdo-smoothness`; see
[docs/history.md](../../../docs/history.md)). There, add `--scenarios all` for the
five-scenario fit. The [MDO optimization guide](../../../docs/optimization.md#slsqp-policy-experiments)
describes the current runner, which defaults to a FIFO-relative objective.

## Three reference days

The policies were evaluated on the same 70-, 68-, and 73-truck days used for
fitting the feature-scored weights. FIFO uses its default thresholds. MADS used
94 objective evaluations. The six SLSQP runs made 138 objective calls.

| Dispatch policy | Mean objective ↓ | Truck wait (truck-min/scenario) ↓ | Loader travel (km/scenario) ↓ | Mill shortfall (t/scenario) ↓ |
|---|---:|---:|---:|---:|
| FIFO | 0.8352 | 861.7 | 42.78 | 0.000 |
| MADS | 0.5035 | 314.8 | 39.43 | 0.000 |
| SLSQP | 0.4798 | 311.0 | 36.84 | 0.000 |

[Per-scenario results](reference-days.csv) · [SLSQP solver runs](slsqp-reference-runs.csv)

## Held-out Quebec scenarios

The 22-truck, four-hour reference morning and the 133-truck, 14-hour peak day
were scored with the policies from the three-day comparison. SLSQP had the
shortest truck wait but incurred 401.57 tonnes of mill shortfall on the peak day.

| Dispatch policy | Mean objective ↓ | Truck wait (truck-min/scenario) ↓ | Loader travel (km/scenario) ↓ | Mill shortfall (t/scenario) ↓ |
|---|---:|---:|---:|---:|
| FIFO | 5.1249 | 8,597.2 | 41.84 | 0.000 |
| MADS | 2.6468 | 4,046.3 | 44.26 | 0.900 |
| SLSQP | 8.3205 | 2,288.0 | 41.88 | 201.013 |

[Per-scenario results](held-out.csv)

## All five Quebec scenarios

All three policies were tuned and scored on the five scenarios. FIFO's three
replenishment fractions (`low_fraction`, `target_fraction`, and
`max_refill_fraction`) were tuned with the same MADS search settings. FIFO used
100 objective evaluations, the feature-scored MADS fit used 74, and SLSQP made
113 objective calls across its six runs. Shortfall values below 0.0005 tonnes
round to zero in the tables.

| Dispatch policy | Mean objective ↓ | Truck wait (truck-min/scenario) ↓ | Loader travel (km/scenario) ↓ | Mill shortfall (t/scenario) ↓ |
|---|---:|---:|---:|---:|
| Tuned FIFO | 2.0356 | 3,022.0 | 42.80 | 0.000 |
| MADS | 1.2608 | 1,664.4 | 40.34 | 0.000 |
| SLSQP | 1.2812 | 1,693.5 | 40.04 | 0.200 |

[Per-scenario results](all-five.csv) · [SLSQP solver runs](slsqp-all-five-runs.csv)

## Selected policies

Feature-scored weights are listed in truck, mill, inventory, cost order.
Bay-release weight is zero in each fit.

| Fit | Truck | Mill | Inventory | Cost |
|---|---:|---:|---:|---:|
| Three-day MADS | 0.2875 | 0.7105279018 | 0.0000049302 | 0.0019671680 |
| Three-day SLSQP | 0.6139353909 | 0.3860646091 | 0 | 0 |
| Five-scenario MADS | 0.2563671875 | 0.7436286628 | 0.0000000212 | 0.0000041285 |
| Five-scenario SLSQP | 0.3685901530 | 0.6314098470 | 0 | 0 |

Tuned FIFO used fractions of 0.2725, 0.3760, and 0.8550 in the order above.
