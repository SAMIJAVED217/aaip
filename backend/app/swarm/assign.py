"""Stage 1: decide which drone surveys which lane (integer linear program), then the order within each share."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from app.swarm.grid import Grid
from app.swarm.model import Drone, Lane

EXACT_ORDER_LANES = 8


class Tours:
    """Static (conflict-free) costs of flying lanes; every lane has two ends and either may come first."""

    def __init__(self, grid: Grid, lanes: list[Lane]):
        self.g = grid
        self.ends = {ln.id: (grid.vertex(ln.a), grid.vertex(ln.b)) for ln in lanes}

    def service_s(self, lane: str, d: Drone) -> float:
        """Average of the two flying directions, which differ when there is wind."""
        a, b = self.ends[lane]
        return (self.g.lane_s(a, b, d) + self.g.lane_s(b, a, d)) / 2

    def reach_s(self, lane: str, d: Drone) -> tuple[float, float]:
        """Shortest times start -> lane and lane -> end point, using the best lane end for each."""
        out, back = self.g.times_from(self.g.vertex(d.start), d), self.g.times_to(self.g.vertex(d.end), d)
        return min(out[v] for v in self.ends[lane]), min(back[v] for v in self.ends[lane])

    def orient(self, order: list[str], d: Drone) -> tuple[float, list[tuple[str, int, int]]]:
        """Best flying direction of each lane for a fixed order. Returns time and (lane, entry, exit)."""
        if not order:
            start = self.g.times_to(self.g.vertex(d.end), d)[self.g.vertex(d.start)]
            return start, []
        from_start = self.g.times_from(self.g.vertex(d.start), d)
        to_end = self.g.times_to(self.g.vertex(d.end), d)
        a, b = self.ends[order[0]]
        best = [(from_start[p] + self.g.lane_s(p, q, d), [(order[0], p, q)]) for p, q in ((a, b), (b, a))]
        for lane in order[1:]:
            a, b = self.ends[lane]
            step = []
            for entry, exit_ in ((a, b), (b, a)):
                near = self.g.times_to(entry, d)
                cost, legs = min(((c + near[ls[-1][2]], ls) for c, ls in best), key=lambda x: x[0])
                step.append((cost + self.g.lane_s(entry, exit_, d), [*legs, (lane, entry, exit_)]))
            best = step
        return min(((c + to_end[ls[-1][2]], ls) for c, ls in best), key=lambda x: x[0])

    def order(self, lanes: list[str], d: Drone) -> tuple[float, list[tuple[str, int, int]]]:
        lanes = sorted(lanes)
        if len(lanes) <= EXACT_ORDER_LANES:
            return self._exact(lanes, d)
        left, seq = set(lanes), []
        here = self.g.times_from(self.g.vertex(d.start), d)
        while left:
            lane = min(sorted(left), key=lambda m: min(here[v] for v in self.ends[m]))
            left.remove(lane)
            seq.append(lane)
            near, far = sorted(self.ends[lane], key=lambda v: here[v])
            here = self.g.times_from(far, d)
        best = self.orient(seq, d)
        improved = True
        while improved:  # 2-opt: reverse a stretch while that shortens the tour
            improved = False
            for i in range(len(seq) - 1):
                for j in range(i + 2, len(seq) + 1):
                    trial = seq[:i] + seq[i:j][::-1] + seq[j:]
                    got = self.orient(trial, d)
                    if got[0] < best[0] - 1e-6:
                        seq, best, improved = trial, got, True
        return best

    def _exact(self, lanes: list[str], d: Drone) -> tuple[float, list[tuple[str, int, int]]]:
        """Held-Karp dynamic program over (visited lanes, last lane, direction)."""
        if not lanes:
            return self.orient([], d)
        n = len(lanes)
        legs = [((m, *self.ends[m]), (m, *self.ends[m][::-1])) for m in lanes]
        serve = [[self.g.lane_s(leg[1], leg[2], d) for leg in pair] for pair in legs]
        to_entry = {leg[1]: self.g.times_to(leg[1], d) for pair in legs for leg in pair}
        start, to_end = self.g.vertex(d.start), self.g.times_to(self.g.vertex(d.end), d)
        table = {(1 << i, i, k): (to_entry[legs[i][k][1]][start] + serve[i][k], None) for i in range(n) for k in (0, 1)}
        for mask in range(1, 1 << n):
            for i in range(n):
                for k in (0, 1):
                    here = table.get((mask, i, k))
                    if here is None:
                        continue
                    at = legs[i][k][2]
                    for j in range(n):
                        if mask >> j & 1:
                            continue
                        for q in (0, 1):
                            cost = here[0] + to_entry[legs[j][q][1]][at] + serve[j][q]
                            key = (mask | 1 << j, j, q)
                            if key not in table or cost < table[key][0]:
                                table[key] = (cost, (mask, i, k))
        full = (1 << n) - 1
        key = min(
            ((full, i, k) for i in range(n) for k in (0, 1)), key=lambda s: table[s][0] + to_end[legs[s[1]][s[2]][2]]
        )
        total, out = table[key][0] + to_end[legs[key[1]][key[2]][2]], []
        while key is not None:
            out.append(legs[key[1]][key[2]])
            key = table[key][1]
        return total, out[::-1]

    def energy_wh(self, legs: list[tuple[str, int, int]], d: Drone) -> float:
        """Energy of the tour without waiting: horizontal flight at cruise power, climbing at hover power."""
        if not legs:
            return 0.0
        total = 0.0
        stops = [self.g.vertex(d.start), *(v for leg in legs for v in leg[1:]), self.g.vertex(d.end)]
        for a, b in list(pairwise(stops))[::2]:
            t = self.g.times_to(b, d)[a]
            climb = abs(self.g.pos[a][2] - self.g.pos[b][2]) / d.climb_mps  # detours over obstacles add more
            total += climb * d.hover_w + (t - climb) * max(d.cruise_w, d.hover_w)
        total += sum(self.g.lane_s(a, b, d) for _, a, b in legs) * d.cruise_w
        return total / 3600


def ilp(
    tours: Tours, lanes: list[str], drones: list[Drone], cap: list[float], nodes: int = 2000, gap: float = 0.01
) -> tuple:
    """Minimise unflown lanes, then the longest mission, then total flying time.

    Transit inside a share is not known before ordering, so it is ESTIMATED as the trip to the farthest
    lane and back plus one short hop per lane. The caller checks the real tour afterwards.
    Search stops at a fixed amount of work, not a clock time, so the same input always gives the same answer.
    Returns (assignment, unflown lanes, solver info).
    """
    nl, nd = len(lanes), len(drones)
    if not nl:
        return {d.id: [] for d in drones}, [], {"status": "nothing to assign"}
    # variables: x[m,d] | skip[m] | far[d] | longest
    nx = nl * nd
    n = nx + nl + nd + 1
    skip, far, longest = nx, nx + nl, n - 1
    rows, lo, hi = [], [], []

    def add(terms: dict[int, float], low: float, high: float) -> None:
        row = np.zeros(n)
        for i, v in terms.items():
            row[i] += v
        rows.append(row)
        lo.append(low)
        hi.append(high)

    upper = np.ones(n)
    upper[far:] = np.inf
    cost = np.zeros(n)
    scale = 1.0
    for di, d in enumerate(drones):
        load = {far + di: 1.0}
        for mi, m in enumerate(lanes):
            out, back = tours.reach_s(m, d)
            if not math.isfinite(out + back):
                upper[mi * nd + di] = 0
                continue
            hops = [tours.g.times_to(v, d)[w] for o in lanes if o != m for v in tours.ends[m] for w in tours.ends[o]]
            hop = min(hops, default=0.0)
            work = tours.service_s(m, d) + (hop if math.isfinite(hop) else 0.0)
            load[mi * nd + di] = work
            add({far + di: 1.0, mi * nd + di: -(out + back)}, 0, np.inf)
            scale += work + out + back
        add({**load, longest: -1.0}, -np.inf, 0)
        add(load, -np.inf, cap[di] * 3600 / max(d.cruise_w, d.hover_w))
        for i, v in load.items():
            cost[i] += 1e-3 * v
    for mi in range(nl):
        add({**{mi * nd + di: 1.0 for di in range(nd)}, skip + mi: 1.0}, 1, 1)
    cost[longest] = 1.0
    cost[skip : skip + nl] = 10 * scale
    whole = np.zeros(n)
    whole[:far] = 1
    res = milp(
        cost,
        constraints=LinearConstraint(np.array(rows), lo, hi),
        integrality=whole,
        bounds=Bounds(np.zeros(n), upper),
        options={"node_limit": nodes, "mip_rel_gap": gap},
    )
    if res.x is None:
        raise RuntimeError(f"the assignment solver found nothing: {res.message}")
    x = res.x[:nx].reshape(nl, nd) > 0.5
    share = {d.id: [m for mi, m in enumerate(lanes) if x[mi, di]] for di, d in enumerate(drones)}
    info = {"status": "within gap" if res.status == 0 else "search limit", "gap": float(res.mip_gap or 0.0)}
    return share, [m for mi, m in enumerate(lanes) if not x[mi].any()], info


def split(lanes: list[str], drones: list[Drone]) -> dict[str, list[str]]:
    """Simple comparison method: equal neighbouring blocks in listed order, ignoring cost and battery."""
    cuts = [round(i * len(lanes) / len(drones)) for i in range(len(drones) + 1)]
    return {d.id: lanes[cuts[i] : cuts[i + 1]] for i, d in enumerate(drones)}


def assign(tours: Tours, lanes: list[str], drones: list[Drone], method: str = "ilp", nodes: int = 2000) -> tuple:
    """Returns (legs per drone, unflown lanes with reasons, info). Every returned tour fits its battery."""
    unflown: dict[str, str] = {}
    open_lanes = []
    for m in lanes:
        if any(math.isfinite(sum(tours.reach_s(m, d))) for d in drones):
            open_lanes.append(m)
        else:
            unflown[m] = "no drone can reach it"
    info: dict = {"method": method, "rounds": 0}
    cap = [d.usable_wh for d in drones]
    for _ in range(6 if method == "ilp" else 1):
        info["rounds"] += 1
        if method == "ilp":
            share, skipped, extra = ilp(tours, open_lanes, drones, cap, nodes)
            info.update(extra)
        else:
            share, skipped = split(open_lanes, drones), []
        legs = {d.id: tours.order(share[d.id], d)[1] for d in drones}
        over = False
        for i, d in enumerate(drones):
            used = tours.energy_wh(legs[d.id], d)
            if used > d.usable_wh:  # the estimate was too low for this drone: tighten its limit and re-solve
                cap[i] *= 0.98 * d.usable_wh / used
                over = True
        if not over:
            break
    for d in drones:  # last resort, so that a returned tour always fits
        while tours.energy_wh(legs[d.id], d) > d.usable_wh:
            keep = [m for m, _, _ in legs[d.id]]
            keep.remove(max(keep, key=lambda m: sum(tours.reach_s(m, d))))
            skipped = [*skipped, *(m for m, _, _ in legs[d.id] if m not in keep)]
            legs[d.id] = tours.order(keep, d)[1]
    unflown.update({m: "not enough battery across the drones" for m in skipped})
    return legs, unflown, info
