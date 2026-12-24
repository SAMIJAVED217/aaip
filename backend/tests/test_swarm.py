"""Multi-drone planner: each part is compared with a slower, simpler calculation."""

from __future__ import annotations

import itertools
import math
import random
import time
from dataclasses import replace

import numpy as np
import pytest
import shapely

import app.swarm.validate as validate_module
from app.swarm import bounded_milp, scenarios
from app.swarm.assign import Tours, assign, ilp
from app.swarm.flow_ilp import plan_flow
from app.swarm.flycar import search_flycar
from app.swarm.grid import Grid
from app.swarm.model import Drone, Lane, Obstacle, Plan, Problem, ground_speed
from app.swarm.observe import survey, visibility
from app.swarm.sipp import Reservations, search
from app.swarm.solver import solve, total_cost
from app.swarm.validate import closest, energy_wh, validate


def corridor(**kw) -> Problem:
    """Two drones swap ends of a one-cell-wide corridor; the lower level has one side pocket."""
    cells = {(x, 1) for x in range(9)} | {(4, 0)}
    walls = [
        shapely.box(x * 10, y * 10, x * 10 + 10, y * 10 + 10) for x in range(9) for y in range(3) if (x, y) not in cells
    ]
    a, b = (5.0, 15.0, 20.0), (85.0, 15.0, 20.0)
    base = {
        "levels_m": [20.0], "clearance_m": 0.0, "clearance_v_m": 0.0, "sep_h_m": 8.0, "buffer_s": 0.0,
        "drones": [Drone("A", a, b), Drone("B", b, a)], "obstacles": [Obstacle("walls", shapely.union_all(walls).wkt)],
    }  # fmt: skip
    return Problem("corridor", 9, 3, 10.0, **{**base, **kw})


def test_move_intervals_match_brute_force():
    rng = random.Random(4)
    p = Problem("x", 20, 20, 10.0, [20.0, 30.0, 40.0], [Drone("A", (5.0, 5.0, 20.0))], buffer_s=0.0)
    checked = 0
    for _ in range(60):

        def spot(near=100.0):
            return (near + rng.uniform(-30, 30), near + rng.uniform(-30, 30), rng.choice([20.0, 25.0, 30.0]))

        other = [(0.0, *spot())]
        for _ in range(3):
            other.append((other[-1][0] + rng.uniform(3, 9), *spot()))
        a, b, dur = spot(), spot(), rng.uniform(2, 6)
        res = Reservations(p, [other])
        for t in [x * 0.7 for x in range(45)]:
            mine = [(0.0, *a), (t, *a), (t + dur, *b)]
            # only the move itself: clip the other path's clock to the move
            gap = min(
                (
                    math.dist(q[:2], r[:2])
                    for u in range(121)
                    for q, r in [(_pos(mine, t + dur * u / 120), _pos(other, t + dur * u / 120))]
                    if abs(q[2] - r[2]) < p.sep_v_m
                ),
                default=math.inf,
            )
            blocked = res.depart(a, b, dur, t) != t
            if gap < p.sep_h_m - 0.01:
                assert blocked, "an unsafe departure was allowed"
                checked += 1
            if gap > p.sep_h_m * 1.04 + 0.5 and blocked:
                # the only accepted reason is a height difference right at the limit
                near = min(
                    abs(_pos(mine, t + dur * u / 120)[2] - _pos(other, t + dur * u / 120)[2]) for u in range(121)
                )
                assert near < p.sep_v_m + 0.5
        for t in [x * 0.7 for x in range(45)]:
            q, r = a, _pos(other, t)
            if abs(q[2] - r[2]) < p.sep_v_m and math.dist(q[:2], r[:2]) < p.sep_h_m - 1e-6:
                assert not any(lo <= t <= hi for lo, hi in res.safe(0, a))
                break
        res._safe.clear()
    assert checked > 100


def _pos(path, t):
    for a, b in itertools.pairwise(path):
        if t <= b[0]:
            if b[0] == a[0]:
                return b[1:]
            u = max(0.0, (t - a[0]) / (b[0] - a[0]))
            return tuple(x + u * (y - x) for x, y in zip(a[1:], b[1:], strict=True))
    return path[-1][1:]


def test_sipp_never_finishes_later_than_clock_step_search():
    solved = 0
    for seed in range(12):
        p = scenarios.crossing(5, seed, size=10)
        grid = Grid(p)
        others = []
        for d in p.drones[:-1]:
            got = search(grid, d, [], Reservations(p, others))
            if got.path:
                others.append(got.path)
        res = Reservations(p, others)
        fast = search(grid, p.drones[-1], [], res)
        slow = search(grid, p.drones[-1], [], res, step_s=0.25)
        if slow.path:
            solved += 1
            assert fast.path
            assert fast.finish_s <= slow.finish_s + 1e-6
    assert solved >= 6


