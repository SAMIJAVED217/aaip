"""Repeated comparison of the two planners in the busy town, after the simulation study of Araki et al. (ICRA 2017).

Both planners get the same problems, clock steps, separation rules and cost formula. "extra" is the cost above what the
cars would pay if each had the town to itself; that part is what a planner can influence.

    python -m app.swarm.study --out study.csv
"""

from __future__ import annotations

import argparse
import csv
import os
import time
from multiprocessing import Pool, current_process

from app.swarm.flycar import search_flycar
from app.swarm.grid import Grid
from app.swarm.scenarios import busy_town
from app.swarm.sipp import Reservations
from app.swarm.solver import solve, total_cost
from app.swarm.validate import validate

FIELDS = [
    "cars", "seed", "weight", "clock_s", "planner", "status", "proven", "safe", "cost", "solo_cost", "extra",
    "energy_wh", "total_time_s", "finish_s", "flying_cars", "solo_flying_cars", "plan_s", "variables",
]  # fmt: skip
# sipp-N: the best of N priority orders, under the ILP's rule of one car per place and clock step.
# close-4: 4 orders, but cars may follow each other as closely as the required distance allows.
PLANNERS = ("sipp-1", "sipp-20", "ilp", "close-4")


def flies(path: list) -> bool:
    return any(w[3] > 0 for w in path)


def trial(job: tuple) -> list[dict]:
    cars, seed, weight, clock, limit, planners = job
    p = busy_town(cars, seed, weight, clock)
    grid = Grid(p)
    solo = {d.id: search_flycar(grid, d, Reservations(p), weight).path for d in p.drones}

    out = []
    for name in planners:
        began = time.perf_counter()
        if name == "ilp":
            plan = solve(p, "ilp", flow_limit_s=limit)
        else:
            kind, orders = name.split("-")
            plan = solve(p, "sipp", orders=int(orders), rule="places" if kind == "sipp" else "distance")
        took = time.perf_counter() - began
        flow = plan.stats.get("flow") or {}
        row = {
            "cars": cars, "seed": seed, "weight": weight, "clock_s": clock, "planner": name, "status": plan.status,
            "proven": flow.get("optimal", ""), "plan_s": round(took, 3), "variables": flow.get("variables", ""),
            "solo_cost": round(total_cost(grid, solo), 4), "solo_flying_cars": sum(map(flies, solo.values())),
        }  # fmt: skip
        if plan.paths:
            rep = validate(p, plan)
            row.update(
                safe=rep.ok,
                cost=round(total_cost(grid, plan.paths), 4),
                extra=round(total_cost(grid, plan.paths) - total_cost(grid, solo), 4),
                energy_wh=round(sum(rep.energy_wh.values()), 5),
                total_time_s=round(sum(v[-1][0] for v in plan.paths.values()), 2),
                finish_s=round(plan.stats["makespan_s"], 2),
                flying_cars=sum(map(flies, plan.paths.values())),
            )
        out.append(row)
    return out


def own_core() -> None:
    """HiGHS starts threads for every processor it may use, so trials that share processors would slow each other."""
    if hasattr(os, "sched_setaffinity"):
        cores = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cores[current_process()._identity[0] % len(cores)]})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cars", type=int, nargs="+", default=[3, 4, 5, 6])
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--weights", type=float, nargs="+", default=[0.8])
    ap.add_argument("--clock", type=float, default=0.5)
    ap.add_argument("--limit", type=float, default=60.0, help="seconds per ILP")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--planners", nargs="+", choices=PLANNERS, default=list(PLANNERS))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    jobs = [(n, s, w, a.clock, a.limit, a.planners) for n in a.cars for w in a.weights for s in range(a.trials)]
    with open(a.out, "w", newline="", encoding="utf-8") as fh, Pool(a.workers, own_core) as pool:
        writer = csv.DictWriter(fh, FIELDS)
        writer.writeheader()
        for rows in pool.imap_unordered(trial, jobs):
            writer.writerows(rows)
            fh.flush()


if __name__ == "__main__":
    main()
