"""Plan, then repair, for the missions that are not city deliveries.

The method is DTAPP-IICR (Sow et al., arXiv 2602.12055): plan every trip as if the vehicle were alone, find the
conflicts, and replan small groups until none are left. `dtapp.py` does this for delivery drones in a city of cells.
Here the same repair works on the grid, clock and separation rules of the other missions, and each brings its own trips:

- crossroads and town: a trip may drive, wait or fly, and its cost weighs time against energy;
- site survey: the lanes are shared out first; a repair may also fly a drone's lanes in the opposite order;
- reach, observe, return: one trip holds all of a car's observation stops and the way home (see `observe.py`).

The search is SIPP with a price on conflicts instead of a ban: the time at every place is cut into spans, each with the
vehicles that make it unsafe, and entering such a span or making such a move costs `PRICE` per vehicle.
"""

from __future__ import annotations

import heapq
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from app.swarm.flycar import occupied
from app.swarm.grid import Grid
from app.swarm.model import Drone
from app.swarm.sipp import FOREVER, Reservations, Search, finish, merge
from app.swarm.validate import energy_wh

GROUP = 10  # as in the paper: at most this many vehicles are replanned together
PRICE = 20.0  # one conflict costs as much as this many of the vehicle's most expensive moves
HURRY = 1.3  # fleets above GROUP: lean towards the goal, much faster and at most this much dearer per search
MAX_STATES = 30_000  # per search
NOBODY: frozenset = frozenset()
Span = tuple[float, float, frozenset]  # from, until, vehicles that are too close then


@dataclass
class Mission:
    """What one vehicle has to do: from its start through all legs, in one of the given orders, to its end point."""

    drone: Drone
    options: list[list[tuple[str, int, int]]]  # each: (name, from, to) in order; from == to is a stop
    stop_s: float = 0.0  # length of a stop


def _spans(bad: list[tuple[float, float, str]]) -> list[Span]:
    """Cut the time from zero to forever wherever the set of vehicles that are too close changes."""
    marks = sorted({0.0, *(x for a, b, _ in bad for x in (a, b) if 0 < x < FOREVER / 2)})
    out: list[Span] = []
    for a, b in zip(marks, [*marks[1:], math.inf], strict=True):
        who = frozenset(o for lo, hi, o in bad if lo <= a and hi >= min(b, FOREVER / 2))
        if out and out[-1][2] == who:
            out[-1] = (out[-1][0], b, who)
        else:
            out.append((a, b, who))
    return out


class Near(Reservations):
    """Who is too close, by distance: the rule of `Reservations`, but it also remembers which vehicle it is.

    `base` holds more trips; what it has worked out is reused, which saves time while a group is replanned."""

    def __init__(self, grid: Grid, trips: dict[str, Search], base: Near | None = None):
        super().__init__(grid.p, [t.path for t in trips.values()])
        self.owner = [
            name
            for name, t in trips.items()
            for k, w in enumerate(t.path)
            if k == len(t.path) - 1 or t.path[k + 1][0] - w[0] > 1e-9
        ]
        self.base = base
        self._cut: dict[int, list[Span]] = {}
        self._stay: dict[int, list[tuple[float, float, str]]] = {}
        self._leave: dict[tuple, list[tuple[float, float, str]]] = {}

    def _stays(self, v: int, q: tuple) -> list[tuple[float, float, str]]:
        if v not in self._stay:
            mine = [(a, b, self.owner[k]) for a, b, k in self.unsafe_stays(q)]
            self._stay[v] = mine + self.base._stays(v, q) if self.base else mine
        return self._stay[v]

    def _leaves(self, a: tuple, b: tuple, dur: float) -> list[tuple[float, float, str]]:
        key = (a, b, dur)
        if key not in self._leave:
            mine = [(lo, hi, self.owner[k]) for lo, hi, k in self.unsafe_leaves(a, b, dur)]
            self._leave[key] = mine + self.base._leaves(a, b, dur) if self.base else mine
        return self._leave[key]

    def unsafe_departures(self, a: tuple, b: tuple, dur: float) -> list[tuple[float, float]]:
        key = (a, b, dur)
        if key not in self._moves:
            self._moves[key] = merge([(lo, hi) for lo, hi, _ in self._leaves(a, b, dur)])
        return self._moves[key]

    def spans(self, v: int, q: tuple) -> list[Span]:
        if v not in self._cut:
            self._cut[v] = _spans(self._stays(v, q))
        return self._cut[v]

    def safe(self, v: int, q: tuple) -> list[Span]:
        """The name `finish` uses; it only reads when a span ends."""
        return self.spans(v, q)

    def hits(self, a: tuple, b: tuple, dur: float, t: float) -> frozenset:
        bad = self._leaves(a, b, dur)
        return frozenset(o for lo, hi, o in bad if lo < t < hi) if bad else NOBODY