def test_head_on_drones_use_the_pocket_and_ignoring_each_other_is_caught():
    p = corridor(
        drones=[Drone("A", (5.0, 15.0, 20.0), (85.0, 15.0, 20.0)), Drone("B", (55.0, 15.0, 20.0), (5.0, 15.0, 20.0))]
    )
    plan = solve(p)
    assert plan.status == "solved", plan.reason
    assert validate(p, plan).ok
    blind = validate(p, solve(p, "independent"))
    assert not blind.ok and blind.conflicts == 1


def test_known_limit_one_at_a_time_planning_misses_a_joint_solution():
    """A solution exists (one drone waits outside the pocket), but whichever drone goes first never waits."""
    p = corridor()
    plan = solve(p)
    assert plan.status == "failed" and "no conflict-free path" in plan.reason
    step = 10 / 6
    by_hand = Plan(p.name, "by hand", "solved")
    y, z = 15.0, 20.0
    into = 5 * step  # B is inside the pocket from here on
    pass_ = 10.0  # A holds at x = 5 until B is in
    by_hand.paths = {
        "A": [(0.0, 5.0, y, z), (pass_, 5.0, y, z), (pass_ + 8 * step, 85.0, y, z)],
        "B": [
            (0.0, 85.0, y, z),
            (4 * step, 45.0, y, z),
            (into, 45.0, 5.0, z),
            (30.0, 45.0, 5.0, z),
            (30.0 + step, 45.0, y, z),
            (30.0 + 5 * step, 5.0, y, z),
        ],
    }
    assert validate(p, by_hand).ok


def test_waiting_happens_on_the_pad_not_in_the_air():
    lane = Lane("L", (55.0, 95.0, 20.0), (55.0, 295.0, 20.0))
    p = Problem("wait", 12, 32, 10.0, [20.0], [Drone("A", (55.0, 5.0, 0.0))], [lane])
    grid = Grid(p)
    legs = [("L", grid.vertex(lane.a), grid.vertex(lane.b))]
    # another drone hovers over the start of the lane for one minute, then leaves the area
    other = [(0.0, 55.0, 95.0, 20.0), (60.0, 55.0, 95.0, 20.0), (75.0, 5.0, 95.0, 20.0), (80.0, 5.0, 95.0, 0.0)]
    got = search(grid, p.drones[0], legs, Reservations(p, [other]))
    alone = search(grid, p.drones[0], legs, Reservations(p))
    assert got.finish_s > alone.finish_s + 20  # it really had to wait
    assert energy_wh(got.path, p.drones[0]) == pytest.approx(energy_wh(alone.path, p.drones[0]), rel=0.02)
    assert closest(got.path, other, p.sep_v_m) >= p.sep_h_m - 1e-3


def test_no_solution_is_reported_not_invented():
    walls = [shapely.box(0, 0, 90, 10), shapely.box(0, 20, 90, 30)]  # the pocket is closed
    p = corridor(obstacles=[Obstacle("walls", shapely.union_all(walls).wkt)])
    plan = solve(p)
    assert plan.status == "failed" and plan.reason and not plan.paths
    assert not validate(p, plan).ok


@pytest.mark.parametrize("seed", range(4))
def test_site_survey_is_safe_complete_and_repeatable(seed):
    p = scenarios.site(3, seed)
    plan = solve(p)
    rep = validate(p, plan)
    assert plan.status == "solved" and rep.ok, rep.problems
    assert rep.lanes_covered == len(p.lanes)
    assert rep.min_separation_m is None or rep.min_separation_m >= p.sep_h_m - 1e-3
    again = solve(Problem.from_json(p.to_json()))
    assert again.paths == plan.paths
    assert validate(p, Plan.from_json(plan.to_json())).ok


def test_exact_order_matches_trying_everything():
    p = scenarios.site(1, 1)
    tours = Tours(Grid(p), p.lanes)
    pick = [ln.id for ln in p.lanes[2:7]]
    want = min(tours.orient(list(o), p.drones[0])[0] for o in itertools.permutations(pick))
    got, legs = tours.order(pick, p.drones[0])
    assert got == pytest.approx(want)
    assert tours.orient([m for m, _, _ in legs], p.drones[0])[0] == pytest.approx(want)


