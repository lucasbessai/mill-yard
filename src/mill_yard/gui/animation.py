"""Record playback as an animated GIF for slides, without opening a window.

Frames are drawn with Pillow from the same session and display projections as the
desktop viewers (`presentation.py`), so a recording shows what a viewer would. Each
pane runs its own simulation and all panes share one clock, so two runs (for
example FIFO on the original layout against tuned dispatch on an optimized layout)
can be compared side by side. A cumulative truck-wait chart under the panes makes
the difference readable at a glance.

Two passes keep the chart's axes fixed: the first runs each pane to record its
truck wait at every frame time, the second runs again and draws. Runs are
deterministic, so both passes see the same states.
"""

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil, hypot, log10

from matplotlib import font_manager
from PIL import Image, ImageDraw, ImageFont

from mill_yard.gui.presentation import infeed_amount, live_metrics, loader_position, truck_wait
from mill_yard.gui.session import SimulationSession
from mill_yard.model.scenario import YardScenario

INK = (31, 42, 36)
MUTED = (94, 110, 102)
FAINT = (205, 213, 207)
GROUND = (241, 243, 236)
CARD = (255, 255, 255)
BACKGROUND = (226, 232, 225)
FOREST = (30, 59, 47)
MOSS = (79, 127, 91)
AMBER = (200, 129, 30)
SAND = (236, 214, 176)
RUST = (181, 67, 47)
SLATE = (46, 110, 142)
GREY = (138, 154, 147)
PLUM = (107, 78, 113)
LOADER_COLORS = (FOREST, SLATE, AMBER, PLUM, MOSS)
# Truck colour by accumulated wait: short, moderate, long.
WAIT_BANDS = ((10.0, MOSS), (30.0, AMBER), (float("inf"), RUST))
SUPERSAMPLE = 2
# Loaders sharing a spot fan out around it, labels on the outer side.
LOADER_OFFSETS = ((14, -10), (14, 12), (-14, -10), (-14, 12), (0, -20))
MOVE_THRESHOLD = 20.0  # Metres; smaller layout changes get no arrow (state them in text).
HEAVY_CAPACITY = 25.0  # Loaders carrying at least this many tonnes are drawn as heavy.


@dataclass(frozen=True)
class Pane:
    """One simulated run shown in its own map.

    `reference` is a scenario whose pile positions are drawn as dashed outlines, with
    arrows to where this pane's piles are, to show a layout change.
    """

    scenario: YardScenario
    policy_factory: Callable[[], object]
    title: str
    label: str
    subtitle: str = ""
    reference: YardScenario | None = None
    color: tuple[int, int, int] = SLATE


def _font(size, bold=False):
    # Matplotlib (a core dependency) ships DejaVu Sans, so text renders the same everywhere.
    path = font_manager.findfont(
        font_manager.FontProperties(family="DejaVu Sans", weight="bold" if bold else "normal")
    )
    return ImageFont.truetype(path, round(size * SUPERSAMPLE))


def _wait_colour(minutes):
    return next(colour for limit, colour in WAIT_BANDS if minutes < limit)


def _clock(minutes):
    hours, rest = divmod(round(minutes), 60)
    return f"{hours}:{rest:02d}"


def _nice_ceiling(value):
    if value <= 0:
        return 1.0
    step = 10 ** int(log10(value))
    for factor in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if factor * step >= value:
            return factor * step
    return 10 * step


def _points(scenario):
    yield from (x.location for x in (*scenario.stops, *scenario.piles, *scenario.infeeds))
    yield from (x.location for x in scenario.loaders)
    yield from (area.queue_location for area in scenario.unloading_areas)


