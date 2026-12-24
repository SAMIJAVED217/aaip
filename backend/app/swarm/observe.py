"""Reach, observe, return: flying cars travel to observation posts, watch the ground around them, and drive home.

This is one of the uses that Araki et al. (ICRA 2017) suggest as future work. Three stages:

1. Posts. Every road cell is a possible post. A camera sees the open ground within `range_m` that no building hides.
   An integer linear program picks the posts that together see the most ground.
2. Sharing. In each round the cars take the posts that cost the least total travel time.
3. Travel. Every trip (to the posts, to the next posts, home) is planned without collisions by the chosen planner.
   A trip starts when all cars have finished observing, so cars never move while their neighbours' plans change.
   With "dtapp" there are no shared trips: each car's whole mission, stops included, is planned at once and conflicts
   are repaired afterwards, so a car moves on as soon as its own observation is done.

The trips are joined into one timed plan, and the independent checker examines that whole plan, batteries included.
It is about watching places: the model has no people or vehicles to follow in it.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import shapely
from scipy.optimize import Bounds, LinearConstraint, linear_sum_assignment, milp
from scipy.sparse import coo_array, vstack

from app.swarm.grid import Grid
from app.swarm.model import Plan, Problem
from app.swarm.repair import Mission, plan_and_repair
from app.swarm.solver import solve

POST_GAP_M = 0.4  # cars parked at posts closer than this could block a street for the others


@dataclass
class Post:
    drone: str
    round: int
    x: float
    y: float
    start_s: float
    end_s: float
    sees: list[int]  # indexes into Survey.ground


@dataclass
class Survey:
    problem: Problem  # every car starts and ends at its own parking place
    plan: Plan
    ground: list[tuple[float, float]]  # centres of the open ground cells that could be observed
    posts: list[Post]
    range_m: float
    coverage_pct: float
    possible_pct: float  # with a car on every possible post


def visibility(p: Problem, range_m: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Possible posts, ground cells, and which post sees which cell."""
    c = p.cell_m
    xs, ys = np.meshgrid((np.arange(p.cols) + 0.5) * c, (np.arange(p.rows) + 0.5) * c)
    cells = np.column_stack([xs.ravel(), ys.ravel()])
    walls = shapely.union_all([shapely.from_wkt(o.wkt) for o in p.obstacles if o.base_m == 0])
    shapely.prepare(walls)
    ground = cells[~shapely.intersects(walls, shapely.points(cells))]
    grid = Grid(p)
    parked = [q[:2] for q in grid.pads]
    # a post needs road all round it for the car to turn into place, and no parked car next to it
    roads = shapely.from_wkt(p.roads_wkt)
    ok = shapely.covers(roads, shapely.points(cells)) & ~shapely.intersects(grid._shapes[0.0], shapely.points(cells))
    ok &= np.array([all(math.dist(q, o) > p.sep_h_m * 1.05 for o in parked) for q in cells.tolist()])
    posts = cells[ok]
    near = np.hypot(posts[:, None, 0] - ground[None, :, 0], posts[:, None, 1] - ground[None, :, 1]) <= range_m + 1e-9
    i, j = np.nonzero(near)
    clear = ~shapely.intersects(walls, shapely.linestrings(np.stack([posts[i], ground[j]], axis=1)))
    sees = np.zeros_like(near)
    sees[i[clear], j[clear]] = True
    return posts, ground, sees