def test_ilp_matches_trying_every_assignment():
    p = scenarios.site(2, 2)
    lanes = [ln.id for ln in p.lanes[:7]]
    tours = Tours(Grid(p), p.lanes)
    share, skipped, info = ilp(tours, lanes, p.drones, [1e6, 1e6], nodes=100_000, gap=1e-4)
    assert not skipped and info["status"] == "within gap"

    def longest(shares):
        out = []
        for d, ms in zip(p.drones, shares, strict=True):
            hops = [
                min(tours.g.times_to(v, d)[w] for o in lanes if o != m for v in tours.ends[m] for w in tours.ends[o])
                for m in ms
            ]
            out.append(
                sum(tours.service_s(m, d) for m in ms)
                + sum(hops)
                + max((sum(tours.reach_s(m, d)) for m in ms), default=0)
            )
        return max(out)

    every = [
        [[m for m, b in zip(lanes, bits, strict=True) if b == k] for k in (0, 1)]
        for bits in itertools.product((0, 1), repeat=len(lanes))
    ]
    # total time only breaks ties, with a weight of 1/1000
    assert longest([share[d.id] for d in p.drones]) <= min(longest(s) for s in every) * 1.003


def test_small_batteries_leave_lanes_out_and_say_so():
    p = scenarios.site(2, 0)
    p.drones = [replace(d, battery_wh=22.0) for d in p.drones]
    plan = solve(p)
    rep = validate(p, plan)
    assert plan.status == "partial" and rep.ok, rep.problems
    assert plan.unassigned and rep.lanes_covered == len(p.lanes) - len(plan.unassigned)
    tours = Tours(Grid(p), p.lanes)
    legs, _, _ = assign(tours, [ln.id for ln in p.lanes], p.drones)
    assert all(tours.energy_wh(legs[d.id], d) <= d.usable_wh for d in p.drones)


def test_lane_through_a_closed_area_is_refused():
    p = scenarios.site(1, 0)
    p.lanes = [Lane("bad", (5.0, 155.0, 20.0), (395.0, 155.0, 20.0))]
    p.obstacles = [Obstacle("closed", shapely.box(100, 100, 200, 200).wkt)]
    plan = solve(p)
    assert plan.unassigned == {"bad": "crosses a closed area"} and plan.status == "partial"


def test_checker_catches_tampering():
    p = scenarios.site(3, 0)
    good = solve(p)
    first = p.drones[0].id

    def broken(change):
        plan = Plan.from_json(good.to_json())
        change(plan)
        return validate(p, plan)

    assert any("faster" in m for m in broken(lambda q: _scale(q, first, 0.5)).problems)
    assert any("begin" in m for m in broken(lambda q: q.paths[first].pop(0)).problems)
    assert any("not contain" in m for m in broken(lambda q: q.paths.pop(first)).problems)
    assert any("not flown" in m for m in broken(lambda q: q.paths.update({first: [q.paths[first][0]]})).problems)
    closed = Obstacle("new", shapely.box(0, 40, 400, 300).wkt)
    p2 = replace(p, obstacles=[closed])
    assert any("too close to new" in m for m in validate(p2, good).problems)
    weak = replace(p, drones=[replace(d, battery_wh=5.0) for d in p.drones])
    assert any("Wh" in m for m in validate(weak, good).problems)


def _scale(plan, name, k):
    plan.paths[name] = [(t * k, x, y, z) for t, x, y, z in plan.paths[name]]


def test_closest_approach_is_exact_and_ignores_safe_heights():
    a = [(0.0, 0.0, 0.0, 20.0), (10.0, 100.0, 0.0, 20.0)]
    b = [(0.0, 50.0, -50.0, 20.0), (10.0, 50.0, 50.0, 20.0)]
    assert closest(a, b, 8.0) == pytest.approx(0.0, abs=1e-6)
    assert closest(a, [(t, x, y, 30.0) for t, x, y, _ in b], 8.0) == math.inf
    late = closest(a, b, 8.0, shift=2.0)
    assert late == pytest.approx(math.sqrt(200))  # 20 m behind on perpendicular tracks


def test_bad_input_is_refused():
    p = scenarios.site(2, 0)
    with pytest.raises(ValueError, match="closer than the separation"):
        solve(replace(p, drones=[p.drones[0], replace(p.drones[1], start=p.drones[0].start)]))
    with pytest.raises(ValueError, match="not on the planning grid"):
        solve(replace(p, lanes=[Lane("off", (12.0, 55.0, 20.0), (12.0, 95.0, 20.0))]))
    with pytest.raises(ValueError, match="reserve"):
        solve(replace(p, drones=[replace(p.drones[0], reserve_pct=100)]))


