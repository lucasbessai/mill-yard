"""Truck arrivals sampled from a measured Quebec sawmill log yard.

Source: D. Beaudoin, L. LeBel and M. A. Soussi (2012), "Discrete Event Simulation
to Improve Log Yard Operations", INFOR 50(4):175-185, doi:10.3138/infor.50.4.175.
The data are one week of transportation slips (February 2010, 481 trucks) at a
600 000 m3/year softwood sawmill near the Maine border. The yard runs one 840-minute
day; trucks enter from a paved public road or a dirt forestry road.

- Paved road: gamma inter-arrival times (shape 0.83, scale 29.36 min); 59% standard
  tree-length, 30% standard shortwood, and 11% flatbed trailers.
- Dirt road: empirical inter-arrival times (Figure 5); 62% off-road tree-length and
  38% off-road shortwood trailers. Off-road trailers carry heavier loads.
- Standard tree-length loads follow a Burr XII distribution (k = 4.16,
  alpha = 13.12, scale 42.99 t). Other loads are the paper's empirical CDFs.

The empirical CDFs below were digitized from the paper's figures by eye, so each
point is approximate (about +/- 1 min, 1 t, or 0.02 probability). Multi-purpose
trailers (under 1% of trucks) are omitted, as they were in the paper's week.

The model carries one homogeneous material, so trailer type only selects the
unloading area and load distribution. Areas are named by location: tree-length
trucks queue at `west`, shortwood at `north`, and flatbeds at `scale`. Truck IDs
name the load class rather than the wood: `std` (standard trailers, about 36 t),
`hvy` (off-road trailers, about 60 t), and `lt` (flatbeds, about 26 t).
"""

import random
from bisect import bisect_left
from itertools import pairwise
from math import fsum

from mill_yard.model.configuration import ScheduledArrival, TruckSchedule

DAY = 840.0
PAVED_GAMMA = (0.83, 29.36)  # shape, scale (minutes)
STANDARD_TREE_LENGTH_BURR = (4.16, 13.12, 42.99)  # k, alpha, scale (tonnes)

# Empirical CDFs as (value, cumulative probability) points, linear in between.
DIRT_INTERARRIVAL = (
    (0, 0.0), (1, 0.03), (3, 0.15), (5, 0.17), (6, 0.25), (8, 0.30), (10, 0.32),
    (12, 0.35), (13, 0.40), (15, 0.44), (17, 0.48), (19, 0.50), (20, 0.52),
    (22, 0.60), (25, 0.64), (28, 0.66), (30, 0.70), (33, 0.75), (36, 0.78),
    (38, 0.80), (42, 0.82), (47, 0.85), (52, 0.87), (60, 0.88), (70, 0.90),
    (80, 0.92), (90, 0.94), (100, 0.97), (112, 1.0),
)  # fmt: skip
STANDARD_SHORTWOOD = (
    (24, 0.0), (26, 0.02), (28, 0.05), (30, 0.07), (32, 0.25), (34, 0.38),
    (36, 0.65), (38, 0.77), (40, 0.83), (42, 0.87), (44, 0.89), (46, 0.92),
    (48, 1.0),
)  # fmt: skip
FLATBED = (
    (22, 0.17), (23, 0.23), (24, 0.30), (25, 0.47), (26, 0.71), (29, 0.71),
    (30, 0.82), (31, 0.82), (32, 0.88), (33, 0.94), (34, 0.94), (35, 1.0),
)  # fmt: skip
OFF_ROAD_TREE_LENGTH = (
    (10, 0.0), (15, 0.01), (25, 0.02), (30, 0.03), (35, 0.04), (40, 0.06),
    (45, 0.11), (50, 0.24), (55, 0.42), (60, 0.53), (65, 0.66), (70, 0.77),
    (75, 0.86), (80, 0.94), (85, 0.97), (90, 0.99), (100, 1.0),
)  # fmt: skip
OFF_ROAD_SHORTWOOD = (
    (40, 0.0), (45, 0.05), (50, 0.21), (55, 0.58), (60, 0.62), (65, 0.67),
    (70, 0.78), (75, 0.87), (80, 0.89), (85, 0.93), (90, 0.97), (95, 0.99),
    (100, 1.0),
)  # fmt: skip

