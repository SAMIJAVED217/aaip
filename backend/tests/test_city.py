"""City deliveries: the generated city, our DTAPP-IICR planner and the independent safety checker."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from app.swarm.city import LAYERS, MAX_DRONES, City, Courier, Zone, generate
from app.swarm.city_check import check_city, closest
from app.swarm.dtapp import DIRECTIONS, PRUNED, Air, Search, Traffic, plan_city


def courier(name: str, hub, goal, ready=0.0, radius=0.5, speed=5.0) -> Courier:
    return Courier(name, "small", hub, goal, ready, radius, speed, 180.0, 90.0)


def open_city(*couriers, buildings=(), zones=(), size=20) -> City:
    return City(list(couriers), list(buildings), list(zones), nx=size, ny=size)


def move(path, k, **to):
    """The path with one waypoint changed; t, x, y or z."""
    out = [list(w) for w in path]
    for axis, v in to.items():
        out[k]["txyz".index(axis)] = v
    return [tuple(w) for w in out]


@pytest.mark.parametrize("seed", range(4))
def test_generated_cities_are_usable(seed):
    c = generate(100, seed, 4)
    assert c == generate(100, seed, 4) != generate(100, seed + 1, 4)
    assert len({d.hub for d in c.couriers}) == len({d.goal for d in c.couriers}) == 100
    assert len(c.zones) == 4 and {d.kind for d in c.couriers} == {"small", "medium", "large"}
    for d in c.couriers:
        for cell in (d.hub, d.goal):
            assert not any(all(b[k] <= cell[k] < b[k + 3] for k in range(3)) for b in c.buildings)
        for z in c.zones:
            assert not all(z.box[k] <= d.hub[k] < z.box[k + 3] for k in range(3))
    with pytest.raises(ValueError):
        generate(MAX_DRONES + 1, seed)


@pytest.mark.parametrize(("n", "seed", "zones"), [(1, 0, 0), (10, 4, 2), (10, 12, 4), (40, 8, 3), (40, 2, 2)])
@pytest.mark.parametrize("alone_first", [True, False])
def test_dtapp_plans_are_safe(n, seed, zones, alone_first):
    c = generate(n, seed, zones)
    p = plan_city(c, alone_first=alone_first)
    assert p.status == "solved", p.reason
    rep = check_city(c, p.paths)
    assert rep.ok, rep.problems
    assert rep.min_gap_m is None or rep.min_gap_m >= c.gap_m - 1e-3


def test_a_hundred_drones_are_repaired():
    c, events = generate(100, 3, 2), []
    p = plan_city(c, emit=lambda kind, **d: events.append((kind, d)))
    assert p.status == "solved" and check_city(c, p.paths).ok
    assert p.stats["first"] > 10 and p.stats["rounds"] > 0
    left = [d["conflicts"] for kind, d in events if kind == "repair"]
    assert left[0] == p.stats["first"] and left[-1] == 0 and left == sorted(left, reverse=True)
    # the drones shown on the screen after the last repair are the ones in the plan
    shown = {}
    for kind, d in events:
        shown.update({d["drone"]: d["path"]} if kind == "searched" else d.get("paths", {}))
    assert shown == p.paths


def test_the_planner_counts_the_conflicts_the_checker_finds():
    """Two separate calculations of the same thing, on plans full of conflicts."""
    for seed in range(1, 5):
        c = generate(60, seed, 1)
        p = plan_city(c, "independent")
        first = plan_city(c, "dtapp").stats["first"]
        assert check_city(c, p.paths).conflicts == first > 0


def test_priority_planning_is_safe_or_gives_up():
    solved = 0
    for seed in range(1, 6):
        c = generate(30, seed, 2)
        p = plan_city(c, "pp")
        solved += p.status == "solved"
        assert p.status == "failed" or check_city(c, p.paths).ok
    assert solved >= 3


def test_same_input_same_plan():
    c = generate(30, 5, 2)
    assert plan_city(c, seed=5).paths == plan_city(c, seed=5).paths


def test_a_lone_drone_takes_the_shortest_way():
    c = open_city(courier("D1", (2, 2, 0), (12, 2, 0), speed=5.0))
    p = plan_city(c)
    # one cell up, straight on, one cell down
    way = 5.0 + 10 * 5.0 + 5.0
    assert p.paths["D1"][-1][0] == pytest.approx(2 * way / 5.0 + c.handover_s)
    assert check_city(c, p.paths).ok


def test_drones_that_meet_head_on_keep_their_distance():
    a, b = courier("D1", (2, 5, 0), (17, 5, 0)), courier("D2", (17, 6, 0), (2, 6, 0), radius=1.2)
    c = open_city(a, b)
    assert not check_city(c, plan_city(replace(c, gap_m=0.0), "independent").paths).conflicts  # passing one cell apart
    tight = open_city(courier("D1", (2, 5, 0), (17, 5, 0)), courier("D2", (17, 5, 0), (2, 5, 0), ready=0.0))
    alone = plan_city(tight, "independent")
    assert check_city(tight, alone.paths).conflicts == 1


def test_zones_close_and_open():
    d = courier("D1", (2, 10, 0), (17, 10, 0))
    wall = Zone("Wall", (8, 0, 0, 11, 20, LAYERS), 0.0, 60.0)  # from edge to edge: only waiting helps
    c = open_city(d, zones=[wall])
    p = plan_city(c)
    assert p.status == "solved" and check_city(c, p.paths).ok
    inside = [w for w in p.paths["D1"] if 40 <= w[1] <= 55]
    assert all(w[0] >= 60 for w in inside)
    # the same path is refused when the zone stays closed for longer
    late = replace(c, zones=[replace(wall, until_s=90.0)])
    assert any("Wall" in x for x in check_city(late, p.paths).problems)


def test_a_customer_inside_a_zone_is_served_after_it_opens():
    d = courier("D1", (2, 10, 0), (14, 10, 0))
    c = open_city(d, zones=[Zone("Z", (10, 6, 0, 18, 14, LAYERS), 0.0, 80.0)])
    p = plan_city(c)
    assert p.status == "solved" and check_city(c, p.paths).ok
    first_move = next(a for a, b in zip(p.paths["D1"], p.paths["D1"][1:], strict=False) if a[1:] != b[1:])
    assert first_move[0] > 50  # it waits at the hub, not in the air


def test_every_planned_move_stays_out_of_buildings():
    c = generate(20, 9, 0)
    air = Air(c)
    size = c.nx * c.ny * c.nz
    assert len(air.moves) == size
    solid = {
        air.index((x, y, z))
        for b in c.buildings
        for x in range(b[0], b[3])
        for y in range(b[1], b[4])
        for z in range(b[2], b[5])
    }
    assert not any(air.moves[i] for i in solid)
    assert not any(to in solid for m in air.moves for to, *_ in m)


def test_pruning_keeps_the_moves_towards_the_goal():
    assert len(PRUNED) == 27
    for g in DIRECTIONS:
        assert PRUNED[g] >> DIRECTIONS.index(g) & 1  # straight towards the goal is always tried
    assert sum(bin(PRUNED[g]).count("1") for g in DIRECTIONS) < 26 * 26 * 0.7


def test_search_without_pruning_is_never_longer():
    for seed in range(3):
        c = generate(15, seed, 0)
        air = Air(c)
        for d in c.couriers:
            with_, without = (Search(air, Traffic(air, c.couriers), "ignore", pr).trip(d) for pr in (True, False))
            assert without.times[-1] <= with_.times[-1] + 1e-6
            assert with_.times[-1] <= without.times[-1] * 1.25


@pytest.fixture(scope="module")
def flown():
    c = generate(12, 3, 2)
    p = plan_city(c)
    assert check_city(c, p.paths).ok
    return c, p.paths


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda c, w: move(w, -1, x=w[-1][1] + 5), "start and end"),
        (lambda c, w: [(t - 200, *q) for t, *q in w], "before it is ready"),
        (lambda c, w: [(w[0][0] + (t - w[0][0]) / 3, *q) for t, *q in w], "faster than it can fly"),
        (lambda c, w: move(w, 1, x=-9.0), "leaves the airspace"),
        (lambda c, w: [w[0], (w[0][0] + 500, w[0][1] + 5, *w[0][2:]), (w[0][0] + 999, *w[0][1:])], "on the ground"),
        (lambda c, w: [w[0], w[1], (w[1][0] + 500, *w[0][1:])], "long enough"),
        (lambda c, w: move(w, 2, t=w[1][0]), "forward in time"),
        (lambda c, w: [], "no path"),
    ],
)
def test_checker_finds_mistakes(flown, change, says):
    c, paths = flown
    bad = {**paths, "D1": change(c, paths["D1"])}
    rep = check_city(c, bad)
    assert not rep.ok and any(says in x and x.startswith("D1 ") for x in rep.problems), rep.problems


def test_checker_finds_buildings_and_near_misses():
    d = courier("D1", (2, 10, 0), (17, 10, 0))
    p = plan_city(open_city(d))
    house = open_city(d, buildings=[(8, 9, 0, 11, 12, 3)])
    assert any("hits a building" in x for x in check_city(house, p.paths).problems)
    # the nearest point of two crossing flights lies between their waypoints
    a = [(0.0, 0.0, 0.0, 10.0), (10.0, 100.0, 0.0, 10.0)]
    b = [(0.0, 50.0, -50.0, 13.0), (10.0, 50.0, 50.0, 13.0)]
    assert closest(a, b) == pytest.approx(3.0)
    # twenty seconds later they pass while the other one stands still
    assert closest(a, [(w[0] + 20, *w[1:]) for w in b]) == pytest.approx(math.hypot(50.0, 3.0))


def test_priority_planning_gets_stuck_where_the_repair_does_not():
    """When drones may not wait at the hub, planning in one fixed order runs into dead ends."""
    c = generate(60, 2, 2, window_s=0.0, layers=5, on_time=True)
    p = plan_city(c, seed=2)
    assert p.status == "solved", p.reason
    rep = check_city(c, p.paths)
    assert rep.ok, rep.problems
    assert all(p.paths[d.id][0][0] == d.ready_s and p.paths[d.id][1][3] > 0 for d in c.couriers)
    late = {**p.paths, "D1": [(t + 1, *q) for t, *q in p.paths["D1"]]}
    assert any("on time" in x for x in check_city(c, late).problems)


def test_an_on_time_drone_hovers_until_a_zone_opens():
    # nobody else flies in these cities, yet the plain search did not get these drones past their zones
    for n, seed, window, name in ((100, 6, 70.0, "D93"), (100, 8, 0.0, "D94")):
        c = generate(n, seed, 2, window_s=window, on_time=True)
        c = replace(c, couriers=[d for d in c.couriers if d.id == name])
        p = plan_city(c)
        assert p.status == "solved" and check_city(c, p.paths).ok, p.reason


def test_a_failed_search_says_that_it_was_cut_off():
    wall = [(9, y, 0, 11, y + 1, LAYERS) for y in range(20)]  # as high as the sky
    c = open_city(courier("D1", (2, 5, 0), (17, 5, 0)), buildings=wall)
    p = plan_city(c, "pp")
    assert p.status == "failed" and "D1 found no free path" in p.reason


def test_larger_cities():
    c = generate(150, 1, 3, side=80, hub_count=6)
    assert len(c.hubs) == 6 and len(c.couriers) == 150 and c.nx == 80
    assert plan_city(c, "independent").status == "solved"