class SamePlace:
    """Who is too close, by place: one vehicle per place and clock step, the rule the all-at-once ILP uses."""

    def __init__(self, grid: Grid, trips: dict[str, Search], base: SamePlace | None = None):
        self.trips = trips = {**base.trips, **trips} if base else trips
        self.grid, self.step = grid, grid.p.clock_s
        self.busy: dict[int, dict[int, set[str]]] = {}
        self.parked: dict[int, tuple[int, str]] = {}  # place -> (from this step on, vehicle)
        for name, trip in trips.items():
            at = 0
            for a, b, go, dur in trip.moves:
                s, e = self._tick(go), self._tick(go + dur)
                self._take(name, a, at, s)
                for v in occupied(grid, a, b):
                    self._take(name, v, s, e)
                at = e
            self.parked[grid.vertex(trip.path[-1][1:])] = (at, name)
        self._cut: dict[int, list[Span]] = {}

    def _tick(self, t: float) -> int:
        return round(t / self.step)

    def _take(self, name: str, v: int, s: int, e: int) -> None:
        ticks = self.busy.setdefault(v, {})
        for k in range(s, e):
            ticks.setdefault(k, set()).add(name)

    def spans(self, v: int, _q: tuple) -> list[Span]:
        if v not in self._cut:
            bad = [(k * self.step, (k + 1) * self.step, o) for k, who in self.busy.get(v, {}).items() for o in who]
            if v in self.parked:
                bad.append((self.parked[v][0] * self.step, FOREVER, self.parked[v][1]))
            self._cut[v] = _spans(bad)
        return self._cut[v]

    def safe(self, v: int, q: tuple) -> list[Span]:
        return self.spans(v, q)

    def _who(self, places: tuple, k: int, n: int) -> frozenset:
        out = set()
        for v in places:
            ticks = self.busy.get(v, {})
            for i in range(k, k + n):
                out |= ticks.get(i, NOBODY)
            if v in self.parked and k + n > self.parked[v][0]:
                out.add(self.parked[v][1])
        return frozenset(out)

    def hits(self, a: tuple, b: tuple, dur: float, t: float) -> frozenset:
        places = occupied(self.grid, self.grid.vertex(a), self.grid.vertex(b))
        return self._who(places, self._tick(t), self._tick(dur))

    def _window(self, a: tuple, b: tuple, dur: float, t: float, way: int) -> float:
        places = occupied(self.grid, self.grid.vertex(a), self.grid.vertex(b))
        k, n = (math.ceil if way > 0 else math.floor)(t / self.step - way * 1e-6), self._tick(dur)
        last = max((max(self.busy.get(v) or {0: 0}) for v in places), default=0) + 1
        while k >= 0 and self._who(places, k, n):
            if way > 0 and k > last:
                return math.inf  # someone has parked there for good
            k += way
        return k * self.step if k >= 0 else -math.inf

    def depart(self, a: tuple, b: tuple, dur: float, t: float) -> float:
        return self._window(a, b, dur, t, 1)

    def depart_latest(self, a: tuple, b: tuple, dur: float, t: float) -> float:
        return self._window(a, b, dur, t, -1)