def choose_posts(posts: np.ndarray, sees: np.ndarray, count: int, limit_s: float = 5.0) -> list[int]:
    """Maximum coverage: pick `count` posts, none too close together, that see the most cells."""
    n, m = sees.shape
    i, j = np.nonzero(sees)
    # a cell counts only if a chosen post sees it: y_j - sum(x_i that see j) <= 0
    seen = coo_array(
        (
            np.concatenate([-np.ones(len(i)), np.ones(m)]),
            (np.concatenate([j, np.arange(m)]), [*i, *(n + np.arange(m))]),
        ),
        shape=(m, n + m),
    )
    total = coo_array((np.ones(n), (np.zeros(n, int), np.arange(n))), shape=(1, n + m))
    a, b = np.nonzero(np.triu(np.hypot(*(posts[:, None] - posts[None]).transpose(2, 0, 1)) < POST_GAP_M, 1))
    k = np.arange(len(a))
    apart = coo_array((np.ones(2 * len(a)), (np.concatenate([k, k]), np.concatenate([a, b]))), shape=(len(a), n + m))
    res = milp(
        np.concatenate([np.zeros(n), -np.ones(m)]),
        integrality=np.concatenate([np.ones(n), np.zeros(m)]),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(
            vstack([seen, total, apart]).tocsr(),
            np.concatenate([np.full(m, -np.inf), [count], np.full(len(a), -np.inf)]),
            np.concatenate([np.zeros(m), [count], np.ones(len(a))]),
        ),
        options={"time_limit": limit_s, "mip_rel_gap": 0.01},
    )
    found = [] if res.x is None else np.flatnonzero(res.x[:n] > 0.5).tolist()
    # with very many posts the time limit can stop the program early, so compare with picking the best next post
    quick, open_, new = [], np.ones(n, bool), sees.copy()
    clash = np.hypot(*(posts[:, None] - posts[None]).transpose(2, 0, 1)) < POST_GAP_M
    while len(quick) < count and open_.any():
        k = int(np.argmax(np.where(open_, new.sum(axis=1), -1)))
        quick.append(k)
        open_ &= ~clash[k]
        open_[k] = False
        new &= ~sees[k]
    full = [c for c in (found, quick) if len(c) == count]
    if not full:
        raise ValueError("there is not enough road for that many observation posts; use fewer vehicles or rounds")
    return max(full, key=lambda c: int(sees[c].any(axis=0).sum()))


def _share(p: Problem, here: list[tuple], spots: list[tuple]) -> list[int]:
    """For each car, the number of the spot it takes, so that the travel times add up to the least."""
    grid = Grid(replace(p, drones=[replace(d, start=a, goal=a) for d, a in zip(p.drones, here, strict=True)]))
    time_to = np.array(
        [[grid.times_from(grid.vertex(d.start), d)[grid.vertex(q)] for q in spots] for d in grid.p.drones]
    )
    return linear_sum_assignment(np.where(np.isfinite(time_to), time_to, 1e6))[1].tolist()


def _whole_missions(out: Survey, posts: np.ndarray, sees: np.ndarray, chosen: list[int], rounds, dwell_s, tell) -> None:
    """Every car's stops and way home as one trip; fills in the plan and the posts."""
    p, began = out.problem, time.perf_counter()
    grid = Grid(p)
    stops: dict[str, list[int]] = {d.id: [] for d in p.drones}
    here, left = [d.start for d in p.drones], list(chosen)
    for _ in range(rounds):
        spots = [(float(posts[i][0]), float(posts[i][1]), 0.0) for i in left]
        pick = _share(p, here, spots)
        for d, k in zip(p.drones, pick, strict=True):
            stops[d.id].append(left[k])
        here = [spots[k] for k in pick]
        left = [i for k, i in enumerate(left) if k not in pick]
    tell("journeys", stops=rounds, cars=len(p.drones))
    missions = []
    for d in p.drones:
        at = [grid.vertex((float(posts[i][0]), float(posts[i][1]), 0.0)) for i in stops[d.id]]
        missions.append(Mission(d, [[(str(r), v, v) for r, v in enumerate(at, 1)]], dwell_s))
    shared = time.perf_counter()
    got = plan_and_repair(grid, missions, seed=p.seed, emit=tell)
    out.plan.stats = {
        "expanded": got.expanded,
        "assign_s": shared - began,
        "path_s": time.perf_counter() - shared,
        "first": got.first,
        "rounds": got.rounds,
    }
    if got.reason:
        out.plan.reason = got.reason
        return
    for d in p.drones:
        trip = got.trips[d.id]
        out.plan.paths[d.id] = trip.path
        for name, begin, end in trip.services:
            i = stops[d.id][int(name) - 1]
            x, y = map(float, posts[i])
            out.posts.append(Post(d.id, int(name), x, y, begin, end, np.flatnonzero(sees[i]).tolist()))
    out.plan.status = "solved"
    ends = [v[-1][0] for v in out.plan.paths.values()]
    out.plan.stats.update(makespan_s=max(ends), sum_of_costs_s=sum(ends))
    out.coverage_pct = round(sees[chosen].any(axis=0).sum() / len(out.ground) * 100, 1)


