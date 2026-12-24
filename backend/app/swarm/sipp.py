"""Stage 2: time one drone's 3D path around paths that are already reserved.

Time is continuous. Every reserved path is a list of straight, constant-speed pieces. For a waiting drone the
unsafe times form intervals; for a move, the unsafe DEPARTURE times against one piece also form a single
interval, because the set (time into the move, clock time) in which the two are too close is convex.

The search method follows Phillips and Likhachev (2011). Prioritised SIPP for 3D multi-robot graphs, private
parking nodes and energy-aware planning follow Araki et al. (ICRA 2017); here energy is saved by moving waits
out of the air and onto the launch pad, without finishing later.

The round separation zone is replaced by a slightly larger 12-sided one, so results err on the safe side.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np

from app.swarm.grid import Grid
from app.swarm.model import Drone, Problem, Vec

FOREVER = 1e7
EPS = 1e-6
_ANGLES = np.arange(12) * math.pi / 6
PLANES = np.vstack([np.column_stack([np.cos(_ANGLES), np.sin(_ANGLES), np.zeros(12)]), [[0, 0, 1.0], [0, 0, -1.0]]])

Path = list[tuple[float, float, float, float]]


def merge(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


class Reservations:
    """Space-time taken by drones that are already planned. Fixed while one drone is being planned."""

    def __init__(self, p: Problem, paths: list[Path] = ()):
        self.p = p
        s, e, a, v = [], [], [], []
        for path in paths:
            ends = [*path[1:], (FOREVER, *path[-1][1:])]
            for w, x in zip(path, ends, strict=True):
                if x[0] - w[0] > 1e-9:
                    s.append(w[0])
                    e.append(x[0])
                    a.append(w[1:])
                    v.append([(q - r) / (x[0] - w[0]) for q, r in zip(x[1:], w[1:], strict=True)])
        b = p.buffer_s
        self.s, self.e = np.array(s) - b, np.array(e) + b
        self.a, self.v = np.array(a).reshape(-1, 3), np.array(v).reshape(-1, 3)
        base = np.array([p.sep_h_m] * 12 + [p.sep_v_m] * 2)
        self.r = base + b * np.abs(self.v @ PLANES.T) - EPS
        # position = a + v * (clock - start); store it as a0 + v * clock
        self.a0 = self.a - self.v * np.array(s).reshape(-1, 1)
        p0, p1 = (self.a0 + self.v * t.reshape(-1, 1) for t in (self.s, self.e))
        pad = np.array([p.sep_h_m * 1.04, p.sep_h_m * 1.04, p.sep_v_m]) + b * np.abs(self.v)
        self.lo, self.hi = np.minimum(p0, p1) - pad, np.maximum(p0, p1) + pad
        self._x0, self._x1 = self.lo[:, 0].copy(), self.hi[:, 0].copy()  # side by side in memory: quick first test
        self._safe: dict[int, list[tuple[float, float]]] = {}
        self._moves: dict[tuple, list[tuple[float, float]]] = {}

    def _close(self, a: Vec, b: Vec) -> np.ndarray:
        ids = np.flatnonzero((self._x0 <= max(a[0], b[0])) & (self._x1 >= min(a[0], b[0])))
        lo, hi = np.minimum(a, b), np.maximum(a, b)
        return ids[((self.lo[ids] <= hi) & (self.hi[ids] >= lo)).all(axis=1)]

    def safe(self, key: int, q: Vec) -> list[tuple[float, float]]:
        """Times when a drone may hover at q."""
        if key in self._safe:
            return self._safe[key]
        out, t = [], 0.0
        for a, b in merge([(a, b) for a, b, _ in self.unsafe_stays(q)]):
            if a > t:
                out.append((t, a))
            t = max(t, b)
        if t < FOREVER:
            out.append((t, math.inf))
        self._safe[key] = out
        return out

    def unsafe_stays(self, q: Vec) -> list[tuple[float, float, int]]:
        """Times when hovering at q is too close to a reserved piece: (from, until, number of the piece)."""
        ids = self._close(q, q) if len(self.s) else ()
        if len(ids):
            c = (np.array(q) - self.a0[ids]) @ PLANES.T
            m = -(self.v[ids] @ PLANES.T)
            room = self.r[ids] - c
            flat = np.abs(m) < 1e-12
            with np.errstate(divide="ignore", invalid="ignore"):
                cut = room / m
            t0 = np.maximum(np.where(~flat & (m < 0), cut, -np.inf).max(axis=1), self.s[ids])
            t1 = np.minimum(np.where(~flat & (m > 0), cut, np.inf).min(axis=1), self.e[ids])
            hit = (t0 <= t1) & ~(flat & (room < 0)).any(axis=1)
            times = zip(t0[hit].tolist(), t1[hit].tolist(), ids[hit].tolist(), strict=True)
            return [(a - EPS, b + EPS, k) for a, b, k in times]
        return []

    def unsafe_departures(self, a: Vec, b: Vec, dur: float) -> list[tuple[float, float]]:
        """Departure times at which flying a -> b in `dur` seconds would come too close to a reserved path."""
        key = (a, b, dur)
        if key in self._moves:
            return self._moves[key]
        self._moves[key] = out = merge([(lo, hi) for lo, hi, _ in self.unsafe_leaves(a, b, dur)])
        return out

    def unsafe_leaves(self, a: Vec, b: Vec, dur: float) -> list[tuple[float, float, int]]:
        """The same for each reserved piece by itself: (from, until, number of the piece)."""
        out = []
        if len(self.s):
            ids = self._close(a, b)
            if len(ids):
                start = np.array(a)
                c = (start - self.a0[ids]) @ PLANES.T - self.r[ids]
                mf = PLANES @ ((np.array(b) - start) / dur)
                mt = -(self.v[ids] @ PLANES.T)
                for i, k in enumerate(ids):
                    span = _project(c[i].tolist(), mf.tolist(), mt[i].tolist(), dur, float(self.s[k]), float(self.e[k]))
                    if span:
                        out.append((span[0] - EPS, span[1] + EPS, int(k)))
        return out

    def depart(self, a: Vec, b: Vec, dur: float, t: float) -> float:
        """Earliest safe departure at or after t."""
        for lo, hi in self.unsafe_departures(a, b, dur):
            if lo < t < hi:
                t = hi
        return t

    def depart_latest(self, a: Vec, b: Vec, dur: float, t: float) -> float:
        """Latest safe departure at or before t."""
        for lo, hi in reversed(self.unsafe_departures(a, b, dur)):
            if lo < t < hi:
                t = lo
        return t


def _project(c: list, mf: list, mt: list, dur: float, s: float, e: float) -> tuple[float, float] | None:
    """Clip the box [0, dur] x [s, e] by c + mf*f + mt*t <= 0 and return the range of departure time t - f."""
    poly = [(0.0, s), (dur, s), (dur, e), (0.0, e)]
    for ck, fk, tk in zip(c, mf, mt, strict=True):
        vals = [ck + fk * f + tk * t for f, t in poly]
        if max(vals) <= 0:
            continue
        if min(vals) > 0:
            return None
        cut = []
        for i, (p, vp) in enumerate(zip(poly, vals, strict=True)):
            q, vq = poly[i - 1], vals[i - 1]
            if (vp <= 0) != (vq <= 0):
                u = vq / (vq - vp)
                cut.append((q[0] + u * (p[0] - q[0]), q[1] + u * (p[1] - q[1])))
            if vp <= 0:
                cut.append(p)
        poly = cut
    dep = [t - f for f, t in poly]
    return min(dep), max(dep)


@dataclass
class Search:
    path: Path | None
    reason: str | None = None
    expanded: int = 0
    finish_s: float = math.inf
    services: list[tuple[str, float, float]] = field(default_factory=list)
    moves: list = field(default_factory=list)  # (from, to, departure, duration) between places


def search(
    grid: Grid,
    d: Drone,
    legs: list[tuple[str, int, int]],
    res: Reservations,
    max_expanded: int = 200_000,
    step_s: float | None = None,
    seen: list | None = None,
) -> Search:
    """Earliest finish for start -> each lane in order -> end point, waiting where needed.

    step_s None: SIPP, one state per (stage, vertex, safe interval).
    step_s set: ordinary space-time A* with clock steps, kept as a comparison method.
    seen: receives (vertex, time) for every state the search opens, for display.
    """
    start, goal = grid.vertex(d.start), grid.vertex(d.end)
    stages = len(legs)
    serve = [grid.lane_s(a, b, d) for _, a, b in legs]
    near = grid.moves(d)
    to_go = [grid.times_to(v, d) for v in [*(leg[1] for leg in legs), goal]]
    tail = [0.0] * (stages + 1)
    for k in range(stages - 1, -1, -1):
        tail[k] = serve[k] + to_go[k + 1][legs[k][2]] + tail[k + 1]
    if not math.isfinite(to_go[0][start] + tail[0]):
        return Search(None, "no route exists even without other drones")
    first = res.safe(start, grid.pos[start])
    if not first or first[0][0] > 0:
        return Search(None, "start point is not free at time zero")

    # state: (stage, vertex, slot); slot = safe-interval index for SIPP, clock step for A*
    root = (0, start, 0)
    best: dict[tuple, float] = {root: 0.0}
    parent: dict[tuple, tuple] = {root: (None, 0.0, 0.0)}  # state -> (previous, departure, flight time)
    heap = [(to_go[0][start] + tail[0], 0.0, 0, root)]
    closed: set[tuple] = set()
    count = expanded = 0
    while heap:
        _, minus_t, _, state = heapq.heappop(heap)
        if state in closed:
            continue
        closed.add(state)
        t, (k, v, slot) = -minus_t, state
        spans = res.safe(v, grid.pos[v])
        until = spans[slot][1] if step_s is None else next(b for a, b in spans if a <= t <= b)
        if k == stages and v == goal and until == math.inf:
            return _trace(grid, legs, parent, state, expanded, res if step_s is None else None)
        expanded += 1
        if seen is not None:
            seen.append((v, t))
        if expanded > max_expanded:
            return Search(None, "search limit reached", expanded)
        moves = [(k, w, dur) for w, dur in near[v]]
        if k < stages and v == legs[k][1]:
            moves.append((k + 1, legs[k][2], serve[k]))
        found = []
        for k2, w, dur in moves:
            if not math.isfinite(to_go[k2][w]):
                continue
            p, q = grid.pos[v], grid.pos[w]
            for i, (a, b) in enumerate(res.safe(w, q)):
                if step_s is None:
                    if a - dur > until:
                        break
                    if b < t + dur:
                        continue
                    go = res.depart(p, q, dur, max(t, a - dur))
                    if go <= until and go + dur <= b:
                        found.append(((k2, w, i), go, dur, max(go + dur, a)))
                else:
                    slot2 = math.ceil((t + dur) / step_s - 1e-9)
                    if a <= t + dur and slot2 * step_s <= b and res.depart(p, q, dur, t) == t:
                        found.append(((k2, w, slot2), t, dur, slot2 * step_s))
        if step_s is not None and t + step_s <= until:
            found.append(((k, v, slot + 1), t, step_s, t + step_s))
        for nxt, go, dur, arrive in found:
            if arrive < best.get(nxt, math.inf) - 1e-9 and nxt not in closed:
                best[nxt] = arrive
                parent[nxt] = (state, go, dur)
                count += 1
                heapq.heappush(heap, (arrive + to_go[nxt[0]][nxt[1]] + tail[nxt[0]], -arrive, count, nxt))
    return Search(None, "no conflict-free path in this order", expanded)


def _trace(grid: Grid, legs: list, parent: dict, state: tuple, expanded: int, res: Reservations | None) -> Search:
    chain = []
    while state is not None:
        prev, go, dur = parent[state]
        chain.append((prev, go, dur, state))
        state = prev
    return finish(grid, legs, chain, expanded, res)


def finish(grid: Grid, legs: list, chain: list, expanded: int, res: Reservations | None) -> Search:
    """Turn a chain of (previous state, departure, flight time, state), last move first, into timed waypoints."""
    if res is not None:
        # Keep the finish time but leave every earlier point as late as is safe, so that waiting happens
        # on the pad instead of in the air. Each stay remains inside the safe interval the search used.
        later = chain[0][1]
        for i in range(1, len(chain) - 1):
            prev, go, dur, st = chain[i]
            until = res.safe(prev[1], grid.pos[prev[1]])[prev[2]][1]
            late = res.depart_latest(grid.pos[prev[1]], grid.pos[st[1]], dur, min(later - dur, until))
            later = max(go, late)  # rounding at the edge of a window must never pull it before the proven time
            chain[i] = (prev, later, dur, st)
    moves = [(prev[1], st[1], go, dur) for prev, go, dur, st in chain[-2::-1]]
    pts: Path = [(0.0, *grid.pos[chain[-1][3][1]])]
    services = []
    for prev, go, dur, st in chain[-2::-1]:
        if prev[:2] == st[:2]:
            continue  # clock step of a waiting drone
        if go > pts[-1][0] + 1e-9:
            pts.append((go, *grid.pos[prev[1]]))
        pts.append((go + dur, *grid.pos[st[1]]))
        if st[0] != prev[0]:
            services.append((legs[prev[0]][0], go, go + dur))
    return Search(_simplify(pts), None, expanded, pts[-1][0], services, moves)


def _simplify(pts: Path) -> Path:
    """Join neighbouring pieces that have the same velocity."""
    out = [pts[0]]
    for i in range(1, len(pts)):
        if i < len(pts) - 1:
            a, b, c = np.array(out[-1]), np.array(pts[i]), np.array(pts[i + 1])
            if b[0] - a[0] > 1e-9 and c[0] - b[0] > 1e-9:
                va, vb = (b[1:] - a[1:]) / (b[0] - a[0]), (c[1:] - b[1:]) / (c[0] - b[0])
                if np.abs(va - vb).max() < 1e-7:
                    continue
        out.append(pts[i])
    return out