def too_close(grid: Grid, trip: Search, others: Near | SamePlace, me: str) -> set[str]:
    """Vehicles that this finished trip comes too close to."""
    out: set[str] = set()
    at, here = 0.0, grid.vertex(trip.path[0][1:])
    for a, b, go, dur in [*trip.moves, (None, None, math.inf, 0.0)]:
        for lo, hi, who in others.spans(here, grid.pos[here]):
            if who and min(hi, go) - max(lo, at) > 1e-5:
                out |= who
        if a is not None:
            out |= others.hits(grid.pos[a], grid.pos[b], dur, go)
            at, here = go + dur, b
    return out - {me}


class Planner:
    """Plans one vehicle's whole mission against the others."""

    def __init__(self, grid: Grid, missions: list[Mission], rule: str, seed: int, give_up: float):
        self.grid, self.rule, self.give_up = grid, rule, give_up
        self.missions = {m.drone.id: m for m in missions}
        self.rng = random.Random(seed)
        self.expanded = 0
        self.hurry = HURRY if len(missions) > GROUP else 1.0
        self._know: dict[tuple, tuple] = {}

    def others(self, trips: dict[str, Search], base: Near | SamePlace | None = None) -> Near | SamePlace:
        return (SamePlace if self.rule == "places" else Near)(self.grid, trips, base)

    def costs(self, d: Drone) -> tuple:
        """Moves as (to, time, cost), cost of a second, of a joule, and the price of a conflict."""
        if d.drive_mps:
            near, _, per_s, per_j = self.grid.costs(d, self.grid.p.energy_weight)
            return near, per_s, per_j, PRICE
        key = ("fly", d.cruise_mps, d.climb_mps)
        if key not in self._know:
            near = [[(w, dur, dur) for w, dur in out] for out in self.grid.moves(d)]
            slowest = max(dur for out in near for _, dur, _ in out)
            self._know[key] = near, 1.0, 0.0, PRICE * slowest
        return self._know[key]

    def _to_go(self, d: Drone, target: int) -> list[float]:
        """Least cost from everywhere to the target. Other cars' parking places are never crossed."""
        if not d.drive_mps:
            return self.grid.times_to(target, d)
        key = (d.id, target)
        if key not in self._know:
            _, (src, dst, cost), _, _ = self.grid.costs(d, self.grid.p.energy_weight)
            mine = {self.grid.vertex(d.start), self.grid.vertex(d.end)}
            closed = np.zeros(self.grid.n, bool)
            closed[list(set(self.grid.pads.values()) - mine)] = True
            ok = ~closed[dst]
            graph = csr_matrix((cost[ok], (src[ok], dst[ok])), shape=(self.grid.n, self.grid.n))
            self._know[key] = dijkstra(graph.T.tocsr(), indices=target).tolist()
        return self._know[key]

    def plan(self, name: str, others: Near | SamePlace) -> Search:
        """The cheapest of the allowed orders."""
        m, best, cost = self.missions[name], Search(None, "no order of its legs works"), math.inf
        for legs in m.options:
            got, c = self._search(m, legs, others)
            self.expanded += got.expanded
            if got.path and energy_wh(got.path, m.drone) > m.drone.usable_wh:
                got = Search(None, "the trip would use the battery reserve", got.expanded)
            if got.path and c < cost or not (got.path or best.path):
                best, cost = got, c
        return best

    def _search(self, m: Mission, legs: list, others: Near | SamePlace) -> tuple[Search, float]:
        d, grid, pos = m.drone, self.grid, self.grid.pos
        near, per_s, per_j, price = self.costs(d)
        start, goal, stages = grid.vertex(d.start), grid.vertex(d.end), len(legs)

        def waiting(v: int) -> float:
            """Cost of one second standing still: on the ground this uses no motor power."""
            return per_s + (0.0 if pos[v][2] == 0.0 else per_j * d.hover_w)

        serve = [m.stop_s if a == b else grid.lane_s(a, b, d) for _, a, b in legs]
        pay = [s * waiting(a) for s, (_, a, _) in zip(serve, legs, strict=True)]
        to_go = [self._to_go(d, v) for v in [*(a for _, a, _ in legs), goal]]
        tail = [0.0] * (stages + 1)
        for k in range(stages - 1, -1, -1):
            tail[k] = pay[k] + to_go[k + 1][legs[k][2]] + tail[k + 1]
        if not math.isfinite(to_go[0][start] + tail[0]):
            return Search(None, "no route exists even without the others"), math.inf

        # label: (cost, time, state, previous label, departure, duration); state = (stage, place, span)
        labels: list[tuple] = [(0.0, 0.0, (0, start, 0), None, 0.0, 0.0)]
        kept: dict[tuple, list[tuple[float, float]]] = {(0, start, 0): [(0.0, 0.0)]}
        heap = [(0.0, 0.0, 0)]
        expanded = 0

        def reach(total: float, t: float, state: tuple, back: int, go: float, dur: float) -> None:
            old, rate = kept.setdefault(state, []), waiting(state[1])
            if any(t0 <= t + 1e-9 and c0 + rate * max(0.0, t - t0) <= total + 1e-12 for c0, t0 in old):
                return
            old[:] = [(c0, t0) for c0, t0 in old if t0 < t or total + rate * (t0 - t) > c0]
            old.append((total, t))
            labels.append((total, t, state, back, go, dur))
            heapq.heappush(
                heap, (total + self.hurry * (to_go[state[0]][state[1]] + tail[state[0]]), -t, len(labels) - 1)
            )

        while heap:
            _, _, i = heapq.heappop(heap)
            cost, t, state, _, _, _ = labels[i]
            if (cost, t) not in kept[state]:
                continue  # a better arrival replaced this one
            stage, v, slot = state
            spans = others.spans(v, pos[v])
            _, until, close = spans[slot]
            if stage == stages and v == goal and until == math.inf:
                return finish(grid, legs, self._chain(labels, i), expanded, others), cost
            expanded += 1
            if expanded > MAX_STATES or (expanded % 500 == 0 and time.perf_counter() > self.give_up):
                return Search(None, "search limit reached", expanded), math.inf
            if until < math.inf:  # stay into the next span
                new = len(spans[slot + 1][2] - close)
                reach(cost + (until - t) * waiting(v) + new * price, until, (stage, v, slot + 1), i, until, -1.0)
            moves = [(stage, w, dur, move) for w, dur, move in near[v]]
            if stage < stages and v == legs[stage][1]:
                moves.append((stage + 1, legs[stage][2], serve[stage], pay[stage]))
            for stage2, w, dur, move in moves:
                if not math.isfinite(to_go[stage2][w]):
                    continue
                for k, (a, b, who) in enumerate(others.spans(w, pos[w])):
                    if a - dur > until:
                        break
                    if b < t + dur:
                        continue
                    soon = max(t, a - dur)
                    clear = others.depart(pos[v], pos[w], dur, soon)
                    for go in {soon, clear}:  # at once, whatever it costs, or when nobody is in the way
                        if go > until or go + dur > b:
                            continue
                        new = who if go == clear else who | others.hits(pos[v], pos[w], dur, go)
                        total = cost + (go - t) * waiting(v) + move + len(new - close) * price
                        reach(total, max(go + dur, a), (stage2, w, k), i, go, dur)
        return Search(None, "no path", expanded), math.inf

    @staticmethod
    def _chain(labels: list[tuple], i: int) -> list[tuple]:
        """Moves as `finish` wants them, last one first; staying into the next span is not a move."""
        chain = []
        while i is not None:
            _, _, state, back, go, dur = labels[i]
            if dur >= 0:
                chain.append((labels[back][2] if back is not None else None, go, dur, state))
            i = back
        return chain