def survey(
    p: Problem,
    rounds: int = 1,
    dwell_s: float = 5.0,
    range_m: float = 0.6,
    method: str = "sipp",
    flow_limit_s: float = 20.0,
    emit: Callable[..., None] | None = None,
) -> Survey:
    """Plan the whole mission. The returned plan has status "failed" and a reason if any trip cannot be planned."""
    tell = emit or (lambda kind, **details: None)
    if not p.roads_wkt or p.lanes:
        raise ValueError("observation missions need flying cars and roads")
    if rounds < 1 or dwell_s < 0 or range_m <= 0:
        raise ValueError("rounds, observation time and camera range must be positive")
    home = [d.start for d in p.drones]
    whole = replace(p, drones=[replace(d, goal=d.start) for d in p.drones])
    whole.check()
    posts, ground, sees = visibility(whole, range_m)
    chosen = choose_posts(posts, sees, rounds * len(p.drones))
    tell("posts", posts=[posts[i].tolist() for i in chosen], cells=int(sees[chosen].any(axis=0).sum()))

    out = Survey(whole, Plan(p.name, method, "failed"), [tuple(q) for q in ground.tolist()], [], range_m, 0.0, 0.0)
    out.possible_pct = round(sees.any(axis=0).sum() / len(ground) * 100, 1)
    if method == "dtapp":
        _whole_missions(out, posts, sees, chosen, rounds, dwell_s, tell)
        return out
    paths = {d.id: [(0.0, *d.start)] for d in p.drones}
    here, clock, left = home, 0.0, list(chosen)
    stats = {"expanded": 0, "assign_s": 0.0, "path_s": 0.0}
    for r in range(1, rounds + 2):
        if r <= rounds:
            spots = [(float(posts[i][0]), float(posts[i][1]), 0.0) for i in left]
            pick = _share(p, here, spots)
            there = [spots[k] for k in pick]
            ids = [left[k] for k in pick]
            left = [i for i in left if i not in ids]
        else:
            there, ids = home, []
        tell("trip", number=r, trips=rounds + 1, home=r > rounds)
        trip = replace(
            p,
            name=f"{p.name}-trip{r}",
            drones=[replace(d, start=a, goal=b) for d, a, b in zip(p.drones, here, there, strict=True)],
        )
        many = len(p.drones) > 10
        plan = solve(trip, method, flow_limit_s=flow_limit_s, orders=12 if many else 4, first=many, emit=emit)
        for k in stats:
            stats[k] += plan.stats.get(k, 0)
        if plan.status != "solved":
            out.plan.reason = f"trip {r} of {rounds + 1}: {plan.reason}"
            out.plan.stats = stats
            return out
        arrived = clock + plan.stats["makespan_s"]
        for d, spot, i in zip(p.drones, there, ids or [None] * len(there), strict=True):
            path = paths[d.id]
            for t, *q in plan.paths[d.id][1:]:
                path.append((clock + t, *q))
            if i is None:
                continue
            begin, end = path[-1][0], arrived + dwell_s
            path.append((end, *spot))
            out.posts.append(Post(d.id, r, spot[0], spot[1], begin, end, np.flatnonzero(sees[i]).tolist()))
        here, clock = there, arrived + (dwell_s if ids else 0.0)
    # waiting at home needs no waypoint of its own, but identical neighbours in time would confuse readers
    out.plan.paths = {k: [w for i, w in enumerate(v) if i == 0 or w[0] > v[i - 1][0]] for k, v in paths.items()}
    out.plan.status = "solved"
    ends = [v[-1][0] for v in out.plan.paths.values()]
    out.plan.stats = {**stats, "makespan_s": max(ends), "sum_of_costs_s": sum(ends)}
    seen = np.unique(np.concatenate([post.sees for post in out.posts]))
    out.coverage_pct = round(len(seen) / len(ground) * 100, 1)
    return out
