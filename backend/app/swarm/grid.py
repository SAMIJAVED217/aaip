"""3D grid graph: static obstacles, neighbours and shortest static travel times."""

from __future__ import annotations

import math

import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from app.swarm.model import Drone, Problem, Vec, ground_speed

STEPS = [(1, 0), (0, 1), (1, 1), (1, -1)]  # the other four directions are the reverse of these


class Grid:
    """Vertices are cell centres on each flight level, plus one ground vertex per launch/landing pad.

    With roads, the ground is a layer of its own: vehicles drive on it and may take off from any open cell.
    Travel times depend on direction because of the wind."""

    def __init__(self, p: Problem):
        self.p = p
        c, w, h = p.cell_m, p.cols, p.rows
        xs, ys = np.meshgrid((np.arange(w) + 0.5) * c, (np.arange(h) + 0.5) * c)
        flat = np.column_stack([xs.ravel(), ys.ravel()])
        self.layer = w * h
        self._shapes = {z: self._closed(z) for z in [0.0, *p.levels_m]}
        self.layers = [0.0, *p.levels_m] if p.roads_wkt else list(p.levels_m)
        roads = shapely.from_wkt(p.roads_wkt) if p.roads_wkt else None
        if roads is not None:
            roads = roads.buffer(1e-9)
            shapely.prepare(roads)
        pos, src, dst = [], [], []
        ix = np.arange(self.layer).reshape(h, w)
        for li, z in enumerate(self.layers):
            shape = self._shapes[z]
            pos.append(np.column_stack([flat, np.full(self.layer, z)]))
            for dx, dy in STEPS:
                y0, y1 = max(0, -dy), h - max(0, dy)
                a = ix[y0:y1, : w - dx].ravel()
                b = ix[y0 + dy : y1 + dy, dx:].ravel()
                lines = shapely.linestrings(np.stack([flat[a], flat[b]], axis=1))
                ok = ~shapely.intersects(shape, lines)
                if z == 0.0:
                    ok &= shapely.covers(roads, lines)
                src.append(a[ok] + li * self.layer)
                dst.append(b[ok] + li * self.layer)
            if li + 1 < len(self.layers):
                spots = shapely.points(flat)
                ok = ~shapely.intersects(shape, spots) & ~shapely.intersects(self._shapes[self.layers[li + 1]], spots)
                if z == 0.0:
                    ok &= shapely.covers(roads, spots)
                a = np.arange(self.layer)[ok]
                src.append(a + li * self.layer)
                dst.append(a + (li + 1) * self.layer)
        self.pos: list[Vec] = [tuple(map(float, v)) for v in np.concatenate(pos)]
        pads = sorted({q for d in p.drones for q in (d.start, d.end) if q[2] == 0.0})
        self.pads: dict[Vec, int] = {}
        extra: list[tuple[int, int]] = []
        for q in pads:
            above = self.vertex((q[0], q[1], p.levels_m[0]))
            if self.closed_at(q):
                raise ValueError(f"{p.name}: pad at {q} is inside a closed area")
            if roads is not None:
                if not shapely.covers(roads, shapely.Point(q[:2])):
                    raise ValueError(f"{p.name}: parking place {q} is not on drivable ground")
                self.pads[q] = self.vertex(q)
                continue
            if self.closed_at((q[0], q[1], p.levels_m[0])):
                raise ValueError(f"{p.name}: the air above the pad at {q} is closed")
            self.pads[q] = len(self.pos)
            extra.append((len(self.pos), above))
            self.pos.append(q)
        s = np.concatenate([*src, np.array([a for a, _ in extra], int)])
        t = np.concatenate([*dst, np.array([b for _, b in extra], int)])
        self.n = len(self.pos)
        self._s, self._t = np.concatenate([s, t]), np.concatenate([t, s])
        self._edges: dict = {}
        self._to: dict = {}
        self._from: dict = {}
        self._costs: dict = {}

    def _closed(self, z: float):
        p = self.p
        g = [
            shapely.from_wkt(o.wkt).buffer(p.clearance_m, join_style="mitre")
            for o in p.obstacles
            if z >= o.base_m and (o.top_m is None or z < o.top_m + p.clearance_v_m)
        ]
        shape = shapely.union_all(g) if g else shapely.Polygon()
        shapely.prepare(shape)
        return shape

    def closed_at(self, q: Vec) -> bool:
        return bool(shapely.intersects(self._shapes[q[2]], shapely.Point(q[:2])))

    def line_free(self, a: Vec, b: Vec) -> bool:
        return not shapely.intersects(self._shapes[a[2]], shapely.LineString([a[:2], b[:2]]))

    def vertex(self, q: Vec) -> int:
        """The vertex at exactly this position; anything off the grid is an input error."""
        if q[2] == 0.0 and q in getattr(self, "pads", {}):
            return self.pads[q]
        c = self.p.cell_m
        x, y = q[0] / c - 0.5, q[1] / c - 0.5
        i, j = round(x), round(y)
        if q[2] not in self.layers or max(abs(x - i), abs(y - j)) > 1e-6:
            raise ValueError(f"{self.p.name}: point {q} is not on the planning grid")
        if not (0 <= i < self.p.cols and 0 <= j < self.p.rows):
            raise ValueError(f"{self.p.name}: point {q} is outside the planning area")
        return self.layers.index(q[2]) * self.layer + j * self.p.cols + i

    def _times(self, d: Drone) -> np.ndarray:
        """Travel time of every directed edge; infinite where this vehicle cannot go."""
        xyz = np.array(self.pos)
        delta = xyz[self._t] - xyz[self._s]
        flat = np.hypot(delta[:, 0], delta[:, 1])
        n = np.where(flat > 0, flat, 1)
        wx, wy = self.p.wind_mps
        along = (wx * delta[:, 0] + wy * delta[:, 1]) / n
        cross = (wy * delta[:, 0] - wx * delta[:, 1]) / n
        speed = along + np.sqrt(d.cruise_mps**2 - cross**2)
        ground = (flat > 0) & (xyz[self._s][:, 2] == 0.0)
        with np.errstate(divide="ignore"):
            t = np.where(ground, flat / d.drive_mps if d.drive_mps else np.inf, flat / speed)
        t = t + np.abs(delta[:, 2]) / d.climb_mps
        step = self.p.clock_s
        return np.ceil(t / step - 1e-6) * step if step else t

    def _of(self, d: Drone) -> tuple:
        key = (d.cruise_mps, d.climb_mps, d.drive_mps)
        if key not in self._edges:
            t = self._times(d)
            ok = np.isfinite(t)
            graph = csr_matrix((t[ok], (self._s[ok], self._t[ok])), shape=(self.n, self.n))
            near: list[list[tuple[int, float]]] = [[] for _ in range(self.n)]
            for a, b, s in zip(self._s[ok].tolist(), self._t[ok].tolist(), t[ok].tolist(), strict=True):
                near[a].append((b, s))
            self._edges[key] = graph, graph.T.tocsr(), near
        return key, *self._edges[key]

    def moves(self, d: Drone) -> list[list[tuple[int, float]]]:
        """For every vertex, the neighbours this vehicle can go to and the time each move takes."""
        return self._of(d)[3]

    def costs(self, d: Drone, weight: float) -> tuple:
        """Moves with their cost (time and energy, each relative to the most expensive move): neighbour lists, the
        same as edge arrays (from, to, cost), and the cost of a second and of a joule."""
        key = (d.cruise_mps, d.climb_mps, d.drive_mps, d.cruise_w, d.hover_w, d.drive_w, weight)
        if key not in self._costs:
            t = self._times(d)
            ok = np.isfinite(t)
            s, e, t = self._s[ok], self._t[ok], t[ok]
            z = np.array(self.pos)[:, 2]
            joules = t * np.where(z[s] != z[e], d.hover_w, np.where(z[s] == 0.0, d.drive_w, d.cruise_w))
            per_s, per_j = (1 - weight) / float(t.max()), weight / float(joules.max())
            # a hair of time cost keeps "energy only" from accepting endless waits as equally good
            per_s = max(per_s, 1e-6 / float(t.max()))
            cost = per_s * t + per_j * joules
            near: list[list[tuple[int, float, float]]] = [[] for _ in range(self.n)]
            for a, b, dur, c in zip(s.tolist(), e.tolist(), t.tolist(), cost.tolist(), strict=True):
                near[a].append((b, dur, c))
            self._costs[key] = near, (s, e, cost), per_s, per_j
        return self._costs[key]

    def times_to(self, target: int, d: Drone) -> list[float]:
        """Shortest static travel time from every vertex to target; an exact lower bound for the search."""
        key, _, back, _ = self._of(d)
        if (key, target) not in self._to:
            self._to[key, target] = dijkstra(back, indices=target).tolist()
        return self._to[key, target]

    def times_from(self, source: int, d: Drone) -> list[float]:
        key, graph, _, _ = self._of(d)
        if (key, source) not in self._from:
            self._from[key, source] = dijkstra(graph, indices=source).tolist()
        return self._from[key, source]

    def lane_s(self, a: int, b: int, d: Drone) -> float:
        """Time to fly the straight survey pass a -> b."""
        p, q = self.pos[a], self.pos[b]
        return math.dist(p, q) / ground_speed(d.survey_mps, q[0] - p[0], q[1] - p[1], self.p.wind_mps)
