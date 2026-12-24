"""Puts the two stages together and reports honestly when no plan is found."""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable
from dataclasses import replace

from app.swarm import SWARM_VERSION
from app.swarm.assign import Tours, assign
from app.swarm.flow_ilp import plan_flow
from app.swarm.flycar import Places, plan_cost, search_flycar
from app.swarm.grid import Grid
from app.swarm.model import Plan, Problem
from app.swarm.repair import Mission, plan_and_repair
from app.swarm.sipp import Reservations, search
from app.swarm.validate import energy_wh

METHODS = ("sipp", "astar", "independent", "ilp", "dtapp")


def solve(
    p: Problem,
    method: str = "sipp",
    assignment: str = "ilp",
    orders: int = 4,
    astar_step_s: float = 1.0,
    max_expanded: int = 200_000,
    ilp_nodes: int = 2000,
    flow_limit_s: float = 60.0,
    flow_finer: int = 1,
    rule: str = "distance",
    first: bool = False,
    repair_limit_s: float = 60.0,
    emit: Callable[..., None] | None = None,
) -> Plan:
    """Plan every drone.

    sipp         prioritised safe-interval path planning
    astar        prioritised space-time A* with fixed clock steps (comparison)
    independent  each drone alone, ignoring the others (comparison; usually has conflicts)

    ilp          all flying cars at once as a time-expanded integer program (comparison; small teams)

    dtapp        everyone alone first, then small groups are replanned until no conflict is left (`repair.py`)

    rule: "distance" keeps the required separation; "places" allows one vehicle per place and clock step, which is
    what the ILP always uses. flow_finer: ILP clock steps per shortest move, if the problem sets no clock.

    first: stop at the first order that works instead of comparing all of them.

    emit(kind, **details) is called as work progresses, so that a screen can show it live.
    """
    tell = emit or (lambda kind, **details: None)
    if method not in METHODS or assignment not in ("ilp", "split"):
        raise ValueError("unknown method")
    began = time.perf_counter()
    p.check()
    grid = Grid(p)
    if method == "ilp" and not p.clock_s and all(d.drive_mps for d in p.drones):
        shortest = min(t for d in p.drones for near in grid.moves(d) for _, t in near)
        p = replace(p, clock_s=shortest / flow_finer)
        grid = Grid(p)
    plan = Plan(p.name, method, "failed")
    lanes = []
    for lane in p.lanes:
        grid.vertex(lane.a), grid.vertex(lane.b)  # off-grid lanes are input errors
        if grid.line_free(lane.a, lane.b):
            lanes.append(lane)
        else:
            plan.unassigned[lane.id] = "crosses a closed area"
    tell("grid", vertices=grid.n, lanes=[ln.id for ln in lanes])
    tours = Tours(grid, lanes)
    legs, unflown, info = assign(tours, [ln.id for ln in lanes], p.drones, assignment, ilp_nodes)
    plan.unassigned.update(unflown)
    plan.assignment = {k: [m for m, _, _ in v] for k, v in legs.items()}
    assigned_at = time.perf_counter()
    tell("assigned", assignment=plan.assignment, unassigned=plan.unassigned, info=info)

    if method == "ilp":
        # a quick one-by-one plan under the same rule: the optimum cannot cost more, and it is there if time runs out
        quick = solve(p, "sipp", orders=20, rule="places") if all(d.drive_mps for d in p.drones) else None
        bound = math.inf
        if quick and quick.paths:
            alone = (search_flycar(grid, d, Places(grid), p.energy_weight).path for d in p.drones)
            solo = dict(zip((d.id for d in p.drones), alone, strict=True))
            bound = total_cost(grid, quick.paths) - total_cost(grid, solo)
            tell("bound", extra_cost=round(bound, 4))
        got = plan_flow(grid, flow_limit_s, tell, bound=max(0.0, bound))
        if quick and quick.paths and not got.info.get("optimal"):
            if got.paths is None or total_cost(grid, quick.paths) < total_cost(grid, got.paths):
                got.paths = quick.paths
                got.info.update(optimal=False, extra_cost=round(bound, 4), fallback="sipp")
        if got.paths is None:
            plan.reason = got.reason
        else:
            for name, path in got.paths.items():
                tell("searched", drone=name, seen=[], path=path, reason=None)
            ends = [path[-1][0] for path in got.paths.values()]
            plan.paths, plan.status = got.paths, "solved"
            plan.stats.update(makespan_s=max(ends), sum_of_costs_s=sum(ends))
        plan.stats.update(
            version=SWARM_VERSION,
            assignment=info,
            flow=got.info,
            orders_tried=0,
            orders_failed=0,
            expanded=0,
            assign_s=assigned_at - began,
            path_s=time.perf_counter() - assigned_at,
        )
        return plan

    if method == "dtapp":
        ways = {k: [v, [(m, b, a) for m, a, b in v[::-1]]] if v else [v] for k, v in legs.items()}
        got = plan_and_repair(grid, [Mission(d, ways[d.id]) for d in p.drones], rule, p.seed, repair_limit_s, tell)
        if got.reason:
            plan.reason = got.reason
        else:
            plan.paths = {d.id: got.trips[d.id].path for d in p.drones}
            plan.assignment = {d.id: [m for m, _, _ in got.trips[d.id].services] for d in p.drones}
            plan.status = "partial" if plan.unassigned else "solved"
            ends = [path[-1][0] for path in plan.paths.values()]
            plan.stats.update(makespan_s=max(ends), sum_of_costs_s=sum(ends))
        plan.stats.update(
            version=SWARM_VERSION,
            assignment=info,
            first=got.first,
            rounds=got.rounds,
            expanded=got.expanded,
            assign_s=assigned_at - began,
            path_s=time.perf_counter() - assigned_at,
        )
        return plan

    length = {d.id: tours.orient([m for m, _, _ in legs[d.id]], d)[0] for d in p.drones}
    rng = random.Random(p.seed)
    order = sorted(p.drones, key=lambda d: (-length[d.id], d.id))  # longest mission first
    cars = all(d.drive_mps for d in p.drones)
    tried, best, reasons, expanded = set(), None, [], 0
    for _ in range(1 if method == "independent" else orders):
        key = tuple(d.id for d in order)
        if key not in tried:
            tried.add(key)
            tell("order", number=len(tried), drones=list(key))
            got, why, used = _one_order(grid, order, legs, method, astar_step_s, max_expanded, tell, rule)
            expanded += used
            if got is None:
                reasons.append(why)
                tell("order_failed", number=len(tried), reason=why)
            else:
                ends = [path[-1][0] for path in got.values()]
                rank = max(ends), sum(ends)
                if cars:  # flying cars weigh time against energy, so the cheapest attempt wins
                    rank = (total_cost(grid, got),)
                if best is None or rank < best[0]:
                    best = rank, got, ends
                tell("order_done", number=len(tried), finish_s=max(ends), best_s=max(best[2]))
                if first:
                    break
        if first and reasons:  # whoever got stuck goes first next time
            stuck = reasons[-1].split(":")[0]
            order = sorted(order, key=lambda d: d.id != stuck)
        else:
            order = rng.sample(p.drones, len(p.drones))
    if best is None:
        plan.reason = "; ".join(dict.fromkeys(reasons))
    else:
        plan.paths = {d.id: best[1][d.id] for d in p.drones}
        plan.status = "partial" if plan.unassigned else "solved"
        plan.stats.update(makespan_s=max(best[2]), sum_of_costs_s=sum(best[2]))
    now = time.perf_counter()
    plan.stats.update(
        version=SWARM_VERSION,
        assignment=info,
        orders_tried=len(tried),
        orders_failed=len(reasons),
        expanded=expanded,
        # without lanes and conflicts nothing can finish earlier than this for the chosen tours
        makespan_floor_s=max(length.values()),
        sum_floor_s=sum(length.values()),
        assign_s=assigned_at - began,
        path_s=now - assigned_at,
    )
    return plan


