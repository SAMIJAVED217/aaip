"""Comparison of DTAPP-IICR and priority planning on larger and more crowded cities.

python -m app.swarm.city_study --set crowd --seeds 10 --limit 60 --workers 4 --out crowd.csv
"""

from __future__ import annotations

import argparse
import csv
import time
from multiprocessing import Pool

from app.swarm.city import generate
from app.swarm.city_check import check_city
from app.swarm.dtapp import plan_city

# name: drones, side in cells, layers of air, hubs, departure window in seconds, zones, must leave on time
SETS = {
    "size": {
        "100 drones": (100, 60, 10, 3, 70.0, 2),
        "200 drones": (200, 80, 10, 6, 70.0, 4),
        "300 drones": (300, 100, 10, 9, 70.0, 6),
    },
    "crowd": {
        "normal": (100, 60, 10, 3, 70.0, 2),
        "short window": (100, 60, 10, 3, 20.0, 2),
        "all at once": (100, 60, 10, 3, 0.0, 2),
        "low ceiling": (100, 60, 5, 3, 20.0, 2),
        "very low ceiling": (100, 60, 4, 3, 0.0, 2),
    },
    "on time": {
        "normal": (100, 60, 10, 3, 70.0, 2, True),
        "short window": (100, 60, 10, 3, 20.0, 2, True),
        "all at once": (100, 60, 10, 3, 0.0, 2, True),
        "low ceiling": (100, 60, 5, 3, 20.0, 2, True),
        "very low ceiling": (100, 60, 4, 3, 0.0, 2, True),
        "200 drones": (200, 80, 10, 6, 70.0, 4, True),
    },
}
# pp plans once, by departure time; pp-retry goes on with random orders until one works or the time is up
# dtapp starts with plans that ignore the others; dtapp-aware avoids earlier drones from the start
PLANNERS = {"dtapp": ("dtapp", True), "dtapp-aware": ("dtapp", False), "pp": ("pp", True), "pp-retry": ("pp", True)}
FIELDS = [
    "case",
    "drones",
    "seed",
    "planner",
    "status",
    "safe",
    "plan_s",
    "tries",
    "first",
    "rounds",
    "total_time_s",
    "reason",
]


def trial(job: tuple) -> dict:
    case, args, seed, planner, limit = job
    n, side, layers, hubs, window, zones, *on_time = args
    city = generate(n, seed, zones, side, layers, hubs, window, bool(on_time))
    method, alone = PLANNERS[planner]
    plan = plan_city(city, method, seed=seed, limit_s=limit, alone_first=alone)
    tries, spent = 1, plan.stats["plan_s"]
    while planner == "pp-retry" and plan.status == "failed" and spent < limit:
        plan = plan_city(city, method, seed=1000 * seed + tries, limit_s=limit - spent, any_order=True)
        tries, spent = tries + 1, spent + plan.stats["plan_s"]
    solved = plan.status == "solved"
    return {
        "case": case,
        "drones": n,
        "seed": seed,
        "planner": planner,
        "status": plan.status,
        "safe": check_city(city, plan.paths).ok if solved else "",
        "plan_s": round(spent, 2),
        "tries": tries,
        "first": plan.stats.get("first", ""),
        "rounds": plan.stats.get("rounds", ""),
        "total_time_s": round(sum(plan.paths[c.id][-1][0] - c.ready_s for c in city.couriers), 1) if solved else "",
        "reason": plan.reason,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--set", choices=SETS, default="crowd")
    ap.add_argument("--cases", nargs="*")
    ap.add_argument("--first-seed", type=int, default=1)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--limit", type=float, default=60.0)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--planners", nargs="*", default=list(PLANNERS), choices=PLANNERS)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    seeds = range(a.first_seed, a.first_seed + a.seeds)
    cases = {k: v for k, v in SETS[a.set].items() if not a.cases or k in a.cases}
    jobs = [(k, v, s, p, a.limit) for s in seeds for k, v in cases.items() for p in a.planners]
    began = time.perf_counter()
    with open(a.out, "w", newline="", encoding="utf-8") as f, Pool(a.workers, maxtasksperchild=4) as pool:
        out = csv.DictWriter(f, FIELDS)
        out.writeheader()
        for row in pool.imap_unordered(trial, jobs):
            out.writerow(row)
            f.flush()
            print(*row.values(), sep=" | ", flush=True)
    print(f"{len(jobs)} runs in {time.perf_counter() - began:.0f} s")


if __name__ == "__main__":
    main()
