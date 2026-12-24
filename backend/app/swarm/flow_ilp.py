"""All vehicles planned together as one integer linear program (Algorithm 3 in Araki et al., ICRA 2017).

Every place is copied for every clock step; a binary variable says whether vehicle i uses arc j. Constraints: one unit
of flow per vehicle from its start to its goal, battery life, and no meeting. A move occupies both of its ends (a
diagonal move also the two cells it cuts between) while it lasts, and each place holds one vehicle per clock step.
That covers the paper's arc capacity, meet and head-on constraints.

Differences from the paper: moves may last several clock steps instead of adding waypoint nodes, and arcs that cannot
be part of an optimal plan are left out. If the best plan costs `slack` more than all vehicles' solo optima together,
no vehicle can use an arc that costs it more than `slack` extra. A plan found within the slack is therefore optimal
for this clock and time limit; otherwise the slack grows and the program is solved again.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from scipy.sparse import coo_array

from app.swarm.bounded_milp import solve_binary
from app.swarm.flycar import occupied
from app.swarm.grid import Grid
from app.swarm.model import Drone
from app.swarm.sipp import Path

MAX_ARCS = 250_000
EXTRA_S = 12.0  # time limit T_max: the longest solo mission plus this


@dataclass
class FlowResult:
    paths: dict[str, Path] | None
    reason: str | None = None
    info: dict = field(default_factory=dict)


@dataclass
class _Moves:
    """All moves one vehicle can start at any clock step, waiting included, with its solo optimum."""

    a: np.ndarray
    b: np.ndarray
    k: np.ndarray  # clock steps
    cost: np.ndarray
    wh: np.ndarray
    start: int
    goal: int
    ahead: np.ndarray  # [step, place] cheapest cost from the start
    after: np.ndarray  # [step, place] cheapest cost to the goal

    @property
    def best(self) -> float:
        return float(self.after[0, self.start])


def _moves(grid: Grid, d: Drone, dt: float, weight: float) -> tuple:
    start, goal = grid.vertex(d.start), grid.vertex(d.end)
    parked = set(grid.pads.values()) - {start, goal}  # Algorithm 2, line 10
    rows = [
        (v, w, max(1, math.ceil(t / dt - 1e-6)))
        for v, near in enumerate(grid.moves(d))
        for w, t in near
        if v not in parked and w not in parked
    ]
    places = sorted({v for v, _, _ in rows} | {start, goal})
    a, b, k = np.array(rows + [(v, v, 1) for v in places]).T
    z = np.array(grid.pos)[:, 2]
    ground = (z[a] == 0) & (z[b] == 0)
    power = np.where(a == b, d.hover_w, np.where(z[a] != z[b], d.hover_w, d.cruise_w))
    power = np.where(ground, np.where(a == b, 0.0, d.drive_w), power)
    joules = power * k * dt
    cost = weight * joules / joules.max() + max(1 - weight, 1e-6) * k / k.max()
    cost[(a == goal) & (b == goal)] = 0.0  # the mission is over
    return a, b, k, cost, joules / 3600, start, goal


def _solo(n: int, steps: int, m: tuple) -> _Moves:
    a, b, k, cost, wh, start, goal = m
    ahead, after = np.full((steps + 1, n), np.inf), np.full((steps + 1, n), np.inf)
    ahead[0, start] = 0.0
    after[steps, goal] = 0.0
    groups = [(j, np.flatnonzero(k == j)) for j in np.unique(k)]
    for t in range(1, steps + 1):
        for j, i in groups:
            if t >= j:
                np.minimum.at(ahead[t], b[i], ahead[t - j, a[i]] + cost[i])
                np.minimum.at(after[steps - t], a[i], after[steps - t + j, b[i]] + cost[i])
    return _Moves(a, b, k, cost, wh, start, goal, ahead, after)


def plan_flow(
    grid: Grid, limit_s: float, tell: Callable[..., None], slack: float = 0.25, bound: float = math.inf
) -> FlowResult:
    """bound: extra cost of a plan already known to obey the same rules, which the optimum cannot exceed."""
    p = grid.p
    levels = [0.0, *p.levels_m]
    if p.lanes or not p.roads_wkt or any(not d.drive_mps for d in p.drones) or not p.clock_s:
        raise ValueError("the all-at-once ILP is only available for flying cars")
    if p.sep_h_m > p.cell_m or min(b - a for a, b in zip(levels, levels[1:], strict=False)) < p.sep_v_m:
        raise ValueError("the all-at-once ILP needs places further apart than the required separation")
    began = time.perf_counter()
    dt = p.clock_s
    solo_s = max(grid.times_to(grid.vertex(d.end), d)[grid.vertex(d.start)] for d in p.drones)
    if not math.isfinite(solo_s):
        return FlowResult(None, "no route exists even without other vehicles")
    # the energy-saving route is slower than the fastest one, so look for a limit that leaves room for it
    slowest = max(d.cruise_mps / min(d.cruise_mps, d.drive_mps) for d in p.drones)
    steps = math.ceil((solo_s * slowest + EXTRA_S) / dt)
    fleet = [_solo(grid.n, steps, _moves(grid, d, dt, p.energy_weight)) for d in p.drones]
    if not all(math.isfinite(m.best) for m in fleet):
        return FlowResult(None, "no route fits the time limit")

    rounds, solved, bound = 0, None, bound + 1e-6
    slack = min(slack, bound)
    while True:
        rounds += 1
        arcs = []  # (vehicle, step, move)
        for m in fleet:
            t = np.arange(steps + 1)[:, None]
            late = t + m.k[None, :]
            extra = m.ahead[:, m.a] + m.cost + m.after[np.minimum(late, steps), m.b] - m.best
            arcs.append(np.nonzero((late <= steps) & (extra <= slack + 1e-9)))
        size = sum(len(t) for t, _ in arcs)
        if size > MAX_ARCS:
            break
        got, status, rows = _solve(grid, fleet, arcs, steps, limit_s - (time.perf_counter() - began))
        for d, m, (_, j) in zip(p.drones, fleet, arcs, strict=True):
            tell("considered", drone=d.id, seen=[grid.pos[v] for v in np.unique(m.a[j]).tolist()], round=rounds)
        tell("ilp", round=rounds, variables=size, constraints=rows, status=status, horizon_s=steps * dt, step_s=dt)
        if got is not None:
            extra = sum(float(m.cost[j[u]].sum()) - m.best for m, (_, j), u in zip(fleet, arcs, got, strict=True))
            solved = got, arcs, status == "optimal" and extra <= slack + 1e-6, extra
            if solved[2] or status != "optimal":
                break
            slack = min(extra + 1e-6, bound)  # the optimum cannot cost more than a plan already found
        elif status == "infeasible":
            slack = min(2 * slack, bound)
        else:
            break
        if limit_s - (time.perf_counter() - began) < 1:
            break
    info = {"rounds": rounds, "variables": size, "step_s": dt, "horizon_s": steps * dt}
    if solved is None:
        why = "the program became too large" if size > MAX_ARCS else "the time limit was reached"
        return FlowResult(None, f"{why}; try fewer vehicles or SIPP", info)
    used, arcs, optimal, extra = solved
    info.update(optimal=optimal, extra_cost=round(extra, 4))
    paths = {}
    for d, m, (t, j), u in zip(p.drones, fleet, arcs, used, strict=True):
        path: Path = [(0.0, *grid.pos[m.start])]
        for i in u[np.argsort(t[u])]:
            at, move = int(t[i]), int(j[i])
            if m.a[move] == m.b[move]:
                continue
            if at * dt > path[-1][0] + 1e-9:
                path.append((at * dt, *path[-1][1:]))  # it waited
            path.append(((at + int(m.k[move])) * dt, *grid.pos[m.b[move]]))
        paths[d.id] = path
    return FlowResult(paths, None, info)


def _solve(grid: Grid, fleet: list[_Moves], arcs: list, steps: int, limit_s: float) -> tuple:
    n = grid.n
    ri, ci, val, lo, hi = [], [], [], [], []
    rows = first = 0
    cost, slots = [], []
    for d, m, (t, j) in zip(grid.p.drones, fleet, arcs, strict=True):
        ids = first + np.arange(len(t))
        cost.append(m.cost[j])
        # flow conservation at every (step, place); the unit enters at the start and leaves at the goal
        node = np.concatenate([t * n + m.a[j], (t + m.k[j]) * n + m.b[j]])
        names, row = np.unique(node, return_inverse=True)
        ri.append(rows + row)
        ci.append(np.concatenate([ids, ids]))
        val.append(np.repeat([1.0, -1.0], len(t)))
        need = np.zeros(len(names))
        need[names == m.start] += 1
        need[names == steps * n + m.goal] -= 1
        if abs(need).sum() != 2:
            return None, "infeasible", rows
        lo.append(need)
        hi.append(need)
        rows += len(names)
        ri.append(np.full(len(t), rows))  # battery life
        ci.append(ids)
        val.append(m.wh[j])
        lo.append(np.array([-np.inf]))
        hi.append(np.array([d.usable_wh]))
        rows += 1
        places = {mv: occupied(grid, int(m.a[mv]), int(m.b[mv])) for mv in np.unique(j).tolist()}
        for i, at, mv in zip(ids.tolist(), t.tolist(), j.tolist(), strict=True):
            for s in range(at, at + int(m.k[mv])):
                slots.extend((s * n + v, i) for v in places[mv])
        first += len(t)
    slots = np.array(slots)
    owner = np.repeat(np.arange(len(arcs)), [len(t) for t, _ in arcs])
    names, row = np.unique(slots[:, 0], return_inverse=True)
    # only places that two different vehicles could want at the same time need a constraint
    low, high = np.full(len(names), len(arcs)), np.full(len(names), -1)
    np.minimum.at(low, row, owner[slots[:, 1]])
    np.maximum.at(high, row, owner[slots[:, 1]])
    shared = low != high
    number = np.cumsum(shared) - 1
    keep = shared[row]
    ri.append(rows + number[row[keep]])
    ci.append(slots[keep, 1])
    val.append(np.ones(keep.sum()))
    lo.append(np.full(shared.sum(), -np.inf))
    hi.append(np.ones(shared.sum()))
    rows += int(shared.sum())
    a = coo_array((np.concatenate(val), (np.concatenate(ri), np.concatenate(ci))), shape=(rows, first)).tocsr()
    res = solve_binary(np.concatenate(cost), a, np.concatenate(lo), np.concatenate(hi), max(1.0, limit_s))
    status = {0: "optimal", 1: "time limit", 2: "infeasible"}.get(res.status, "failed")
    if res.x is None:
        return None, status, rows
    out, at = [], 0
    for t, _ in arcs:
        out.append(np.flatnonzero(res.x[at : at + len(t)] > 0.5))
        at += len(t)
    return out, status, rows
