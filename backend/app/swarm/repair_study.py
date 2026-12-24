"""Compare DTAPP-IICR with the other planners in the flying-car, survey and observation missions.

Every plan is examined by the independent checker, and the settings are those of the 3D MAPF Solver screen.

    python -m app.swarm.repair_study --out study.csv
"""

from __future__ import annotations

import argparse
import csv
import time
from multiprocessing import Pool

from app.swarm import scenarios
from app.swarm.grid import Grid
from app.swarm.observe import survey
from app.swarm.solver import solve, total_cost
from app.swarm.validate import validate

FIELDS = [
    "mission", "vehicles", "seed", "planner", "status", "safe", "proven", "cost", "total_time_s", "finish_s",
    "energy_wh", "first", "rounds", "plan_s", "reason",
]  # fmt: skip


def trial(job: tuple) -> dict:
    mission, n, seed, planner = job
    many, began = n > 10, time.perf_counter()
    if mission == "observe":
        got = survey(scenarios.town(n, seed, 0.8, one_base=True, rounds=2), 2, method=planner)
        p, plan = got.problem, got.plan
    else:
        if mission == "busy":
            p = scenarios.busy_town(n, seed, 0.8, clock_s=0.5)
        else:
            p = scenarios.town(n, seed, 0.8) if mission == "town" else scenarios.site(n, seed)
        plan = solve(
            p, planner, "split" if many else "ilp", orders=12 if many else 4, first=many, ilp_nodes=500,
            flow_limit_s=20.0, flow_finer=2 if n <= 5 else 1, rule="places" if mission == "busy" else "distance",
        )  # fmt: skip
    row = {"mission": mission, "vehicles": n, "seed": seed, "planner": planner, "status": plan.status}
    row.update(plan_s=round(time.perf_counter() - began, 2), reason=plan.reason or "")
    row.update(first=plan.stats.get("first", ""), rounds=plan.stats.get("rounds", ""))
    row["proven"] = (plan.stats.get("flow") or {}).get("optimal", "")
    if plan.paths:
        rep = validate(p, plan)
        row.update(
            safe=rep.ok,
            cost=round(total_cost(Grid(p), plan.paths), 3) if p.roads_wkt else "",
            total_time_s=round(plan.stats["sum_of_costs_s"], 1),
            finish_s=round(plan.stats["makespan_s"], 1),
            energy_wh=round(sum(rep.energy_wh.values()), 4),
        )
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--missions", nargs="+", default=["busy", "town", "site", "observe"])
    ap.add_argument("--vehicles", type=int, nargs="+", default=[4, 20, 80])
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--planners", nargs="+", default=["dtapp", "sipp", "ilp"], help="the ILP runs on up to 8 cars")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    jobs = [
        (m, n, s, k)
        for n in a.vehicles
        for m in a.missions
        for s in range(a.seeds)
        for k in a.planners
        if k != "ilp" or (m in ("busy", "town") and n <= 8)
    ]
    with open(a.out, "w", newline="", encoding="utf-8") as fh, Pool(a.workers) as pool:
        writer = csv.DictWriter(fh, FIELDS)
        writer.writeheader()
        for row in pool.imap_unordered(trial, jobs):
            writer.writerow(row)
            fh.flush()


if __name__ == "__main__":
    main()
