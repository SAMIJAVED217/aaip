"""Independent safety check of city deliveries.

Uses only the problem and the timed waypoints, in metres and seconds. It shares no geometry with the planner, so that a
mistake there cannot hide itself here. All distances are exact for straight pieces flown at constant speed.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from itertools import combinations, pairwise

from app.swarm.city import City

TOL = 1e-4


@dataclass
class CityReport:
    ok: bool = True
    problems: list[str] = field(default_factory=list)
    conflicts: int = 0  # pairs of drones that come too close at some time
    min_gap_m: float | None = None  # smallest free space between two drones, hull to hull

    def fail(self, text: str) -> None:
        self.ok = False
        self.problems.append(text)


def _at(path: list, times: list[float], t: float) -> list[float]:
    if t <= times[0]:
        return list(path[0][1:])
    if t >= times[-1]:
        return list(path[-1][1:])
    a, b = path[(i := bisect_right(times, t) - 1)], path[i + 1]
    u = (t - a[0]) / (b[0] - a[0])
    return [p + u * (q - p) for p, q in zip(a[1:], b[1:], strict=True)]


def closest(p: list, q: list) -> float:
    """Smallest distance between two drones, standing still before their first and after their last waypoint."""
    tp, tq = [w[0] for w in p], [w[0] for w in q]
    cuts = sorted({*tp, *tq})
    best = math.dist(p[0][1:], q[0][1:])
    ends = [[a - b for a, b in zip(_at(p, tp, t), _at(q, tq, t), strict=True)] for t in cuts]
    for a, b in pairwise(ends):
        v = [y - x for x, y in zip(a, b, strict=True)]
        vv = sum(x * x for x in v)
        u = min(1.0, max(0.0, -sum(x * y for x, y in zip(a, v, strict=True)) / vv)) if vv else 0.0
        best = min(best, math.hypot(*(x + u * y for x, y in zip(a, v, strict=True))))
    return best


def _box_distance(a: tuple, b: tuple, low: tuple, high: tuple) -> float:
    """Smallest distance from the line a-b to a box. The distance to a box is convex along a line."""

    def far(u: float) -> float:
        point = (x + u * (y - x) for x, y in zip(a, b, strict=True))
        return math.hypot(*(max(lo - x, 0.0, x - hi) for x, lo, hi in zip(point, low, high, strict=True)))

    lo, hi = 0.0, 1.0
    for _ in range(40):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if far(m1) <= far(m2):
            hi = m2
        else:
            lo = m1
    return min(far(0.0), far(1.0), far((lo + hi) / 2))


def _apart(a: tuple, b: tuple, low: tuple, high: tuple, r: float) -> bool:
    return any(min(x, y) - r >= hi or max(x, y) + r <= lo for x, y, lo, hi in zip(a, b, low, high, strict=True))


def check_city(city: City, paths: dict[str, list]) -> CityReport:
    rep = CityReport()
    size = (city.nx * city.cell_m, city.ny * city.cell_m, city.nz * city.cell_m)
    blocks = [city.bounds(b) for b in city.buildings]
    zones = [(z, *city.bounds(z.box)) for z in city.zones]
    for c in city.couriers:
        path = paths.get(c.id)
        if not path or len(path) < 2:
            rep.fail(f"{c.id} has no path")
            continue
        hub, goal = city.point(c.hub), city.point(c.goal)
        if any(b[0] <= a[0] for a, b in pairwise(path)):
            rep.fail(f"{c.id} does not move forward in time")
            continue
        if math.dist(path[0][1:], hub) > TOL or math.dist(path[-1][1:], hub) > TOL:
            rep.fail(f"{c.id} does not start and end at its hub place")
        if path[0][0] < c.ready_s - TOL:
            rep.fail(f"{c.id} leaves before it is ready")
        if city.on_time and (path[0][0] > c.ready_s + TOL or math.dist(path[0][1:], path[1][1:]) <= TOL):
            rep.fail(f"{c.id} does not leave on time")
        stops = [
            b[0] - a[0] for a, b in pairwise(path) if math.dist(a[1:], goal) <= TOL and math.dist(b[1:], goal) <= TOL
        ]
        if sum(stops) < city.handover_s - TOL:
            rep.fail(f"{c.id} does not stay long enough at its customer")
        for a, b in pairwise(path):
            p, q = a[1:], b[1:]
            if math.dist(p, q) > c.speed_mps * (b[0] - a[0]) + TOL:
                rep.fail(f"{c.id} is faster than it can fly at {a[0]:.0f} s")
            if any(not -TOL <= x <= s + TOL for w in (p, q) for x, s in zip(w, size, strict=True)):
                rep.fail(f"{c.id} leaves the airspace at {a[0]:.0f} s")
            if (p[2] <= 0 or q[2] <= 0) and math.dist(p[:2], q[:2]) > TOL:
                rep.fail(f"{c.id} moves sideways on the ground at {a[0]:.0f} s")
            for low, high in blocks:
                if not _apart(p, q, low, high, c.radius_m) and _box_distance(p, q, low, high) < c.radius_m - TOL:
                    rep.fail(f"{c.id} hits a building at {a[0]:.0f} s")
            still = p == q and min(math.dist(p, hub), math.dist(p, goal)) <= TOL
            for z, low, high in zones:
                s, e = max(a[0], z.from_s), min(b[0], z.until_s)
                if still or e - s <= TOL:
                    continue
                at = [
                    tuple(x + (t - a[0]) / (b[0] - a[0]) * (y - x) for x, y in zip(p, q, strict=True)) for t in (s, e)
                ]
                if not _apart(*at, low, high, c.radius_m) and _box_distance(*at, low, high) < c.radius_m - TOL:
                    rep.fail(f"{c.id} is in {z.name} while it is closed, at {s:.0f} s")
    team = [c for c in city.couriers if len(paths.get(c.id) or []) > 1]
    for a, b in combinations(team, 2):
        gap = closest(paths[a.id], paths[b.id]) - a.radius_m - b.radius_m
        rep.min_gap_m = gap if rep.min_gap_m is None else min(rep.min_gap_m, gap)
        if gap < city.gap_m - TOL:
            rep.conflicts += 1
            rep.fail(f"{a.id} and {b.id} come within {max(0.0, gap):.2f} m")
    return rep
