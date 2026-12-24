"""SIPP for vehicles that fly and drive, balancing time and energy (after Araki et al., ICRA 2017).

Move cost = weight * energy / largest move energy + (1 - weight) * time / longest move time.

SIPP normally keeps only the earliest arrival per safe interval. With energy in the cost a later, cheaper arrival can
be better. The paper keeps the earliest and the cheapest arrival. Here every arrival is kept unless another one that
waits for it would be at least as cheap. Leaving a place later than necessary is not searched, as in the paper, so
the result is not guaranteed to be the cheapest possible.
"""

from __future__ import annotations

import heapq
import math

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from app.swarm.grid import Grid
from app.swarm.model import Drone
from app.swarm.sipp import Reservations, Search, finish


def occupied(grid: Grid, a: int, b: int) -> tuple[int, ...]:
    """Places a move takes while it lasts: both ends, and for a diagonal the two cells it cuts between."""
    (x0, y0, z0), (x1, y1, z1) = grid.pos[a], grid.pos[b]
    if a == b:
        return (a,)
    if z0 == z1 and x0 != x1 and y0 != y1:
        return a, b, grid.vertex((x0, y1, z0)), grid.vertex((x1, y0, z0))
    return a, b


class Places:
    """The rule of the all-at-once ILP, for SIPP: each place holds one vehicle per clock step.

    Stricter than measuring distances (`Reservations`), because cars cannot follow each other closely. Used where
    both planners must obey the same rule. Same methods as `Reservations`.
    """

    def __init__(self, grid: Grid, trips: list[list[tuple]] = ()):
        self.grid, self.step = grid, grid.p.clock_s
        if not self.step:
            raise ValueError("the one-vehicle-per-place rule needs a clock step")
        self.busy: dict[int, set[int]] = {}
        self.taken_from: dict[int, int] = {}  # a finished vehicle keeps its place
        for moves in trips:
            at = 0
            for a, b, go, dur in moves:
                s, e = self._tick(go), self._tick(go + dur)
                self.busy.setdefault(a, set()).update(range(at, s))
                for v in occupied(grid, a, b):
                    self.busy.setdefault(v, set()).update(range(s, e))
                at = e
            if moves:
                self.taken_from[moves[-1][1]] = at

    def _tick(self, t: float) -> int:
        return round(t / self.step)

    def _free(self, v: int, s: int, e: int) -> bool:
        busy = self.busy.get(v, ())
        return e <= self.taken_from.get(v, e) and not any(k in busy for k in range(s, e))

    def safe(self, v: int, _pos: tuple) -> list[tuple[float, float]]:
        out, at = [], 0
        for k in sorted(self.busy.get(v, ())):
            if k > at:
                out.append((at * self.step, k * self.step))
            at = k + 1
        end = self.taken_from.get(v)
        if end is None:
            out.append((at * self.step, math.inf))
        elif end > at:
            out.append((at * self.step, end * self.step))
        return out

    def _window(self, a: tuple, b: tuple, dur: float, t: float, way: int) -> float:
        places = occupied(self.grid, self.grid.vertex(a), self.grid.vertex(b))
        k, n = (math.ceil if way > 0 else math.floor)(t / self.step - way * 1e-6), self._tick(dur)
        last = max([max(self.busy.get(v, {0}), default=0) for v in places]) + 1
        while 0 <= k and not all(self._free(v, k, k + n) for v in places):
            if way > 0 and k > last:
                return math.inf  # someone has parked there for good
            k += way
        return k * self.step if k >= 0 else -math.inf

    def depart(self, a: tuple, b: tuple, dur: float, t: float) -> float:
        return self._window(a, b, dur, t, 1)

    def depart_latest(self, a: tuple, b: tuple, dur: float, t: float) -> float:
        return self._window(a, b, dur, t, -1)


def plan_cost(grid: Grid, d: Drone, finish_s: float, energy_wh: float, weight: float) -> float:
    """Cost of a finished trip. The cost of a move is linear in its time and energy, so totals are enough."""
    _, _, per_s, per_j = grid.costs(d, weight)
    return per_j * energy_wh * 3600 + per_s * finish_s


def search_flycar(
    grid: Grid,
    d: Drone,
    res: Reservations | Places,
    weight: float,
    max_expanded: int = 200_000,
    seen: list | None = None,
) -> Search:
    start, goal = grid.vertex(d.start), grid.vertex(d.end)
    if not res.safe(start, grid.pos[start]) or res.safe(start, grid.pos[start])[0][0] > 0:
        return Search(None, "start point is not free at time zero")
    parked = set(grid.pads.values()) - {start, goal}  # other vehicles' parking places are never crossed
    pos = grid.pos

    near, (src, dst, cost), per_s, per_j = grid.costs(d, weight)
    closed = np.zeros(grid.n, bool)
    closed[list(parked)] = True
    ok = ~closed[dst]
    graph = csr_matrix((cost[ok], (src[ok], dst[ok])), shape=(grid.n, grid.n))
    to_go = np.asarray(dijkstra(graph, indices=goal)).tolist()
    if not math.isfinite(to_go[start]):
        return Search(None, "no route exists even without other vehicles")

    def waiting(v: int) -> float:
        """Cost of one second standing still: parked or stopped on the ground uses no motor power."""
        return per_s + (0.0 if pos[v][2] == 0.0 else per_j * d.hover_w)

    # label: (cost, time, state, previous label, departure, move time)
    labels: list[tuple] = [(0.0, 0.0, (0, start, 0), None, 0.0, 0.0)]
    kept: dict[tuple, list[tuple[float, float]]] = {(0, start, 0): [(0.0, 0.0)]}
    heap = [(to_go[start], 0.0, 0)]
    expanded = 0
    while heap:
        _, _, i = heapq.heappop(heap)
        cost, t, state, _, _, _ = labels[i]
        if (cost, t) not in kept[state]:
            continue  # a better arrival replaced this one
        v = state[1]
        until = res.safe(v, pos[v])[state[2]][1]
        if v == goal and until == math.inf:
            chain = []
            while i is not None:
                _, _, st, prev, go, dur = labels[i]
                chain.append((labels[prev][2] if prev is not None else None, go, dur, st))
                i = prev
            return finish(grid, [], chain, expanded, res)
        expanded += 1
        if seen is not None:
            seen.append((v, t))
        if expanded > max_expanded:
            return Search(None, "search limit reached", expanded)
        for w, dur, move in near[v]:
            if w in parked or not math.isfinite(to_go[w]):
                continue
            for k, (a, b) in enumerate(res.safe(w, pos[w])):
                if a - dur > until:
                    break
                if b < t + dur:
                    continue
                go = res.depart(pos[v], pos[w], dur, max(t, a - dur))
                if go > until or go + dur > b:
                    continue
                there = max(go + dur, a)
                total = cost + (go - t) * waiting(v) + move
                st, rate = (0, w, k), waiting(w)
                old = kept.setdefault(st, [])
                if any(t0 <= there + 1e-9 and c0 + rate * max(0.0, there - t0) <= total + 1e-12 for c0, t0 in old):
                    continue
                old[:] = [(c0, t0) for c0, t0 in old if t0 < there or total + rate * (t0 - there) > c0]
                old.append((total, there))
                labels.append((total, there, st, i, go, dur))
                heapq.heappush(heap, (total + to_go[w], -there, len(labels) - 1))
    return Search(None, "no conflict-free path in this order", expanded)
