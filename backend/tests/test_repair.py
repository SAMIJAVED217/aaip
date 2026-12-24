"""Plan, then repair (DTAPP-IICR) in the flying-car, survey and observation missions."""

from __future__ import annotations

import itertools
import math

import pytest

from app.swarm import scenarios
from app.swarm.grid import Grid
from app.swarm.observe import survey
from app.swarm.repair import Mission, Planner, too_close
from app.swarm.solver import solve, total_cost
from app.swarm.validate import closest, validate


@pytest.mark.parametrize("rule", ["distance", "places"])
def test_conflicts_are_found_like_the_checker_finds_them(rule):
    """Trips that ignore each other: every pair the independent checker measures as too close must be reported."""
    found = 0
    for seed in range(4):
        p = scenarios.busy_town(10, seed, 0.8, clock_s=0.5)
        grid = Grid(p)
        planner = Planner(grid, [Mission(d, [[]]) for d in p.drones], rule, 0, math.inf)
        alone = {d.id: planner.plan(d.id, planner.others({})) for d in p.drones}
        others = planner.others(alone)
        for a, b in itertools.combinations(alone, 2):
            if closest(alone[a].path, alone[b].path, p.sep_v_m) < p.sep_h_m - 0.002:
                found += 1
                assert b in too_close(grid, alone[a], others, a) and a in too_close(grid, alone[b], others, b)
    assert found > 5


@pytest.mark.parametrize("seed", range(4))
def test_crossroads_follow_the_shared_rule_and_never_beat_the_proven_optimum(seed):
    p = scenarios.busy_town(4, seed, 0.8, clock_s=0.5)
    grid = Grid(p)
    ours, best = solve(p, "dtapp", rule="places"), solve(p, "ilp", flow_limit_s=20)
    assert ours.status == "solved" and validate(p, ours).ok
    assert best.stats["flow"]["optimal"]
    assert total_cost(grid, ours.paths) >= total_cost(grid, best.paths) - 1e-6


@pytest.mark.parametrize("seed", range(3))
def test_town_is_safe_repeatable_and_repairs_real_conflicts(seed):
    p = scenarios.town(20, seed, 0.8)
    one, two = solve(p, "dtapp"), solve(p, "dtapp")
    assert one.status == "solved" and validate(p, one).ok and one.paths == two.paths
    assert one.stats["first"] > 0 and one.stats["rounds"] > 0


@pytest.mark.parametrize("seed", range(3))
def test_survey_flies_every_lane_after_the_repair(seed):
    p = scenarios.site(5, seed)
    plan = solve(p, "dtapp")
    rep = validate(p, plan)
    assert rep.ok and rep.lanes_covered == len(p.lanes)
    assert sorted(m for v in plan.assignment.values() for m in v) == sorted(ln.id for ln in p.lanes)


@pytest.mark.parametrize("cars,rounds", [(6, 1), (6, 3), (16, 2)])
def test_every_car_stops_at_its_posts_and_does_not_wait_for_the_team(cars, rounds):
    p = scenarios.town(cars, 1, 0.8, one_base=True, rounds=rounds)
    got, team = survey(p, rounds, method="dtapp"), survey(p, rounds)
    assert got.plan.status == "solved", got.plan.reason
    assert validate(got.problem, got.plan).ok
    assert len(got.posts) == cars * rounds and got.coverage_pct == team.coverage_pct
    for post in got.posts:
        assert post.end_s - post.start_s == pytest.approx(5.0)
        path = got.plan.paths[post.drone]
        for a, b in itertools.pairwise(path):
            if b[0] > post.start_s + 1e-6 and a[0] < post.end_s - 1e-6:
                assert a[1:] == pytest.approx((post.x, post.y, 0.0)) and b[1:] == pytest.approx(a[1:])
    assert got.plan.stats["sum_of_costs_s"] < team.plan.stats["sum_of_costs_s"]


def test_running_out_of_time_is_reported():
    plan = solve(scenarios.busy_town(30, 1, 0.8, clock_s=0.5), "dtapp", rule="places", repair_limit_s=0.05)
    assert plan.status == "failed" and "limit" in plan.reason and not plan.paths