class _Canvas:
    """Draw in output pixels on a supersampled image."""

    def __init__(self, width, height):
        self.image = Image.new("RGB", (width * SUPERSAMPLE, height * SUPERSAMPLE), BACKGROUND)
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}

    def font(self, size, bold=False):
        key = (size, bold)
        if key not in self.fonts:
            self.fonts[key] = _font(size, bold)
        return self.fonts[key]

    @staticmethod
    def _xy(*values):
        return [v * SUPERSAMPLE for v in values]

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, radius=0):
        self.draw.rounded_rectangle(
            self._xy(x0, y0, x1, y1),
            radius=radius * SUPERSAMPLE,
            fill=fill,
            outline=outline,
            width=max(1, round(width * SUPERSAMPLE)),
        )

    def ellipse(self, x, y, r, fill=None, outline=None, width=1):
        self.draw.ellipse(
            self._xy(x - r, y - r, x + r, y + r),
            fill=fill,
            outline=outline,
            width=max(1, round(width * SUPERSAMPLE)),
        )

    def polygon(self, points, fill=None, outline=None):
        self.draw.polygon([(x * SUPERSAMPLE, y * SUPERSAMPLE) for x, y in points], fill, outline)

    def line(self, points, fill, width=1):
        self.draw.line(
            [(x * SUPERSAMPLE, y * SUPERSAMPLE) for x, y in points],
            fill=fill,
            width=max(1, round(width * SUPERSAMPLE)),
            joint="curve",
        )

    def dashed(self, a, b, fill, width=1, dash=6, gap=4):
        length = hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-9:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        s = 0.0
        while s < length:
            e = min(length, s + dash)
            self.line([(a[0] + ux * s, a[1] + uy * s), (a[0] + ux * e, a[1] + uy * e)], fill, width)
            s = e + gap

    def arrow(self, a, b, fill, width=2, head=8):
        length = hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-9:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        base = (b[0] - ux * head, b[1] - uy * head)
        self.line([a, base], fill, width)
        self.polygon(
            [
                b,
                (base[0] - uy * head * 0.55, base[1] + ux * head * 0.55),
                (base[0] + uy * head * 0.55, base[1] - ux * head * 0.55),
            ],
            fill,
        )

    def text(self, x, y, text, size=12, fill=INK, bold=False, anchor="la"):
        self.draw.text(
            (x * SUPERSAMPLE, y * SUPERSAMPLE),
            str(text),
            fill=fill,
            font=self.font(size, bold),
            anchor=anchor,
        )

    def text_width(self, text, size=12, bold=False):
        return self.draw.textlength(str(text), font=self.font(size, bold)) / SUPERSAMPLE

    def finish(self):
        width, height = self.image.size
        return self.image.resize(
            (width // SUPERSAMPLE, height // SUPERSAMPLE), Image.Resampling.LANCZOS
        )


class FrameRenderer:
    """Lay out a title band, one map per pane, metric tiles, and a shared wait chart."""

    HEADER = 58
    LEGEND = 26
    PANE_TITLE = 50
    TILES = 62
    CHART = 176
    MARGIN = 14

    def __init__(self, panes, *, title, width=1280, start=0.0, end=None, series=None):
        if not panes:
            raise ValueError("A recording needs at least one pane")
        self.panes = list(panes)
        self.title = title
        self.width = width
        self.start = start
        self.end = end if end is not None else max(p.scenario.horizon for p in self.panes)
        self.series = series  # (times, [[truck-hours per frame] per pane]) or None
        n, m = len(self.panes), self.MARGIN
        self.pane_width = (width - m * (n + 1)) / n
        points = [p for pane in self.panes for p in _points(pane.scenario)]
        points += [p for pane in self.panes if pane.reference for p in _points(pane.reference)]
        self.min_x = min(p.x for p in points) - 70
        self.max_x = max(p.x for p in points) + 70
        self.min_y = min(p.y for p in points) - 45
        self.max_y = max(p.y for p in points) + 55
        aspect = (self.max_y - self.min_y) / (self.max_x - self.min_x)
        tallest = 620.0 if n == 1 else 520.0
        self.map_height = min(tallest, max(260.0, (self.pane_width - 2 * m) * aspect))
        self.pane_height = self.PANE_TITLE + self.map_height + self.TILES + m
        chart = self.CHART if series is not None else 0
        self.height = round(
            self.HEADER + self.LEGEND + self.pane_height + (chart + m if chart else 0) + m
        )
        self.height += self.height % 2

    # ------------------------------------------------------------------ frames

    def render(self, sessions, time, index=None):
        """Draw every pane at `time`; `index` is the frame's position in the series."""
        canvas = _Canvas(self.width, self.height)
        self._header(canvas, time)
        top = self.HEADER + self.LEGEND
        for i, (pane, session) in enumerate(zip(self.panes, sessions, strict=True)):
            left = self.MARGIN + i * (self.pane_width + self.MARGIN)
            self._pane(canvas, pane, session, left, top)
        if self.series is not None:
            self._chart(canvas, top + self.pane_height + self.MARGIN, index)
        return canvas.finish()

    def _header(self, c, time):
        c.rect(0, 0, self.width, self.HEADER, fill=FOREST)
        c.text(self.MARGIN + 4, self.HEADER / 2, self.title, 21, (255, 255, 255), True, "lm")
        total = max(p.scenario.horizon for p in self.panes)
        clock = f"{_clock(time)} h elapsed  of  {_clock(total)} h"
        c.text(self.width - self.MARGIN - 4, self.HEADER / 2, clock, 19, SAND, True, "rm")
        y, x = self.HEADER + self.LEGEND / 2 + 1, self.MARGIN + 4
        items = [
            ("bay", "truck bay"),
            ("deck", "log deck (stock)"),
            ("mill", "mill infeed"),
            ("heavy", "heavy loader 35 t"),
            ("light", "light loader 15 t"),
        ]
        for kind, label in items:
            if kind == "bay":
                c.rect(x, y - 6, x + 12, y + 6, CARD, SLATE, 1.5, 2)
            elif kind == "deck":
                c.rect(x, y - 6, x + 12, y + 6, SAND, AMBER, 1.5, 2)
            elif kind == "mill":
                c.polygon([(x, y + 6), (x + 6, y - 6), (x + 12, y + 6)], MOSS)
            else:
                c.ellipse(x + 6, y, 6 if kind == "heavy" else 4.5, FOREST, CARD, 1)
            c.text(x + 18, y, label, 12, MUTED, anchor="lm")
            x += 30 + c.text_width(label, 12)
        x += 8
        c.text(x, y, "truck wait:", 12, MUTED, anchor="lm")
        x += c.text_width("truck wait:", 12) + 8
        for (_, colour), label in zip(WAIT_BANDS, ("< 10 min", "10-30", "> 30 min"), strict=True):
            c.rect(x, y - 5, x + 16, y + 5, colour, radius=2)
            c.text(x + 21, y, label, 12, MUTED, anchor="lm")
            x += 30 + c.text_width(label, 12)

    def _pane(self, c, pane, session, left, top):
        m, right = self.MARGIN, left + self.pane_width
        c.rect(left, top, right, top + self.pane_height, CARD, FAINT, 1, 8)
        c.rect(left, top, left + 6, top + self.PANE_TITLE, pane.color, radius=3)
        c.text(left + 16, top + 17, pane.title, 17, INK, True, "lm")
        if pane.subtitle:
            c.text(left + 16, top + 37, pane.subtitle, 12, MUTED, anchor="lm")
        map_top = top + self.PANE_TITLE
        box = (left + m, map_top, right - m, map_top + self.map_height)
        c.rect(*box, GROUND, FAINT, 1, 6)
        self._map(c, pane, session, box)
        self._tiles(c, pane, session, left + m, map_top + self.map_height + 8, right - m)

    def _projection(self, box):
        x0, y0, x1, y1 = box
        scale = min((x1 - x0) / (self.max_x - self.min_x), (y1 - y0) / (self.max_y - self.min_y))
        ox = x0 + ((x1 - x0) - (self.max_x - self.min_x) * scale) / 2
        oy = y1 - ((y1 - y0) - (self.max_y - self.min_y) * scale) / 2

        def project(point):
            return ox + (point.x - self.min_x) * scale, oy - (point.y - self.min_y) * scale

        return project, scale

    def _map(self, c, pane, session, box):
        project, scale = self._projection(box)
        sim, scenario = session.simulation, pane.scenario
        state, now = sim.state, session.display_time
        # Scale bar.
        bar = 100 * scale
        bx, by = box[0] + 14, box[3] - 14
        c.line([(bx, by), (bx + bar, by)], INK, 2.5)
        c.text(bx + bar / 2, by - 5, "100 m", 11, MUTED, anchor="md")
        # Layout change: dashed outline at the reference position, arrow to the new one.
        moves = []
        if pane.reference is not None:
            old = {p.id: p.location for p in pane.reference.piles}
            for pile in scenario.piles:
                before = old.get(pile.id)
                if (
                    before is None
                    or hypot(before.x - pile.location.x, before.y - pile.location.y)
                    < MOVE_THRESHOLD
                ):
                    continue
                a, b = project(before), project(pile.location)
                for p, q in (
                    ((a[0] - 15, a[1] - 15), (a[0] + 15, a[1] - 15)),
                    ((a[0] + 15, a[1] - 15), (a[0] + 15, a[1] + 15)),
                    ((a[0] + 15, a[1] + 15), (a[0] - 15, a[1] + 15)),
                    ((a[0] - 15, a[1] + 15), (a[0] - 15, a[1] - 15)),
                ):
                    c.dashed(p, q, GREY, 1.5, 4, 3)
                c.arrow(a, b, RUST, 2.2, 9)
                moves.append((a, hypot(before.x - pile.location.x, before.y - pile.location.y)))
        # Mill infeeds: a building and a level gauge.
        for spec in scenario.infeeds:
            x, y = project(spec.location)
            amount = infeed_amount(state.infeeds[spec.id], spec.consumption_rate, state.time, now)
            starved = spec.consumption_rate > 0 and amount <= 1e-9
            c.polygon(
                [(x - 16, y + 13), (x - 16, y - 5), (x, y - 17), (x + 16, y - 5), (x + 16, y + 13)],
                MOSS,
            )
            c.rect(x + 22, y - 16, x + 30, y + 13, CARD, INK, 1)
            fraction = min(1.0, max(0.0, amount / spec.capacity))
            if fraction > 0:
                c.rect(
                    x + 23,
                    y + 12 - 28 * fraction,
                    x + 29,
                    y + 12,
                    RUST if fraction < 0.15 else MOSS,
                )
            c.text(x + 36, y - 6, spec.id, 12, FOREST, True, "lm")
            c.text(
                x + 36,
                y + 9,
                "STARVED" if starved else f"{amount:.0f} t",
                11,
                RUST if starved else MUTED,
                starved,
                "lm",
            )
        # Log decks: a square whose fill shows stock.
        for pile in scenario.piles:
            x, y = project(pile.location)
            half = 15 if pile.capacity >= 1000 else 9
            fraction = min(1.0, max(0.0, state.piles[pile.id].amount / pile.capacity))
            c.rect(x - half, y - half, x + half, y + half, SAND, AMBER, 1.6, 3)
            if fraction > 0:
                c.rect(
                    x - half + 2,
                    y + half - 2 - (2 * half - 4) * fraction,
                    x + half - 2,
                    y + half - 2,
                    AMBER,
                    radius=2,
                )
            name = pile.id.replace("_", " ")
            c.text(x, y - half - 4, name, 11, INK, True, "md")
        # Bays and the truck at each.
        for stop in scenario.stops:
            x, y = project(stop.location)
            c.rect(x - 13, y - 13, x + 13, y + 13, CARD, SLATE, 1.6, 3)
            truck_id = state.stops[stop.id]
            if truck_id is not None:
                truck = state.trucks[truck_id]
                self._truck(c, x - 10, y - 6, 20, 12, _wait_colour(truck_wait(truck, now)))
            c.text(x, y + 16, stop.id, 10, MUTED, anchor="ma")
        # Queues: one small truck per waiting truck, oldest first.
        for area in scenario.unloading_areas:
            x, y = project(area.queue_location)
            queue = state.queues.get(area.id, [])
            c.text(x, y - 12, f"{area.id} queue: {len(queue)}", 12, INK, True, "md")
            shown = queue[:10]
            start = x - (len(shown) * 15) / 2
            for i, truck_id in enumerate(shown):
                colour = _wait_colour(truck_wait(state.trucks[truck_id], now))
                self._truck(c, start + i * 15, y - 4, 12, 8, colour)
            if len(queue) > len(shown):
                c.text(
                    start + len(shown) * 15 + 3,
                    y,
                    f"+{len(queue) - len(shown)}",
                    11,
                    RUST,
                    True,
                    "lm",
                )
        # Loaders: a dashed line to where they are driving, then the machine.
        specs = {spec.id: spec for spec in scenario.loaders}
        for index, loader in enumerate(state.loaders.values()):
            colour = LOADER_COLORS[index % len(LOADER_COLORS)]
            at = loader_position(loader, state, scenario, now)
            dx, dy = LOADER_OFFSETS[index % len(LOADER_OFFSETS)]
            px, py = project(at)
            px, py = px + dx, py + dy
            target = self._target(loader, state, scenario)
            if target is not None and loader.phase.startswith("travel"):
                tx, ty = project(target)
                c.dashed((px, py), (tx, ty), colour, 1.6, 5, 4)
            heavy = specs[loader.id].capacity >= HEAVY_CAPACITY
            radius = 8.5 if heavy else 6.5
            c.ellipse(px, py, radius + 1.5, CARD)
            c.ellipse(px, py, radius, colour)
            if loader.carried > 1e-9:
                c.rect(px - 6, py - radius - 6, px + 6, py - radius - 2, (120, 84, 48), radius=1)
            if dx >= 0:
                c.text(px + radius + 3, py + 1, loader.id, 10, colour, True, "lm")
            else:
                c.text(px - radius - 3, py + 1, loader.id, 10, colour, True, "rm")
        # Move labels go on top, on a white pill below the original position.
        for (x, y), metres in moves:
            label = f"moved {metres:.0f} m"
            half = c.text_width(label, 11, True) / 2 + 5
            c.rect(x - half, y + 18, x + half, y + 34, CARD, RUST, 1, 8)
            c.text(x, y + 26, label, 11, RUST, True, "mm")

    @staticmethod
    def _truck(c, x, y, w, h, colour):
        c.rect(x, y, x + w * 0.72, y + h, colour, radius=1.5)
        c.rect(x + w * 0.76, y + h * 0.2, x + w, y + h, INK, radius=1.5)

    @staticmethod
    def _target(loader, state, scenario):
        a = loader.assignment
        if a is None:
            return None
        if loader.phase == "travel_to_source":
            if a.source_kind == "truck":
                truck = state.trucks.get(a.source_id)
                stop = truck.stop_id if truck else None
                return next((s.location for s in scenario.stops if s.id == stop), None)
            return next(p.location for p in scenario.piles if p.id == a.source_id)
        specs = scenario.piles if a.destination_kind == "pile" else scenario.infeeds
        return next(x.location for x in specs if x.id == a.destination_id)

    def _tiles(self, c, pane, session, x0, y0, x1):
        sim, now = session.simulation, session.display_time
        metrics = live_metrics(sim, now)
        waiting = sum(1 for t in sim.state.trucks.values() if not t.active_pickups)
        tiles = [
            ("trucks waiting now", f"{waiting}"),
            ("truck wait so far", f"{metrics['truck_wait'] / 60:.1f} truck-h"),
            ("loader travel", f"{metrics['travel_distance'] / 1000:.1f} km"),
            ("mill starved", f"{metrics['starvation']:.0f} min"),
        ]
        gap, n = 8, len(tiles)
        w = (x1 - x0 - gap * (n - 1)) / n
        for i, (label, value) in enumerate(tiles):
            left = x0 + i * (w + gap)
            highlight = label == "mill starved" and metrics["starvation"] > 0.5
            c.rect(left, y0, left + w, y0 + self.TILES - 14, (244, 246, 242), FAINT, 1, 5)
            c.text(left + 10, y0 + 15, label, 11, MUTED, anchor="lm")
            c.text(left + 10, y0 + 34, value, 17, RUST if highlight else pane.color, True, "lm")

    def _chart(self, c, top, index):
        times, values = self.series
        m = self.MARGIN
        x0, x1, y1 = m, self.width - m, top + self.CHART
        c.rect(x0, top, x1, y1, CARD, FAINT, 1, 8)
        c.text(x0 + 14, top + 16, "Cumulative truck wait (truck-hours)", 14, INK, True, "lm")
        px0, px1 = x0 + 60, x1 - 150
        py0, py1 = top + 34, y1 - 26
        peak = _nice_ceiling(max(max(v) for v in values) * 1.05)
        for k in range(5):
            value = peak * k / 4
            y = py1 - (py1 - py0) * k / 4
            c.line([(px0, y), (px1, y)], FAINT, 1)
            c.text(px0 - 8, y, f"{value:g}", 11, MUTED, anchor="rm")
        span = max(1e-9, self.end - self.start)
        hours = range(ceil(self.start / 60), int(self.end // 60) + 1)
        step = max(1, len(hours) // 8)
        for h in list(hours)[::step]:
            x = px0 + (px1 - px0) * (h * 60 - self.start) / span
            c.text(x, py1 + 6, f"{h} h", 11, MUTED, anchor="ma")
        i = len(times) - 1 if index is None else index
        ends = []
        for pane, series in zip(self.panes, values, strict=True):
            points = [
                (px0 + (px1 - px0) * (t - self.start) / span, py1 - (py1 - py0) * v / peak)
                for t, v in zip(times[: i + 1], series[: i + 1], strict=True)
            ]
            if len(points) > 1:
                c.line(points, pane.color, 3)
            c.ellipse(*points[-1], 4.5, pane.color)
            ends.append((points[-1], pane, series[i]))
        # Labels at the line ends, pushed apart so they never overlap.
        ends.sort(key=lambda e: e[0][1])
        last = -1e9
        for (x, y), pane, value in ends:
            y = max(y, last + 30)
            last = y
            c.text(x + 10, y - 7, pane.label, 12, pane.color, True, "lm")
            c.text(x + 10, y + 8, f"{value:.1f} truck-h", 12, pane.color, anchor="lm")
        if len(self.panes) > 1 and values[0][i] > 1e-6:
            change = 100 * (values[-1][i] / values[0][i] - 1)
            sign = "\u2212" if change < 0 else "+"
            note = f"{self.panes[-1].label}: {sign}{abs(change):.0f}% truck wait vs {self.panes[0].label}"
            c.text(x1 - 14, top + 16, note, 14, self.panes[-1].color, True, "rm")


def _frame_times(start, end, step):
    count = int((end - start) / step + 1e-9)
    times = [start + k * step for k in range(count + 1)]
    if end - times[-1] > 1e-9:
        times.append(end)
    return times


def _session(pane):
    session = SimulationSession(pane.scenario, pane.policy_factory, record="summary")
    if session.decision is not None:
        session.close()
        raise ValueError(f"{pane.title}: recording needs an automated policy")
    return session


def _advance(session, pane, time):
    session.advance_to(time)
    if session.decision is not None:
        raise ValueError(f"{pane.title}: recording needs an automated policy")


def record_gif(
    panes,
    path,
    *,
    title,
    start=0.0,
    end=None,
    speed=20.0,
    fps=12,
    width=1280,
    hold=2.5,
    chart=True,
):
    """Write an animated GIF of the panes from `start` to `end` and return the frame count.

    `speed` is simulation minutes per second of animation, so each frame advances
    `speed / fps` minutes. The last frame is held for `hold` seconds.
    """
    panes = list(panes)
    horizon = max(p.scenario.horizon for p in panes) if panes else 0.0
    end = horizon if end is None else min(end, horizon)
    if not panes:
        raise ValueError("A recording needs at least one pane")
    if not 0 <= start < end:
        raise ValueError("Recording window must satisfy 0 <= start < end <= horizon")
    if speed <= 0 or fps <= 0 or width < 480:
        raise ValueError("Speed and fps must be positive, and width at least 480 pixels")
    times = _frame_times(start, end, speed / fps)
    series = None
    if chart:
        values = []
        for pane in panes:
            session = _session(pane)
            trace = []
            for t in times:
                _advance(session, pane, t)
                trace.append(
                    live_metrics(session.simulation, session.display_time)["truck_wait"] / 60
                )
            session.close()
            values.append(trace)
        series = (times, values)
    renderer = FrameRenderer(panes, title=title, width=width, start=start, end=end, series=series)
    sessions = [_session(pane) for pane in panes]

    def frames():
        for index, t in enumerate(times):
            for session, pane in zip(sessions, panes, strict=True):
                _advance(session, pane, t)
            yield renderer.render(sessions, t, index)

    try:
        stream = frames()
        first = next(stream)
        # Theme colours are pinned exactly; the rest of the palette covers antialiasing.
        fixed = [INK, MUTED, FAINT, GROUND, CARD, BACKGROUND, FOREST, MOSS, AMBER, SAND, RUST]
        fixed += [SLATE, GREY, PLUM, (120, 84, 48), (255, 255, 255), *(p.color for p in panes)]
        extra = first.quantize(colors=128, method=Image.Quantize.MEDIANCUT).getpalette()
        palette = Image.new("P", (1, 1))
        palette.putpalette(([v for colour in fixed for v in colour] + extra)[: 256 * 3])

        def indexed(image):
            return image.quantize(palette=palette, dither=Image.Dither.NONE)

        frame_ms = max(20, round(1000 / fps / 10) * 10)
        durations = [frame_ms] * (len(times) - 1) + [max(frame_ms, round(hold * 1000))]
        indexed(first).save(
            path,
            save_all=True,
            append_images=(indexed(image) for image in stream),
            duration=durations,
            loop=0,
            optimize=False,
        )
    finally:
        for session in sessions:
            session.close()
    return len(times)
