"""DTAPP-IICR: plans round trips for many drones and then repairs the conflicts that are left.

Written from the paper (Sow et al., arXiv:2602.12055, Algorithms 1 to 3); it contains none of the authors' code.
- `Search.trip` is their single-drone planner SFIPP-ST: buildings and closed zones are never entered, other drones may be
  met at a price.
- `plan_city` plans the drones by departure time and then replans small groups that still conflict.

Differences from the paper, all to be exact or to be fast enough in Python:
- the estimate of the remaining distance goes round buildings instead of straight through them;
- a conflict costs CONFLICT_S seconds instead of being worse than any delay, which bounds the search;
- drones may also hover or leave later to let others pass, in steps of WAIT_S;
- for a customer in a closed zone the estimate includes the wait until it opens, spent on the ground where possible;
- a move must be allowed for its whole duration and for the whole body of the drone, not only on arrival;
- when the search with directional pruning finds nothing, it is repeated without pruning.
"""

from __future__ import annotations

import heapq
import math
import random
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from app.swarm.city import Box, City, Courier

CONFLICT_S = 60.0
WAIT_S = 1.0
SLOT_S = 4.0  # traffic is looked up by cell and by time slots of this length
KEYS = 1 << 20
MAX_STATES = 30_000
GROUP = 10  # drones replanned together, as in the paper
EPS = 1e-6

Waypoint = tuple[float, float, float, float]
DIRECTIONS = [(x, y, z) for z in (-1, 0, 1) for y in (-1, 0, 1) for x in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]


