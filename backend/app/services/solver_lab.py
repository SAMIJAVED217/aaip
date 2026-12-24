"""Runs the solver on generated test problems for the Solver lab screen. Stores nothing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from itertools import pairwise

import shapely

from app.schemas import LabRequest
from app.services.team_plan import TeamPlanError
from app.swarm import scenarios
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


def run_lab(body: LabRequest, emit: Callable[[dict], None]) -> dict:
    n, seed = body.drones, body.seed
    flying_cars = body.scenario in ("observe", "town")
    busy = body.scenario == "busy"

    most = 250 if n <= 10 else 40  # search points sent to the screen per vehicle

    def forward(kind: str, **d) -> None:
        if kind in ("searched", "considered"):
            seen = d["seen"]
            d["states"] = len(seen)
            d["seen"] = [[round(x, 3) for x in q] for q in seen[:: max(1, len(seen) // most)]]
        if d.get("path"):
            d["path"] = [[round(x, 3) for x in w] for w in d["path"]]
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
            emit({"kind": "scene", "scene": scene(p)})
            found = survey(p, body.rounds, **options)
            p, plan = found.problem, found.plan
        else:
            emit({"kind": "scene", "scene": scene(p)})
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
        "drones": out,
        # a comparison run without coordination is shown on purpose with its conflicts
        "check": {"ok": rep.ok, "conflicts": rep.conflicts, "min_separation_m": rep.min_separation_m},
        "states": plan.stats["expanded"],
        "solve_s": round(plan.stats["assign_s"] + plan.stats["path_s"], 2),
    }