@dataclass
class Repaired:
    trips: dict[str, Search] = field(default_factory=dict)
    reason: str | None = None
    first: int = 0  # conflicts between the first plans
    rounds: int = 0
    expanded: int = 0


def plan_and_repair(
    grid: Grid,
    missions: list[Mission],
    rule: str = "distance",
    seed: int = 0,
    limit_s: float = 60.0,
    emit: Callable[..., None] = lambda kind, **details: None,
) -> Repaired:
    """The trips are safe together when `reason` is None."""
    give_up = time.perf_counter() + limit_s
    planner = Planner(grid, missions, rule, seed, give_up)
    rng, out = planner.rng, Repaired()
    trips = out.trips
    names = [m.drone.id for m in missions]
    emit("order", number=1, drones=names)
    empty = planner.others({})
    for name in names:
        got = planner.plan(name, empty)
        shown = [w[1:] for w in got.path or []]
        emit("searched", drone=name, seen=shown, path=got.path, reason=got.reason, states=got.expanded)
        if got.path is None:
            out.reason, out.expanded = f"{name}: {got.reason}", planner.expanded
            return out
        trips[name] = got

    everyone = planner.others(trips)
    graph: dict[str, set[str]] = {n: set() for n in names}
    for n in names:
        for o in too_close(grid, trips[n], everyone, n):
            graph[n].add(o)
            graph[o].add(n)
    pairs = out.first = sum(map(len, graph.values())) // 2
    emit("repair", number=0, conflicts=pairs, drones=[], paths={})
    while pairs and time.perf_counter() < give_up:
        out.rounds += 1
        group = _group(planner, trips, graph)
        rng.shuffle(group)
        rest = planner.others({n: t for n, t in trips.items() if n not in group})
        new: dict[str, Search] = {}
        hits: dict[str, set[str]] = {}
        for n in group:
            others = planner.others(new, rest)
            got = planner.plan(n, others)
            if got.path is None:
                break
            hits[n] = too_close(grid, got, others, n)
            new[n] = got
        before = sum(1 for n in group for o in graph[n] if o not in group or n < o)
        after = sum(map(len, hits.values()))  # every pair is seen once, by the one planned later
        if len(new) < len(group) or after > before:
            continue
        trips.update(new)
        for n in group:
            for o in graph[n]:
                graph[o].discard(n)
            graph[n] = set()
        for n, close in hits.items():
            for o in close:
                graph[n].add(o)
                graph[o].add(n)
        pairs = sum(map(len, graph.values())) // 2
        if after < before:
            emit("repair", number=out.rounds, conflicts=pairs, drones=group, paths={n: new[n].path for n in group})
    out.expanded = planner.expanded
    if pairs:
        out.reason = f"{pairs} conflicts were left when the time limit was reached"
    return out


