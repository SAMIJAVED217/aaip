"""Independent safety check of a finished plan.

Works only from the problem and the timed waypoints. It uses none of the solver's geometry, so a mistake in the
solver cannot hide itself here. Distances are exact for straight, constant-speed pieces.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from itertools import combinations, pairwise

import numpy as np
import shapely

from app.swarm.model import Drone, Plan, Problem

TOL_M = 1e-3
SHIFTS = 9  # relative timing errors tested between -buffer and +buffer


@dataclass
class Report:
    ok: bool = True
    problems: list[str] = field(default_factory=list)
    conflicts: int = 0  # pairs of drones that come too close at some time
    min_separation_m: float | None = None  # sideways, while closer in height than the vertical limit
    lanes_covered: int = 0
    energy_wh: dict[str, float] = field(default_factory=dict)

    def fail(self, text: str) -> None:
        self.ok = False
        self.problems.append(text)

    def as_dict(self) -> dict:
        return asdict(self)


def energy_wh(path: list, d: Drone) -> float:
    """Cruise power while flying sideways, hover power while climbing or waiting in the air, driving power on the
    ground, and nothing while stopped on the ground."""
    joules = 0.0
    for a, b in pairwise(path):
        if a[1:3] != b[1:3]:
            joules += (b[0] - a[0]) * (d.cruise_w if max(a[3], b[3]) > 0 else d.drive_w)
        elif max(a[3], b[3]) > 0:
            joules += (b[0] - a[0]) * d.hover_w
    return joules / 3600


def _at(path: list, times: list[float], t: float) -> tuple[float, float, float]:
    if t <= times[0]:
        return path[0][1:]
    if t >= times[-1]:
        return path[-1][1:]
    i = bisect_right(times, t) - 1
    a, b = path[i], path[i + 1]
    u = (t - a[0]) / (b[0] - a[0])
    return tuple(p + u * (q - p) for p, q in zip(a[1:], b[1:], strict=True))


def closest(one: list, two: list, sep_v: float, shift: float = 0.0) -> float:
    """Smallest sideways distance while the height difference is below sep_v; `two` runs `shift` seconds late."""
    t1, t2 = [w[0] for w in one], [w[0] for w in two]
    marks = sorted({0.0, *t1, *(max(0.0, t + shift) for t in t2)})
    best = math.inf
    for lo, hi in [*pairwise(marks), (marks[-1], marks[-1])]:
        ra, rb = (tuple(p - q for p, q in zip(_at(one, t1, t), _at(two, t2, t - shift), strict=True)) for t in (lo, hi))
        u0, u1 = 0.0, 1.0  # part of this piece in which the heights are too close
        dz = rb[2] - ra[2]
        limit = sep_v - TOL_M
        if abs(dz) < 1e-12:
            if abs(ra[2]) >= limit:
                continue
        else:
            c0, c1 = sorted(((-limit - ra[2]) / dz, (limit - ra[2]) / dz))
            u0, u1 = max(u0, c0), min(u1, c1)
            if u0 >= u1:
                continue
        dx, dy = rb[0] - ra[0], rb[1] - ra[1]
        sq = dx * dx + dy * dy
        u = u0 if sq < 1e-18 else min(u1, max(u0, -(ra[0] * dx + ra[1] * dy) / sq))
        best = min(best, math.hypot(ra[0] + u * dx, ra[1] + u * dy))
    return best


def _boxes(path: list) -> tuple[np.ndarray, np.ndarray]:
    """Smallest and largest (time, x, y, height) of every straight piece, including standing at the end for good."""
    w = np.array([*path, (math.inf, *path[-1][1:])])
    return np.minimum(w[:-1], w[1:]), np.maximum(w[:-1], w[1:])


def _far_apart(one: tuple, two: tuple, side: float, up: float, late: float) -> bool:
    room = np.array([late, side, side, up])
    (lo1, hi1), (lo2, hi2) = one, two
    return not np.all((lo1[:, None] <= hi2[None] + room) & (lo2[None] <= hi1[:, None] + room), axis=2).any()


def validate(p: Problem, plan: Plan) -> Report:
    rep = Report()
    if plan.status == "failed":
        rep.fail(f"no plan: {plan.reason}")
        return rep
    drones = {d.id: d for d in p.drones}
    if set(plan.paths) != set(drones):
        rep.fail("the plan does not contain exactly the problem's drones")
        return rep
    for name, path in plan.paths.items():
        if not path or not all(math.isfinite(x) for w in path for x in w):
            rep.fail(f"{name}: empty path or a value that is not a number")
            return rep
    for name, path in plan.paths.items():
        _check_path(p, drones[name], path, rep)
    _check_lanes(p, plan, rep)

    shifts = {0.0} | {p.buffer_s * (2 * i / (SHIFTS - 1) - 1) for i in range(SHIFTS)}
    nominal = math.inf
    boxes = {name: _boxes(path) for name, path in plan.paths.items()}
    for a, b in combinations(plan.paths, 2):
        # nothing to measure when every piece of one path is farther from the other than the closest pair so far
        if _far_apart(boxes[a], boxes[b], max(nominal, p.sep_h_m), p.sep_v_m, p.buffer_s):
            continue
        gap = closest(plan.paths[a], plan.paths[b], p.sep_v_m)
        nominal = min(nominal, gap)
        if gap < p.sep_h_m - TOL_M:
            rep.conflicts += 1
            rep.fail(f"{a} and {b} come within {gap:.1f} m")
            continue
        worst = min(closest(plan.paths[a], plan.paths[b], p.sep_v_m, s) for s in shifts)
        if worst < p.sep_h_m - TOL_M:
            rep.conflicts += 1
            rep.fail(f"{a} and {b} come within {worst:.1f} m if their timing drifts by up to {p.buffer_s} s")
    rep.min_separation_m = nominal if math.isfinite(nominal) else None
    return rep


def _check_path(p: Problem, d: Drone, path: list, rep: Report) -> None:
    if path[0][0] != 0 or math.dist(path[0][1:], d.start) > TOL_M:
        rep.fail(f"{d.id}: does not begin at its start point at time zero")
    if math.dist(path[-1][1:], d.end) > TOL_M:
        rep.fail(f"{d.id}: does not finish at its end point")
    shapes = [(o, shapely.from_wkt(o.wkt)) for o in p.obstacles]
    pads = {d.start[:2], d.end[:2]}
    roads = shapely.from_wkt(p.roads_wkt).buffer(TOL_M) if p.roads_wkt and d.drive_mps else None
    for a, b in pairwise(path):
        dt = b[0] - a[0]
        flat, up = math.dist(a[1:3], b[1:3]), abs(b[3] - a[3])
        when = f"{d.id} at {a[0]:.1f} s"
        if dt <= 0:
            rep.fail(f"{when}: time does not move forward")
            continue
        driving = a[3] == b[3] == 0 and flat > 0
        # speed through the air = speed over the ground minus the wind
        air = math.hypot((b[1] - a[1]) / dt - p.wind_mps[0], (b[2] - a[2]) / dt - p.wind_mps[1])
        limit = max(d.cruise_mps, d.survey_mps)
        fast = flat / dt > d.drive_mps * (1 + 1e-6) if driving else flat > 0 and air > limit * (1 + 1e-6)
        if fast or up / dt > d.climb_mps * (1 + 1e-6):
            rep.fail(f"{when}: faster than the aircraft can fly")
        low = min(a[3], b[3])
        line = shapely.LineString([a[1:3], b[1:3]]) if flat > 0 else shapely.Point(a[1:3])
        if roads is not None:
            if low < p.levels_m[0] - TOL_M and (not roads.covers(line) or (flat > TOL_M and not driving)):
                rep.fail(f"{when}: on the ground away from a road, or flying below the lowest flight level")
        elif low < p.levels_m[0] - TOL_M and (flat > TOL_M or a[1:3] not in pads):
            rep.fail(f"{when}: below the lowest flight level away from its own pad")
        for w in (a, b):
            if not (0 <= w[1] <= p.cols * p.cell_m and 0 <= w[2] <= p.rows * p.cell_m and w[3] <= p.levels_m[-1]):
                rep.fail(f"{when}: outside the planning area")
                break
        for o, shape in shapes:
            if (
                max(a[3], b[3]) >= o.base_m
                and (o.top_m is None or low < o.top_m + p.clearance_v_m - TOL_M)
                and (shape.distance(line) < p.clearance_m - TOL_M or shape.intersects(line))
            ):
                rep.fail(f"{when}: too close to {o.name}")
    used = energy_wh(path, d)
    rep.energy_wh[d.id] = round(used, 4)
    if used > d.usable_wh + 1e-6:
        rep.fail(f"{d.id}: uses {used:.1f} Wh but only {d.usable_wh:.1f} Wh is available above the reserve")


def _check_lanes(p: Problem, plan: Plan, rep: Report) -> None:
    """A lane counts only when one drone flies it end to end, in one piece, at survey speed."""
    drones = {d.id: d for d in p.drones}

    def airspeed(a: tuple, b: tuple) -> float:
        dt = b[0] - a[0]
        return math.hypot((b[1] - a[1]) / dt - p.wind_mps[0], (b[2] - a[2]) / dt - p.wind_mps[1])

    for lane in p.lanes:
        length = math.dist(lane.a, lane.b)
        flown = False
        for name, path in plan.paths.items():
            for a, b in pairwise(path):
                gone = math.dist(a[1:], b[1:])
                if gone < length - TOL_M or airspeed(a, b) > drones[name].survey_mps * (1 + 1e-6):
                    continue
                # both lane ends must lie on this straight piece
                if all(abs(math.dist(a[1:], q) + math.dist(q, b[1:]) - gone) < TOL_M * TOL_M for q in (lane.a, lane.b)):
                    flown = True
        if flown:
            rep.lanes_covered += 1
        elif lane.id not in plan.unassigned:
            rep.fail(f"lane {lane.id} is not flown and not reported as unflown")
