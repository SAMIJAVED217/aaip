"""Command line for experiments.

python -m app.swarm demo --drones 3 --out plan.json      solve and check one example site
python -m app.swarm solve problem.json --out plan.json   solve and check a problem file
python -m app.swarm check problem.json plan.json         check a plan made by any solver
python -m app.swarm bench --family site --drones 2 4 6 --seeds 5 --out results.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from app.swarm import scenarios
from app.swarm.model import Plan, Problem
from app.swarm.solver import METHODS, solve
from app.swarm.validate import validate


def _run(job: tuple) -> dict:
    family, n, seed, method, assignment, step, orders = job
    if family in ("site", "crossing", "town"):
        p = getattr(scenarios, family)(n, seed)
    else:
        path = Path(family)
        p = scenarios.movingai(path.read_text(encoding="utf-8"), n, seed, path.stem)
    began = time.perf_counter()
    plan = solve(p, method, assignment, orders=orders, astar_step_s=step)
    took = time.perf_counter() - began
    rep = validate(p, plan)
    return {
        "problem": p.name, "drones": n, "seed": seed, "method": method, "assignment": assignment,
        "status": plan.status, "reason": plan.reason, "valid": rep.ok, "conflicts": rep.conflicts,
        "lanes": len(p.lanes), "covered": rep.lanes_covered, "min_separation_m": rep.min_separation_m,
        "energy_wh": sum(rep.energy_wh.values()), "runtime_s": took, **{k: v for k, v in plan.stats.items() if isinstance(v, (int, float))},
    }  # fmt: skip


def bench(a: argparse.Namespace) -> int:
    if len(set(a.drones)) != len(a.drones) or a.seeds < 1:
        raise SystemExit("--drones must not repeat and --seeds must be at least 1")
    variants = [(m, "ilp") for m in a.methods]
    if a.family == "site" and "sipp" in a.methods:
        variants.append(("sipp", "split"))
    jobs = [(a.family, n, s, m, g, a.step, a.orders) for n in a.drones for s in range(a.seeds) for m, g in variants]
    if a.workers > 1:
        with ProcessPoolExecutor(a.workers) as pool:
            rows = list(pool.map(_run, jobs))
    else:
        rows = [_run(j) for j in jobs]
    print(
        f"{'drones':>6} {'method':<18} {'safe':>7} {'conflicts':>9} {'finish s':>9} {'total s':>9} {'states':>8} {'time s':>7}"
    )
    for n in a.drones:
        group = [r for r in rows if r["drones"] == n]
        # Finish times are only comparable on problems that every conflict-aware method solved in full.
        aware = [r for r in group if r["method"] != "independent"]
        shared = {
            s for s in range(a.seeds) if all(r["valid"] and r["status"] == "solved" for r in aware if r["seed"] == s)
        }
        for m, g in variants:
            mine = [r for r in group if (r["method"], r["assignment"]) == (m, g)]
            both = [r for r in mine if r["seed"] in shared]

            def avg(key: str, rs: list = both) -> str:
                return f"{statistics.mean(r[key] for r in rs):.1f}" if rs and all(key in r for r in rs) else "-"

            safe = sum(r["valid"] and r["status"] == "solved" for r in mine)
            name = m if g == "ilp" else f"{m} + {g}"
            print(
                f"{n:>6} {name:<18} {safe:>3}/{len(mine):<3} {sum(r['conflicts'] for r in mine):>9} "
                f"{avg('makespan_s'):>9} {avg('sum_of_costs_s'):>9} {avg('expanded', mine):>8} {avg('runtime_s', mine):>7}"
            )
        print(
            f"{'':>6} finish and total averaged over the {len(shared)} of {a.seeds} problems all planners solved in full"
        )
    if a.out:
        settings = {k: v for k, v in vars(a).items() if k != "run"}
        Path(a.out).write_text(json.dumps({"settings": settings, "runs": rows}, indent=1), encoding="utf-8")
    return 0


def _one(p: Problem, a: argparse.Namespace) -> int:
    plan = solve(p, a.method, a.assignment)
    rep = validate(p, plan)
    if a.out:
        Path(a.out).write_text(plan.to_json(), encoding="utf-8")
    summary = {k: v for k, v in plan.stats.items() if k != "assignment"}
    print(json.dumps({"status": plan.status, "reason": plan.reason, "assignment": plan.assignment,
                      "unassigned": plan.unassigned, "stats": summary, "check": rep.as_dict()}, indent=1))  # fmt: skip
    return 0 if rep.ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m app.swarm", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = ap.add_subparsers(required=True)
    for name in ("demo", "solve"):
        s = sub.add_parser(name)
        if name == "demo":
            s.add_argument("--drones", type=int, default=3)
            s.add_argument("--family", choices=("site", "crossing", "town"), default="site")
            s.add_argument("--seed", type=int, default=0)
            s.add_argument("--problem-out")
        else:
            s.add_argument("problem")
        s.add_argument("--method", choices=METHODS, default="sipp")
        s.add_argument("--assignment", choices=("ilp", "split"), default="ilp")
        s.add_argument("--out")
        s.set_defaults(run=name)
    s = sub.add_parser("check")
    s.add_argument("problem")
    s.add_argument("plan")
    s.set_defaults(run="check")
    s = sub.add_parser("bench")
    s.add_argument(
        "--family", default="site", help="site, crossing, town (flying cars), or the path of a MovingAI .map file"
    )
    s.add_argument("--drones", type=int, nargs="+", default=[2, 4, 6])
    s.add_argument("--seeds", type=int, default=5)
    s.add_argument("--methods", nargs="+", choices=METHODS, default=["sipp", "astar", "independent"])
    s.add_argument("--orders", type=int, default=4, help="priority orders tried per problem")
    s.add_argument("--step", type=float, default=1.0, help="clock step of the A* comparison, seconds")
    s.add_argument("--workers", type=int, default=1, help="more is faster but makes the measured times less exact")
    s.add_argument("--out")
    s.set_defaults(run="bench")
    a = ap.parse_args(argv)
    if a.run == "bench":
        return bench(a)
    if a.run == "check":
        p = Problem.from_json(Path(a.problem).read_text(encoding="utf-8"))
        rep = validate(p, Plan.from_json(Path(a.plan).read_text(encoding="utf-8")))
        print(json.dumps(rep.as_dict(), indent=1))
        return 0 if rep.ok else 1
    if a.run == "demo":
        p = getattr(scenarios, a.family)(a.drones, a.seed)
        if a.problem_out:
            Path(a.problem_out).write_text(p.to_json(), encoding="utf-8")
        return _one(p, a)
    return _one(Problem.from_json(Path(a.problem).read_text(encoding="utf-8")), a)


if __name__ == "__main__":
    sys.exit(main())
