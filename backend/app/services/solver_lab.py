"""Runs the solver on generated test problems for the 3D MAPF Solver screen. Stores nothing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from itertools import pairwise

import shapely

from app.schemas import LabRequest
from app.services.team_plan import TeamPlanError
from app.swarm import scenarios
from app.swarm.city import City, generate
from app.swarm.city_check import check_city
from app.swarm.dtapp import plan_city
from app.swarm.model import Problem
from app.swarm.observe import survey
from app.swarm.solver import solve
from app.swarm.validate import validate


def _rings(wkt: str) -> list[list[list[list[float]]]]:
    """Polygons as rings of [x, y]; the first ring is the outline, the others are holes."""
    g = shapely.from_wkt(wkt)
    return [
        [[[round(x, 3), round(y, 3)] for x, y in ring.coords] for ring in (p.exterior, *p.interiors)]
        for p in getattr(g, "geoms", [g])
    ]


def scene(p: Problem) -> dict:
    return {
        "width": p.cols * p.cell_m,
        "height": p.rows * p.cell_m,
        "cell_m": p.cell_m,
        "levels_m": p.levels_m,
        "sep_h_m": p.sep_h_m,
        "sep_v_m": p.sep_v_m,
        "roads": _rings(p.roads_wkt) if p.roads_wkt else [],
        "obstacles": [
            {"name": o.name, "top_m": o.top_m, "air_only": o.base_m > 0, "rings": _rings(o.wkt)} for o in p.obstacles
        ],
        "lanes": {ln.id: [list(ln.a[:2]), list(ln.b[:2])] for ln in p.lanes},
        "drones": [
            {"id": d.id, "start": list(d.start), "goal": list(d.end), "drives": d.drive_mps > 0} for d in p.drones
        ],
    }


def _box(low: tuple, high: tuple) -> list:
    (x0, y0, _), (x1, y1, _) = low, high
    return [[[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]]


def city_scene(c: City) -> dict:
    boxes = [c.bounds(b) for b in c.buildings]
    return {
        "width": c.nx * c.cell_m,
        "height": c.ny * c.cell_m,
        "cell_m": c.cell_m,
        "levels_m": [k * c.cell_m for k in range(c.nz)],
        "sep_h_m": 0.0,  # not used here: the distance to keep depends on the size of the two drones
        "sep_v_m": 0.0,
        "gap_m": c.gap_m,
        "roads": [],
        "obstacles": [
            {"name": f"Building {k + 1}", "top_m": high[2], "air_only": False, "rings": _box(low, high)}
            for k, (low, high) in enumerate(boxes)
        ],
        "hubs": [_box(*c.bounds(b)) for b in c.hubs],
        "zones": [
            {
                "name": z.name,
                "from_s": z.from_s,
                "until_s": z.until_s,
                "top_m": c.bounds(z.box)[1][2],
                "rings": _box(*c.bounds(z.box)),
            }
            for z in c.zones
        ],
        "lanes": {},
        "drones": [
            {
                "id": d.id,
                "start": list(c.point(d.hub)),
                "goal": list(c.point(d.goal)),
                "drives": False,
                "radius_m": d.radius_m,
                "kind": d.kind,
            }
            for d in c.couriers
        ],
    }


def run_city(body: LabRequest, emit: Callable[[dict], None]) -> dict:
    def forward(kind: str, **d) -> None:
        if d.get("path"):
            d["path"] = [[round(x, 3) for x in w] for w in d["path"]]
        if "paths" in d:
            d["paths"] = {k: [[round(x, 3) for x in w] for w in v] for k, v in d["paths"].items()}
        emit({"kind": kind, **d})

    try:
        city = generate(body.drones, body.seed, body.zones)
        emit({"kind": "scene", "scene": city_scene(city)})
        plan = plan_city(city, body.method, seed=body.seed, emit=forward)
    except ValueError as exc:
        raise TeamPlanError(str(exc)[:1].upper() + str(exc)[1:]) from exc
    if plan.status == "failed":
        hint = ". The DTAPP-IICR planner can repair such cases" if body.method == "pp" else ""
        raise TeamPlanError(f"No conflict-free plan was found: {plan.reason}{hint}")
    rep = check_city(city, plan.paths)
    emit({"kind": "checked", "ok": rep.ok, "min_separation_m": rep.min_gap_m, "problems": rep.problems[:5]})
    out, energy = [], 0.0
    for d in city.couriers:
        path = plan.paths[d.id]
        leaves = next(a[0] for a, b in pairwise(path) if a[1:] != b[1:])
        used = d.power_w * (path[-1][0] - leaves) / 3600
        energy += used
        out.append(
            {
                "id": d.id,
                "path": [[round(x, 3) for x in w] for w in path],
                "battery_used_pct": round(used / d.battery_wh * 100, 1),
                "driving_s": 0.0,
                "flying_s": round(path[-1][0] - leaves, 1),
            }
        )
    return {
        "duration_s": max(p[-1][0] for p in plan.paths.values()),
        "energy_wh": round(energy, 3),
        "proven_optimal": None,
        "clock_step_s": None,
        "observe": None,
        "city": {
            # what the paper minimises: from being ready to being back, added up over all drones
            "total_time_s": round(sum(plan.paths[d.id][-1][0] - d.ready_s for d in city.couriers), 1),
            "first_conflicts": plan.stats.get("first"),
            "repair_rounds": plan.stats.get("rounds", 0),
        },
        "repair": None,
        "drones": out,
        "check": {"ok": rep.ok, "conflicts": rep.conflicts, "min_separation_m": rep.min_gap_m},
        "states": plan.stats["states"],
        "solve_s": round(plan.stats["plan_s"], 2),
    }


def run_lab(body: LabRequest, emit: Callable[[dict], None]) -> dict:
    if body.scenario == "city":
        return run_city(body, emit)
    n, seed = body.drones, body.seed
    flying_cars = body.scenario in ("observe", "town")
    busy = body.scenario == "busy"

    most = 250 if n <= 10 else 40  # search points sent to the screen per vehicle

    def forward(kind: str, **d) -> None:
        if kind in ("searched", "considered"):
            seen = d["seen"]
            d.setdefault("states", len(seen))
            d["seen"] = [[round(x, 3) for x in q] for q in seen[:: max(1, len(seen) // most)]]
        if d.get("path"):
            d["path"] = [[round(x, 3) for x in w] for w in d["path"]]
        if "paths" in d:
            d["paths"] = {k: [[round(x, 3) for x in w] for w in v] for k, v in d["paths"].items()}
        emit({"kind": kind, **d})

    # a finer clock wastes less time to rounding, but only small teams can be solved that way
    many = n > 10
    options = {"flow_limit_s": 20.0, "emit": forward, "method": body.method}
    try:
        if busy:
            # one clock and one rule for every planner, so that their results can be compared
            p = scenarios.busy_town(n, seed, body.energy_weight, clock_s=0.5)
        elif flying_cars:
            p = scenarios.town(n, seed, body.energy_weight, one_base=body.scenario == "observe", rounds=body.rounds)
        else:
            p = getattr(scenarios, body.scenario)(n, seed)
        found = None
        if body.scenario == "observe":
            emit({"kind": "scene", "scene": {**scene(p), "mission": body.scenario}})
            found = survey(p, body.rounds, **options)
            p, plan = found.problem, found.plan
        else:
            emit({"kind": "scene", "scene": {**scene(p), "mission": body.scenario}})
            # large fleets: the first safe order is enough, and lanes are shared in equal blocks, not by the ILP
            options.update(orders=12 if many else 4, first=many, assignment="split" if many else "ilp")
            options.update(flow_finer=2 if n <= 5 else 1, rule="places" if busy else "distance")
            plan = solve(p, ilp_nodes=500, **options)
    except ValueError as exc:
        raise TeamPlanError(str(exc)[:1].upper() + str(exc)[1:]) from exc
    if plan.status == "failed":
        raise TeamPlanError(f"No conflict-free plan was found: {plan.reason}")
    rep = validate(p, plan)
    emit({"kind": "checked", "ok": rep.ok, "min_separation_m": rep.min_separation_m, "problems": rep.problems[:5]})
    out = []
    for d in p.drones:
        path = plan.paths[d.id]
        modes = {"driving_s": 0.0, "flying_s": 0.0}
        for a, b in pairwise(path):
            if max(a[3], b[3]) > 0:
                modes["flying_s"] += b[0] - a[0]
            elif a[1:3] != b[1:3]:
                modes["driving_s"] += b[0] - a[0]
        out.append(
            {
                "id": d.id,
                "path": [[round(x, 3) for x in w] for w in path],
                "battery_used_pct": round(rep.energy_wh[d.id] / d.battery_wh * 100, 1),
                **{k: round(v, 1) for k, v in modes.items()},
            }
        )
    return {
        "duration_s": plan.stats["makespan_s"],
        "energy_wh": round(sum(rep.energy_wh.values()), 3),
        # only the all-at-once ILP can prove that its plan is the cheapest one (for its clock steps)
        "proven_optimal": (plan.stats.get("flow") or {}).get("optimal"),
        "clock_step_s": (plan.stats.get("flow") or {}).get("step_s"),
        "observe": {
            "range_m": found.range_m,
            "cell_m": p.cell_m,
            "ground": [[round(x, 3), round(y, 3)] for x, y in found.ground],
            "posts": [asdict(post) for post in found.posts],
            "coverage_pct": found.coverage_pct,
        }
        if found
        else None,
        "repair": {"first_conflicts": plan.stats["first"], "rounds": plan.stats["rounds"]}
        if body.method == "dtapp"
        else None,
        "drones": out,
        # a comparison run without coordination is shown on purpose with its conflicts
        "check": {"ok": rep.ok, "conflicts": rep.conflicts, "min_separation_m": rep.min_separation_m},
        "states": plan.stats["expanded"],
        "solve_s": round(plan.stats["assign_s"] + plan.stats["path_s"], 2),
    }