def test_movingai_map_is_read():
    text = "type octile\nheight 6\nwidth 8\nmap\n" + "\n".join(
        ["........", "..@@....", "..@@..T.", "........", "........", "@......."]
    )
    p = scenarios.movingai(text, 4, seed=1)
    assert (p.cols, p.rows) == (8, 6)
    assert shapely.from_wkt(p.obstacles[0].wkt).area == pytest.approx(600)
    assert validate(p, solve(p)).ok


# ------------------------------------------------------------------- wind and flying cars


def test_wind_changes_times_and_plans_stay_flyable():
    p = scenarios.site(3, 1)
    calm = solve(p)
    windy = replace(p, wind_mps=(2.5, -1.5))
    plan = solve(windy)
    rep = validate(windy, plan)
    assert plan.status == "solved" and rep.ok, rep.problems
    assert plan.stats["makespan_s"] > calm.stats["makespan_s"]
    # the calm plan flies some legs faster than possible in this wind, and the checker knows it
    assert any("faster" in m for m in validate(windy, calm).problems)
    with pytest.raises(ValueError, match="wind is too strong"):
        solve(replace(p, wind_mps=(4.5, 0.0)))


def test_ground_speed_matches_the_wind_triangle():
    for ang in range(0, 360, 30):
        ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        g = ground_speed(6.0, ux, uy, (2.0, 1.0))
        assert math.hypot(g * ux - 2.0, g * uy - 1.0) == pytest.approx(6.0)


@pytest.mark.parametrize("seed", range(5))
def test_flying_cars_cross_the_town_safely(seed):
    p = scenarios.town(8, seed)
    plan = solve(p)
    rep = validate(p, plan)
    assert plan.status == "solved" and rep.ok, (plan.reason, rep.problems)
    for d in p.drones:
        crosses = (d.start[0] < 2.1) != (d.end[0] < 2.1)
        path = plan.paths[d.id]
        assert crosses == any(w[3] > 0 for w in path)  # flies only when the gap makes it necessary
        assert any(a[3] == b[3] == 0 and a[1:3] != b[1:3] for a, b in itertools.pairwise(path))  # and drives


def test_energy_weight_trades_time_for_energy():
    out = {}
    for w in (0.0, 0.9):
        p = scenarios.town(1, 3, energy_weight=w)
        plan = solve(p)
        out[w] = plan.stats["makespan_s"], validate(p, plan).energy_wh["CF1"]
    assert out[0.0][0] < out[0.9][0] and out[0.9][1] < out[0.0][1]


def test_time_only_flying_car_search_matches_plain_sipp():
    for seed in range(4):
        p = scenarios.town(4, seed, energy_weight=0.0)
        grid = Grid(p)
        for d in p.drones:
            a = search_flycar(grid, d, Reservations(p), 0.0)
            assert a.finish_s == pytest.approx(grid.times_to(grid.vertex(d.end), d)[grid.vertex(d.start)])


def test_checker_catches_driving_off_the_road_and_too_fast():
    p = scenarios.town(2, 0)
    plan = solve(p)
    name = p.drones[0].id
    fast = Plan.from_json(plan.to_json())
    _scale(fast, name, 0.6)
    assert any("faster" in m for m in validate(p, fast).problems)
    s, g = p.drones[0].start, p.drones[0].end
    straight = Plan.from_json(plan.to_json())
    straight.paths[name] = [(0.0, *s), (100.0, *g)]
    assert any("away from a road" in m for m in validate(p, straight).problems)


def test_live_events_tell_the_whole_story():
    events = []
    plan = solve(scenarios.site(2, 0), emit=lambda kind, **d: events.append((kind, d)))
    kinds = [k for k, _ in events]
    assert kinds[:3] == ["grid", "assigned", "order"] and "order_done" in kinds
    found = [d for k, d in events if k == "searched"]
    assert all(d["seen"] and d["path"] for d in found)
    assert plan.paths[found[0]["drone"]][-1][0] <= plan.stats["makespan_s"]


# ------------------------------------------------------------------- all at once, and observing


@pytest.mark.parametrize("seed", range(3))
def test_all_at_once_ilp_is_safe_and_proven_optimal(seed):
    p = scenarios.town(4, seed)
    together = solve(p, "ilp")
    rep = validate(p, together)
    assert together.status == "solved" and rep.ok, (together.reason, rep.problems)
    assert together.stats["flow"]["optimal"]
    # alone, every vehicle can take its cheapest route, so the shared optimum costs at least as much
    assert together.stats["flow"]["extra_cost"] >= 0