def _group(planner: Planner, trips: dict[str, Search], graph: dict[str, set[str]]) -> list[str]:
    """Section 4.5 of the paper: vehicles in conflict with each other, filled up with vehicles that pass near them."""
    rng, grid = planner.rng, planner.grid
    seed = rng.choice([n for n in graph if graph[n]])
    linked, todo = {seed}, [seed]
    while todo:
        for o in graph[todo.pop()] - linked:
            linked.add(o)
            todo.append(o)
    if len(linked) > GROUP:
        chosen, at = {seed}, seed
        while len(chosen) < GROUP:
            at = rng.choice(sorted(graph[at]))
            chosen.add(at)
        return sorted(chosen)
    everyone = planner.others(trips)
    chosen = linked
    for _ in range(3 * GROUP):
        if len(chosen) >= min(GROUP, len(trips)):
            break
        n = rng.choice(sorted(chosen))
        if not trips[n].moves:
            continue
        at, _, t, _ = rng.choice(trips[n].moves)
        near = planner.costs(planner.missions[n].drone)[0]
        for _ in range(12):  # wander away from the path until somebody else is met
            to, dur, _ = rng.choice(near[at])
            met = everyone.hits(grid.pos[at], grid.pos[to], dur, t) - chosen
            if met:
                chosen.add(rng.choice(sorted(met)))
                break
            at, t = to, t + dur
    return sorted(chosen)