def total_cost(grid: Grid, paths: dict) -> float:
    """Time and energy of all flying cars in one number, weighted as the problem asks."""
    w = grid.p.energy_weight
    return sum(plan_cost(grid, d, paths[d.id][-1][0], energy_wh(paths[d.id], d), w) for d in grid.p.drones)


def _one_order(grid: Grid, order: list, legs: dict, method: str, step_s: float, limit: int, tell, rule) -> tuple:
    done, moves, used = {}, [], 0
    for d in order:
        if rule == "places":
            res = Places(grid, [] if method == "independent" else moves)
        else:
            res = Reservations(grid.p, [] if method == "independent" else list(done.values()))
        seen: list[tuple[int, float]] = []
        if d.drive_mps and method != "astar":
            got = search_flycar(grid, d, res, grid.p.energy_weight, limit, seen)
        else:
            got = search(grid, d, legs[d.id], res, limit, step_s if method == "astar" else None, seen)
        tell("searched", drone=d.id, seen=[grid.pos[v] for v, _ in seen], path=got.path, reason=got.reason)
        used += got.expanded
        if got.path is None:
            return None, f"{d.id}: {got.reason}", used
        if energy_wh(got.path, d) > d.usable_wh:
            return None, f"{d.id}: waiting for other drones would use the battery reserve", used
        done[d.id] = got.path
        moves.append(got.moves)
    return done, None, used