def test_all_at_once_ilp_matches_brute_force_slack():
    """Leaving out expensive arcs must not change the optimum."""
    p = scenarios.town(2, 1)
    grid, tell = Grid(replace(p, clock_s=0.5)), lambda *a, **k: None
    small = plan_flow(grid, 30, tell).info["extra_cost"]
    wide = plan_flow(grid, 60, tell, slack=2.0).info["extra_cost"]
    assert small == pytest.approx(wide, abs=1e-4)


def test_all_at_once_ilp_refuses_problems_it_cannot_model():
    with pytest.raises(ValueError, match="flying cars"):
        solve(scenarios.site(2, 0), "ilp")


def test_observation_mission_reaches_observes_and_returns():
    p = scenarios.town(6, 1, one_base=True)
    out = survey(p, rounds=2, dwell_s=5.0)
    # the far half can only be reached by air
    assert any(w[3] > 0 for path in out.plan.paths.values() for w in path)
    assert any(q.x > 2.1 for q in out.posts)
    rep = validate(out.problem, out.plan)
    assert out.plan.status == "solved" and rep.ok, (out.plan.reason, rep.problems)
    assert out.coverage_pct > 95
    assert len(out.posts) == 12 and len({(q.x, q.y) for q in out.posts}) == 12
    for d in out.problem.drones:
        path = out.plan.paths[d.id]
        assert path[0][1:] == path[-1][1:] == d.start
        for q in (q for q in out.posts if q.drone == d.id):
            assert q.end_s - q.start_s >= 5.0 - 1e-6
            still = [w for w in path if q.start_s - 1e-6 <= w[0] <= q.end_s + 1e-6]
            assert {w[1:] for w in still} == {(q.x, q.y, 0.0)}


def test_cameras_do_not_see_through_buildings():
    p = scenarios.town(2, 0)
    posts, ground, sees = visibility(p, 0.6)
    i, j = np.nonzero(sees)
    assert np.hypot(*(posts[i] - ground[j]).T).max() <= 0.6 + 1e-6
    block = shapely.union_all([shapely.from_wkt(o.wkt) for o in p.obstacles if o.base_m == 0])
    lines = shapely.linestrings(np.stack([posts[i], ground[j]], axis=1))
    assert not shapely.intersects(lines, block).any()
    # and some nearby ground really is hidden
    near = np.hypot(posts[:, None, 0] - ground[None, :, 0], posts[:, None, 1] - ground[None, :, 1]) <= 0.6
    assert (near & ~sees).any()


@pytest.mark.parametrize("seed", range(6))
def test_one_by_one_never_beats_the_proven_optimum_under_the_same_rule(seed):
    p = scenarios.busy_town(4, seed, 0.7, clock_s=0.5)
    grid = Grid(p)
    best = solve(p, "ilp", flow_limit_s=20)
    assert best.stats["flow"]["optimal"] and validate(p, best).ok
    for orders in (1, 12):
        plan = solve(p, "sipp", orders=orders, rule="places")
        rep = validate(p, plan)
        assert rep.ok, rep.problems
        assert total_cost(grid, plan.paths) >= total_cost(grid, best.paths) - 1e-6


def test_the_time_limit_holds_for_a_large_integer_program(monkeypatch):
    monkeypatch.setattr(bounded_milp, "GRACE_S", 1.0)
    p = scenarios.busy_town(8, 2, 0.8, clock_s=0.5)
    began = time.perf_counter()
    plan = solve(p, "ilp", flow_limit_s=4)
    assert time.perf_counter() - began < 15  # the preparation of the program is not part of the limit
    assert plan.status == "solved" and validate(p, plan).ok


@pytest.mark.parametrize("family", ["town", "busy_town", "crossing", "observe"])
def test_eighty_vehicles(family):
    if family == "observe":
        out = survey(scenarios.town(80, 3, one_base=True, rounds=1), rounds=1)
        p, plan = out.problem, out.plan
        assert out.coverage_pct > 60
    else:
        p = getattr(scenarios, family)(80, 3)
        plan = solve(p, "sipp", orders=12, first=True)
    rep = validate(p, plan)
    assert rep.ok, rep.problems[:3]
    assert len(plan.paths) == 80
    assert rep.min_separation_m >= p.sep_h_m - 1e-3


def test_the_quick_check_finds_the_same_conflicts_as_comparing_every_pair(monkeypatch):
    p = scenarios.busy_town(30, 5, clock_s=0.5)
    plan = solve(p, "independent")
    quick = validate(p, plan)
    monkeypatch.setattr(validate_module, "_far_apart", lambda *a: False)
    full = validate(p, plan)
    assert quick.conflicts == full.conflicts > 0
    assert quick.min_separation_m == full.min_separation_m and quick.problems == full.problems