# Paper trailer type -> (unloading area, load-class ID prefix, load CDF or None
# for the Burr fit).
TRAILERS = {
    "standard_tree_length": ("west", "std", None),
    "standard_shortwood": ("north", "std", STANDARD_SHORTWOOD),
    "flatbed": ("scale", "lt", FLATBED),
    "off_road_tree_length": ("west", "hvy", OFF_ROAD_TREE_LENGTH),
    "off_road_shortwood": ("north", "hvy", OFF_ROAD_SHORTWOOD),
}
PAVED_MIX = (("standard_tree_length", 0.59), ("standard_shortwood", 0.30), ("flatbed", 0.11))
DIRT_MIX = (("off_road_tree_length", 0.62), ("off_road_shortwood", 0.38))


def empirical_quantile(points, u):
    """Invert a piecewise-linear CDF; probability below the first point maps to it."""
    probabilities = [p for _, p in points]
    i = bisect_left(probabilities, u)
    if i == 0:
        return float(points[0][0])
    if i == len(points):
        return float(points[-1][0])
    (x0, p0), (x1, p1) = points[i - 1], points[i]
    return x0 + (x1 - x0) * (u - p0) / (p1 - p0) if p1 > p0 else float(x1)


def empirical_mean(points):
    """Mean of a piecewise-linear CDF, with any initial mass at the first point."""
    mean = points[0][0] * points[0][1]
    for (x0, p0), (x1, p1) in pairwise(points):
        mean += (p1 - p0) * (x0 + x1) / 2
    return mean


def burr_quantile(u, k, alpha, scale):
    """Inverse CDF of Burr XII: F(x) = 1 - (1 + (x / scale)^alpha)^(-k)."""
    return scale * ((1 - u) ** (-1 / k) - 1) ** (1 / alpha)


def expected_trucks(horizon=DAY, intensity=1.0):
    """Expected arrivals from both roads (renewal approximation)."""
    paved = PAVED_GAMMA[0] * PAVED_GAMMA[1]
    return intensity * horizon * (1 / paved + 1 / empirical_mean(DIRT_INTERARRIVAL))


def _load(rng, trailer):
    _, _, cdf = TRAILERS[trailer]
    u = rng.random()
    if cdf is None:
        return burr_quantile(u, *STANDARD_TREE_LENGTH_BURR)
    return empirical_quantile(cdf, u)


def _pick(rng, mix):
    u, total = rng.random(), 0.0
    for trailer, share in mix:
        total += share
        if u < total:
            return trailer
    return mix[-1][0]


def sample_arrivals(seed, *, horizon=DAY, intensity=1.0, arrival_window=None):
    """Sample one day of arrivals from both roads.

    `intensity` multiplies both arrival rates (inter-arrival times are divided by
    it), e.g. about 2 for the paper's 140-truck peak days. Arrivals stop at
    `arrival_window` (default: the horizon). Times are rounded to 0.1 min and
    loads to 0.1 t, so YAML files reproduce the sampled values exactly.
    """
    if intensity <= 0:
        raise ValueError("intensity must be positive")
    window = horizon if arrival_window is None else arrival_window
    rng = random.Random(seed)
    trucks = []
    for road, mix in (("paved", PAVED_MIX), ("dirt", DIRT_MIX)):
        time = 0.0
        while True:
            if road == "paved":
                gap = rng.gammavariate(*PAVED_GAMMA)
            else:
                gap = empirical_quantile(DIRT_INTERARRIVAL, rng.random())
            time += gap / intensity
            if time >= window:
                break
            trailer = _pick(rng, mix)
            trucks.append((round(time, 1), trailer, max(1.0, round(_load(rng, trailer), 1))))
    trucks.sort()
    counts = {}
    arrivals = []
    for time, trailer, quantity in trucks:
        area, prefix, _ = TRAILERS[trailer]
        counts[prefix] = counts.get(prefix, 0) + 1
        arrivals.append(ScheduledArrival(time, quantity, f"{prefix}{counts[prefix]:03d}", area))
    return TruckSchedule(horizon, tuple(arrivals))


def summary(schedule):
    """Count and tonnage per unloading area, for documentation and checks."""
    result = {}
    for a in schedule.arrivals:
        count, tonnes = result.get(a.area_id, (0, []))
        result[a.area_id] = (count + 1, [*tonnes, a.quantity])
    return {area: (count, fsum(t)) for area, (count, t) in sorted(result.items())}