class Air:
    """Which moves are possible in the grid, and which zones each of them touches."""

    def __init__(self, city: City):
        self.city = city
        nx, ny, nz = self.shape = (city.nx, city.ny, city.nz)
        solid = np.zeros((nz, ny, nx), bool)
        solid[0] = True  # nobody flies at street level ...
        for x, y, z, _ in self._places():
            solid[z, y, x] = False  # ... except to land
        for b in city.buildings:
            solid[self._cut(b)] = True
        zones = np.zeros((nz, ny, nx), np.uint32)
        for k, zone in enumerate(city.zones):
            zones[self._cut(zone.box)] |= 1 << k
        self.moves: list[list[tuple[int, float, int, int]]] = [[] for _ in range(solid.size)]
        rows, cols, dist = [], [], []
        ids = np.arange(solid.size).reshape(solid.shape)
        for k, (dx, dy, dz) in enumerate(DIRECTIONS):
            ok = np.ones_like(solid)
            touched = np.zeros_like(zones)
            # a diagonal move brushes every cell of its small box, so all of them have to be free
            for ax in {0, dx}:
                for ay in {0, dy}:
                    for az in {0, dz}:
                        ok &= ~_shifted(solid, (az, ay, ax), True)
                        touched |= _shifted(zones, (az, ay, ax), 0)
            if dx or dy:  # to and from the ground only straight up and down
                ok[0] = False
                if dz < 0:
                    ok[1] = False
            a = ids[ok]
            b = a + dx + nx * (dy + ny * dz)
            length = math.sqrt(dx * dx + dy * dy + dz * dz) * city.cell_m
            for p, q, m in zip(a.tolist(), b.tolist(), touched[ok].tolist(), strict=True):
                self.moves[p].append((q, length, m, k))
            rows.append(a)
            cols.append(b)
            dist.append(np.full(len(a), length))
        n = solid.size
        self.graph = coo_matrix((np.concatenate(dist), (np.concatenate(rows), np.concatenate(cols))), (n, n)).tocsr()
        self.zone_of = zones.ravel().tolist()
        self.times = [(z.from_s, z.until_s) for z in city.zones]
        self._left: dict[int, list[float]] = {}
        self._depth: dict[int, float] = {}
        m = city.cell_m
        self.xyz = [((i % nx + 0.5) * m, (i // nx % ny + 0.5) * m, i // (nx * ny) * m) for i in range(n)]
        self.near = self._neighbours()

    def _places(self):
        for c in self.city.couriers:
            yield (*c.hub, c)
            yield (*c.goal, c)

    @staticmethod
    def _cut(b: Box):
        return slice(b[2], b[5]), slice(b[1], b[4]), slice(b[0], b[3])

    def _neighbours(self) -> list[list[int]]:
        """Every cell with the cells around it, itself included."""
        nx, ny, nz = self.shape
        out = []
        for i in range(nx * ny * nz):
            x, y, z = i % nx, i // nx % ny, i // (nx * ny)
            out.append(
                [
                    a + nx * (b + ny * c)
                    for c in range(max(0, z - 1), min(nz, z + 2))
                    for b in range(max(0, y - 1), min(ny, y + 2))
                    for a in range(max(0, x - 1), min(nx, x + 2))
                ]
            )
        return out

    def index(self, c) -> int:
        return c[0] + self.shape[0] * (c[1] + self.shape[1] * c[2])

    def left(self, goal: int) -> list[float]:
        """Shortest distance to the goal from every cell, round the buildings."""
        if goal not in self._left:
            self._left[goal] = dijkstra(self.graph, indices=goal).tolist()
        return self._left[goal]

    def depth(self, goal: int) -> float:
        """Distance to a goal inside a zone from the nearest cell outside."""
        if goal not in self._depth:
            mask = self.zone_of[goal]
            self._depth[goal] = min(d for d, z in zip(self.left(goal), self.zone_of, strict=True) if not z & mask)
        return self._depth[goal]

    def closed(self, mask: int, a: float, b: float) -> float | None:
        """When the last zone of the mask that is closed at some time in [a, b] opens again; None if all are open."""
        opens = None
        for k, (start, end) in enumerate(self.times):
            if mask >> k & 1 and a < end and b > start:
                opens = max(opens or 0.0, end)
        return opens


def _shifted(a: np.ndarray, by: tuple[int, int, int], edge) -> np.ndarray:
    """The value of the neighbour in direction `by` for every cell; `edge` outside the grid."""
    out = np.full_like(a, edge)
    to = tuple(slice(max(0, -d), a.shape[k] - max(0, d)) for k, d in enumerate(by))
    of = tuple(slice(max(0, d), a.shape[k] - max(0, -d)) for k, d in enumerate(by))
    out[to] = a[of]
    return out


@dataclass
class Trip:
    """Cells with arrival times. Staying in a cell shows as the same cell twice."""

    cells: list[int]
    times: list[float]
    states: int = 0
    paid: float = 0.0  # price of the conflicts it accepts


class Traffic:
    """The planned flights, stored so that everything near a cell at some time is found at once."""

    def __init__(self, air: Air, couriers: list[Courier]):
        self.air, self.couriers = air, couriers
        self.table: dict[int, list[tuple]] = defaultdict(list)
        self.keys: dict[int, set[int]] = {}

    def add(self, i: int, trip: Trip) -> None:
        keys = self.keys[i] = set()
        xyz, near = self.air.xyz, self.air.near
        r = self.couriers[i].radius_m + self.air.city.gap_m
        for a, b, s, e in zip(trip.cells, trip.cells[1:], trip.times, trip.times[1:], strict=False):
            if e <= s:
                continue
            p, q = xyz[a], xyz[b]
            piece = (s, e, i, r, *p, *((q[k] - p[k]) / (e - s) for k in range(3)))
            for cell in near[a] if a == b else set(near[a] + near[b]):
                for slot in range(int(s / SLOT_S), int(e / SLOT_S) + 1):
                    key = cell * KEYS + slot
                    self.table[key].append(piece)
                    keys.add(key)

    def remove(self, i: int) -> None:
        for key in self.keys.pop(i, ()):
            left = [p for p in self.table[key] if p[2] != i]
            if left:
                self.table[key] = left
            else:
                del self.table[key]

    def met(self, a: int, b: int, s: float, e: float, radius: float, me: int = -1) -> set[int]:
        """The drones that come too close to one flying straight from cell a to cell b between s and e.

        Two drones that conflict are within one cell of each other, counted from the nearer ends of their moves. This
        holds while the distance to keep stays below a cell, so looking at cells a and b finds all of them.
        """
        table, hit = self.table, set()
        first, last = int(s / SLOT_S), int(e / SLOT_S)
        px = None
        for cell in (a,) if a == b else (a, b):
            for key in range(cell * KEYS + first, cell * KEYS + last + 1):
                pieces = table.get(key)
                if not pieces:
                    continue
                if px is None:
                    px, py, pz = self.air.xyz[a]
                    qx, qy, qz = self.air.xyz[b]
                    d = e - s
                    ux, uy, uz = (qx - px) / d, (qy - py) / d, (qz - pz) / d
                for s2, e2, j, r, ox, oy, oz, wx, wy, wz in pieces:
                    lo, hi = max(s, s2), min(e, e2)
                    if hi <= lo or j in hit or j == me:
                        continue
                    x = px + ux * (lo - s) - ox - wx * (lo - s2)
                    y = py + uy * (lo - s) - oy - wy * (lo - s2)
                    z = pz + uz * (lo - s) - oz - wz * (lo - s2)
                    vx, vy, vz = ux - wx, uy - wy, uz - wz
                    v2 = vx * vx + vy * vy + vz * vz
                    if v2 > 1e-12:
                        t = min(hi - lo, max(0.0, -(x * vx + y * vy + z * vz) / v2))
                        x, y, z = x + vx * t, y + vy * t, z + vz * t
                    if x * x + y * y + z * z < (radius + r + EPS) ** 2:
                        hit.add(j)
        return hit

    def conflicts(self, i: int, trip: Trip) -> set[int]:
        hit: set[int] = set()
        for a, b, s, e in zip(trip.cells, trip.cells[1:], trip.times, trip.times[1:], strict=False):
            if e > s:
                hit |= self.met(a, b, s, e, self.couriers[i].radius_m, i)
        return hit


class Search:
    """SFIPP-ST. `other` says how other drones count: "soft" at a price, "hard" as walls, "ignore" not at all."""

    def __init__(self, air: Air, traffic: Traffic, other: str = "soft", pruning: bool = True):
        self.air, self.traffic, self.other, self.pruning = air, traffic, other, pruning
        self.states = 0
        self.cut_off = False  # the last failed search ended at the state limit, so a path may still exist
        self.give_up = math.inf

    def trip(self, c: Courier) -> Trip | None:
        """Hub to customer, handover, and back."""
        hub, goal, stay = self.air.index(c.hub), self.air.index(c.goal), self.air.city.handover_s
        out = self.leg(c, hub, goal, c.ready_s, stay)
        if not out:
            return None
        back = self.leg(c, goal, hub, out.times[-1] + stay, 0.0)
        if not back:
            return None
        return Trip(out.cells + back.cells, out.times + back.times, out.states + back.states)

    def leg(self, c: Courier, start: int, goal: int, t0: float, stay: float) -> Trip | None:
        self.cut_off = False
        found = self._leg(c, start, goal, t0, stay, self.pruning)
        pushed = self.air.city.on_time and start == self.air.index(c.hub)  # no waiting on the ground
        if not found:
            found = self._above(c, start, goal, t0, stay) if pushed else self._later(c, start, goal, t0, stay)
        if not found and self.pruning:
            found = self._leg(c, start, goal, t0, stay, False)
        if not found:
            return None
        steps = list(zip(found.cells, found.cells[1:], found.times, found.times[1:], strict=False))
        hover = sum(e - s for a, b, s, e in steps if a == b != start)
        if hover > 2 * WAIT_S and not pushed:  # leaving that much later may do without hovering
            on_ground = sum(e - s for a, b, s, e in steps if a == b == start)
            late = self._leg(c, start, goal, t0 + on_ground + hover, stay, self.pruning)
            if late and late.paid <= found.paid and late.times[-1] <= found.times[-1] + WAIT_S:
                late.cells.insert(0, start)
                late.times.insert(0, t0)
                late.states += found.states
                return late
        return found

    def _above(self, c: Courier, start: int, goal: int, t0: float, stay: float) -> Trip | None:
        """Take off on time, then hover above the hub until a zone has opened."""
        up, length, *_ = self.air.moves[start][0]
        t1 = t0 + length / c.speed_mps
        met = self.traffic.met(start, up, t0, t1, c.radius_m) if self.other != "ignore" else ()
        if met and self.other == "hard":
            return None
        trip = self._later(c, up, goal, t1, stay)
        if trip:
            trip.cells.insert(0, start)
            trip.times.insert(0, t0)
            trip.paid += len(met) * CONFLICT_S
        return trip

    def _later(self, c: Courier, start: int, goal: int, t0: float, stay: float) -> Trip | None:
        """Several zones in a row can hide the way. Stay at the hub or customer until one of them has opened."""
        for opens in sorted({end for _, end in self.air.times if end > t0}):
            wait = self.traffic.met(start, start, t0, opens, c.radius_m) if self.other != "ignore" else ()
            if wait and self.other == "hard":
                return None
            late = self._leg(c, start, goal, opens, stay, self.pruning)
            if late:
                late.cells.insert(0, start)
                late.times.insert(0, t0)
                late.paid += len(wait) * CONFLICT_S
                return late
        return None

    def _towards(self, a: int, goal: int) -> int:
        """Algorithm 2: the directions worth trying, as a bit mask."""
        nx, ny, _ = self.air.shape
        g = tuple(
            (q > p) - (q < p)
            for p, q in zip(
                (a % nx, a // nx % ny, a // (nx * ny)), (goal % nx, goal // nx % ny, goal // (nx * ny)), strict=True
            )
        )
        return PRUNED[g]

    def _leg(self, c: Courier, start: int, goal: int, t0: float, stay: float, pruning: bool) -> Trip | None:
        air, met, speed, radius = self.air, self.traffic.met, c.speed_mps, c.radius_m
        left, moves, closed = air.left(goal), air.moves, air.closed
        price = 0.0 if self.other == "ignore" else CONFLICT_S
        hard = self.other == "hard"
        home = (start, goal)
        pushed = air.city.on_time and start == air.index(c.hub)
        around = air.zone_of[goal]
        depth = air.depth(goal) / speed if around else 0.0

        def arrival(e: float, h: float) -> float:
            """Earliest arrival when flying on at once, or after the zone round the goal has opened."""
            opens = closed(around, e + h, e + h) if around else None
            # rounded, so that equally short paths tie and the one nearest to the goal goes first
            return round(e + h if opens is None else max(e + h, opens + depth), 6)

        moments = {end for _, end in air.times}

        def slot(e: float) -> float:
            """States of one cell count as equal when their times are close; the moment a zone opens stands alone."""
            return e + 0.5 if e in moments else round(e / WAIT_S)

        # cost, remaining time, number, cell, time, price paid, parent
        heap = [(arrival(t0, left[start] / speed), left[start], 0, start, t0, 0.0, -1)]
        nodes: list[tuple[int, float, int]] = []
        best: dict[tuple[int, float], float] = {}
        count = 1
        while heap:
            f, _, _, at, t, paid, parent = heapq.heappop(heap)
            key = (at, slot(t))
            if best.get(key, math.inf) <= paid:
                continue
            best[key] = paid
            nodes.append((at, t, parent))
            me = len(nodes) - 1
            if at == goal:
                cells, times = [], []
                while me >= 0:
                    a, when, me = nodes[me]
                    cells.append(a)
                    times.append(when)
                self.states += len(nodes)
                return Trip(cells[::-1], times[::-1], len(nodes), paid)
            if len(nodes) > MAX_STATES or (len(nodes) % 500 == 0 and time.perf_counter() > self.give_up):
                self.cut_off = True
                break
            want = self._towards(at, goal) if pruning else -1
            if not any(want >> k & 1 or to == goal for to, _, _, k in moves[at]):
                want = -1  # nothing points to the goal: try everything
            waits = {t + WAIT_S}
            grounded = pushed and at == start
            for to, length, mask, k in moves[at]:
                if to != goal and not want >> k & 1:
                    continue
                e = t + length / speed
                if mask:
                    opens = closed(mask, t, e)
                    if opens is not None:
                        waits.add(opens)
                        continue
                extra = 0.0
                if price:
                    n = len(met(at, to, t, e, radius))
                    if to == goal and stay:
                        n += len(met(goal, goal, e, e + stay, radius))
                    if n and hard:
                        continue
                    extra = n * price
                if best.get((to, slot(e)), math.inf) <= paid + extra:
                    continue
                h = left[to] / speed
                heapq.heappush(heap, (arrival(e, h) + paid + extra, h, count, to, e, paid + extra, me))
                count += 1
            for e in () if grounded else waits:
                if at not in home and air.zone_of[at] and closed(air.zone_of[at], t, e) is not None:
                    continue
                n = len(met(at, at, t, e, radius)) if price else 0
                if n and hard:
                    continue
                h = left[at] / speed
                heapq.heappush(heap, (arrival(e, h) + paid + n * price, h, count, at, e, paid + n * price, me))
                count += 1
        self.states += len(nodes)
        return None


def _promising(n: tuple[int, int, int], g: tuple[int, int, int]) -> bool:
    return (
        (n[0] == g[0] and n[1] == g[1])
        or (n[0] == g[0] != 0 and n[1] == 0)
        or (n[1] == g[1] != 0 and n[0] == 0)
        or (n[2] == g[2] != 0)
    )


PRUNED = {g: sum(1 << k for k, n in enumerate(DIRECTIONS) if _promising(n, g)) for g in [*DIRECTIONS, (0, 0, 0)]}


@dataclass
class CityPlan:
    status: str  # solved | failed
    reason: str = ""
    paths: dict[str, list[Waypoint]] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


def _waypoints(air: Air, trip: Trip) -> list[Waypoint]:
    """Timed points in metres, without the ones in the middle of a straight stretch."""
    raw = [(t, *air.xyz[c]) for c, t in zip(trip.cells, trip.times, strict=True)]
    out = [raw[0]]
    for a, b in zip(raw[1:], [*raw[2:], None], strict=True):
        if a[0] <= out[-1][0]:
            continue
        if b is not None and b[0] > a[0]:
            p = out[-1]
            u, v = ([(y - x) / (q[0] - o[0]) for x, y in zip(o[1:], q[1:], strict=True)] for o, q in ((p, a), (a, b)))
            if max(abs(x - y) for x, y in zip(u, v, strict=True)) < 1e-7:
                continue
        out.append(a)
    return out


def plan_city(
    city: City,
    method: str = "dtapp",
    seed: int = 0,
    limit_s: float = 60.0,
    pruning: bool = True,
    alone_first: bool = True,
    any_order: bool = False,
    emit: Callable[..., None] = lambda kind, **d: None,
) -> CityPlan:
    """`dtapp` = plan, then repair; `pp` = one by one with the others as walls; `independent` = no coordination.

    With `alone_first` the first plans ignore the other drones, as in line 6 of Algorithm 3, and the repair does all the
    coordination. Otherwise each drone already avoids the ones planned before it where it can, as the paper's text says.
    `any_order` plans in a random order instead of by departure time.
    """
    began = time.perf_counter()
    if 2 * max(c.radius_m for c in city.couriers) + city.gap_m + EPS >= city.cell_m:
        raise ValueError("the drones are too large for the cells of this city")
    rng = random.Random(seed)  # noqa: S311 - repeatable runs, not security
    air = Air(city)
    team = city.couriers
    traffic = Traffic(air, team)
    search = Search(air, traffic, {"pp": "hard", "independent": "ignore"}.get(method, "soft"), pruning)
    search.give_up = began + limit_s
    emit("grid", vertices=sum(1 for m in air.moves if m))
    order = sorted(range(len(team)), key=lambda i: (0 if any_order else team[i].ready_s, rng.random()))
    emit("order", number=1, drones=[team[i].id for i in order])
    trips: dict[int, Trip] = {}

    def result(status: str, reason: str = "", **stats) -> CityPlan:
        took = time.perf_counter() - began
        paths = {team[i].id: _waypoints(air, t) for i, t in sorted(trips.items())}
        return CityPlan(status, reason, paths, {"plan_s": took, "states": search.states, **stats})

    if alone_first and method == "dtapp":
        search.other = "ignore"
    for i in order:
        trip = search.trip(team[i])
        if trip is None and method == "dtapp":  # too crowded to search: start with a trip that ignores the others
            search.other = "ignore"
            trip = search.trip(team[i])
            search.other = "soft"
        if trip is None:
            late = time.perf_counter() > search.give_up
            emit("searched", drone=team[i].id, path=None, reason="no path", states=0, seen=[])
            stuck = f"{team[i].id} found no free path" + (" within the search limit" if search.cut_off else "")
            return result("failed", "the time limit was reached" if late else stuck)
        trips[i] = trip
        traffic.add(i, trip)
        emit("searched", drone=team[i].id, path=_waypoints(air, trip), states=trip.states, seen=[])

    if method != "dtapp":
        return result("solved", rounds=0)

    search.other = "soft"
    graph = {i: traffic.conflicts(i, trips[i]) for i in trips}
    pairs = sum(map(len, graph.values())) // 2
    first, rounds = pairs, 0
    emit("repair", number=0, conflicts=pairs, drones=[], paths={})
    while pairs and time.perf_counter() < began + limit_s:
        rounds += 1
        group = _group(air, traffic, trips, graph, rng)
        old = {i: trips[i] for i in group}
        for i in group:
            traffic.remove(i)
        rng.shuffle(group)
        new: dict[int, Trip] = {}
        for i in group:
            trip = search.trip(team[i])
            if trip is None:
                break
            new[i] = trip
            traffic.add(i, trip)
        hits = {i: traffic.conflicts(i, t) for i, t in new.items()}
        before = sum(1 for i in group for j in graph[i] if j not in old or i < j)
        after = sum(1 for i in hits for j in hits[i] if j not in old or i < j)
        if len(new) == len(group) and after <= before:
            trips.update(new)
            for i in group:
                for j in graph[i]:
                    if j not in old:
                        graph[j].discard(i)
            for i in group:
                graph[i] = hits[i]
                for j in hits[i]:
                    graph[j].add(i)
            pairs += after - before
            if after < before:
                paths = {team[i].id: _waypoints(air, new[i]) for i in group}
                emit("repair", number=rounds, conflicts=pairs, drones=[team[i].id for i in group], paths=paths)
        else:
            for i in new:
                traffic.remove(i)
            for i, t in old.items():
                traffic.add(i, t)
    if pairs:
        return result(
            "failed", f"{pairs} conflicts were left when the time limit was reached", rounds=rounds, first=first
        )
    return result("solved", rounds=rounds, first=first)


def _group(air: Air, traffic: Traffic, trips: dict[int, Trip], graph: dict[int, set[int]], rng: random.Random) -> list:
    """Section 4.5: drones that conflict with each other, filled up with drones that fly near them."""
    seed = rng.choice([i for i in graph if graph[i]])
    linked, todo = {seed}, [seed]
    while todo:
        for j in graph[todo.pop()]:
            if j not in linked:
                linked.add(j)
                todo.append(j)
    if len(linked) > GROUP:
        chosen, at = {seed}, seed
        while len(chosen) < GROUP:
            at = rng.choice(sorted(graph[at]))
            chosen.add(at)
        return sorted(chosen)
    chosen = set(linked)
    for _ in range(5 * GROUP):
        if len(chosen) >= GROUP:
            break
        i = rng.choice(sorted(chosen))
        trip = trips[i]
        k = rng.randrange(len(trip.cells))
        at, t = trip.cells[k], trip.times[k]
        for _ in range(12):  # wander away from the path until somebody else is met
            to, length, *_ = rng.choice(air.moves[at] or [(at, air.city.cell_m, 0, 0)])
            e = t + length / traffic.couriers[i].speed_mps
            others = traffic.met(at, to, t, e, traffic.couriers[i].radius_m, i) - chosen
            if others:
                chosen.add(rng.choice(sorted(others)))
                break
            at, t = to, e
    return sorted(chosen)
