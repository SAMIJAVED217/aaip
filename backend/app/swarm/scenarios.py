"""Repeatable test problems. Every random choice comes from the seed."""

from __future__ import annotations

import math
import random

import shapely

from app.swarm.model import Drone, Lane, Obstacle, Problem


def site(drones: int = 3, seed: int = 0, cols: int = 0, rows: int = 30, cell_m: float = 10.0) -> Problem:
    """A survey site: launch pads along the south edge, north-south lanes, buildings and one closed zone."""
    rng = random.Random(seed)
    c = cell_m
    levels = [20.0, 30.0, 40.0]
    cols = cols or max(40, 2 * drones + 4)
    if drones > cols // 2:
        raise ValueError("too many drones for the pads along this site's edge")
    mid = cols // 2 - drones
    pads = [((mid + 2 * i + 0.5) * c, 0.5 * c, 0.0) for i in range(drones)]
    obstacles = [
        Obstacle(
            f"building {i + 1}", shapely.box(x * c, y * c, (x + 3) * c, (y + 2) * c).wkt, rng.choice([12.0, 18.0, 28.0])
        )
        for i, (x, y) in enumerate((rng.randrange(3, cols - 6), rng.randrange(6, rows - 6)) for _ in range(3))
    ]
    x, y = rng.randrange(4, cols - 8), rng.randrange(10, rows - 8)
    obstacles.append(Obstacle("closed zone", shapely.box(x * c, y * c, (x + 4) * c, (y + 4) * c).wkt))
    shape = shapely.union_all(
        [
            shapely.from_wkt(o.wkt).buffer(5.0, join_style="mitre")
            for o in obstacles
            if o.top_m is None or 20 < o.top_m + 5
        ]
    )
    lanes = []
    for col in range(2, cols - 1, 3):  # one pass every 30 m; cut where it meets a closed area
        px, run = (col + 0.5) * c, []
        for row in range(4, rows + 1):
            py = (row + 0.5) * c
            if row < rows - 1 and not shape.intersects(shapely.Point(px, py)):
                run.append(py)
                continue
            if len(run) >= 3:
                lanes.append(Lane(f"L{len(lanes) + 1:02d}", (px, run[0], levels[0]), (px, run[-1], levels[0])))
            run = []
    fleet = [Drone(f"D{i + 1}", p, battery_wh=98.0) for i, p in enumerate(pads)]
    return Problem(f"site-{drones}d-s{seed}", cols, rows, c, levels, fleet, lanes, obstacles, seed=seed)


def town(
    drones: int = 8, seed: int = 0, energy_weight: float = 0.8, one_base: bool = False, rounds: int = 1
) -> Problem:
    """Miniature town for Crazyflie "flying cars", modelled on the experiment in Araki et al. (ICRA 2017).

    From the paper: town size 4.2 x 2.1 m, flying 0.3 m/s at 7.83 W, driving 0.1 m/s at 0.60 W, 5.0 minutes of
    flight. The street plan, heights and separations are ours. Two road networks are split by a gap that must be
    flown, and flying is only allowed in a narrow corridor.

    one_base: every car parks in the left half and is due back there, for observation missions.

    Above 10 cars the town grows: more halves side by side with gaps between them, and more rows of them joined by
    roads, with parking along all streets. `rounds` makes room for that many observation posts per car.
    """
    if drones > 10:
        return _large_town(drones, seed, energy_weight, one_base, rounds)
    c, cols, rows = 0.15, 28, 14
    rng = random.Random(seed)

    def cells(x0: int, y0: int, x1: int, y1: int):
        """Box over whole cells, both ends included."""
        return shapely.box(x0 * c, y0 * c, (x1 + 1) * c, (y1 + 1) * c)

    streets, parking, blocks = [], [], []
    for x in (0, 16):  # the two halves; columns 12 to 15 are the gap
        streets += [cells(x + 1, 2, x + 10, 3), cells(x + 1, 10, x + 10, 11)]
        streets += [cells(x + 1, 2, x + 2, 11), cells(x + 9, 2, x + 10, 11)]
        parking += [(x + i, y) for y in (1, 12) for i in (1, 3, 5, 7, 9)]
        blocks.append(cells(x + 4, 5, x + 7, 8))
    if not 1 <= drones <= len(parking) // 2:
        raise ValueError(f"the town has parking for up to {len(parking) // 2} vehicles")
    spots = [((x + 0.5) * c, (y + 0.5) * c, 0.0) for x, y in parking]
    left, right = [s for s in spots if s[0] < 2.1], [s for s in spots if s[0] > 2.1]
    rng.shuffle(left)
    rng.shuffle(right)
    # half start on each side; every third stays on its own side and can simply drive
    fleet = []
    for i in range(drones):
        here, there = (left, right) if i % 2 == 0 or one_base else (right, left)
        start = here.pop()
        if one_base:
            goal = start
        else:
            goal = (here if i % 3 == 2 and len(here) > drones // 3 else there).pop()
        fleet.append(
            Drone(
                f"CF{i + 1}", start, goal, cruise_mps=0.3, survey_mps=0.3, climb_mps=0.3, cruise_w=7.83, hover_w=7.83,
                battery_wh=7.83 * 5.0 / 60, reserve_pct=20.0, drive_mps=0.1, drive_w=0.60,
            )
        )  # fmt: skip
    closed_air = shapely.box(0, 0, cols * c, rows * c).difference(cells(0, 4, cols - 1, 9))
    return Problem(
        f"town-{drones}cars-s{seed}", cols, rows, c, [0.45, 0.85], fleet,
        obstacles=[
            *(Obstacle(f"block {i + 1}", b.wkt, 0.3) for i, b in enumerate(blocks)),
            Obstacle("no-fly zone", closed_air.wkt, None, 0.01),
        ],
        clearance_m=0.05, clearance_v_m=0.05, sep_h_m=0.14, sep_v_m=0.35, buffer_s=0.2, seed=seed,
        roads_wkt=shapely.union_all([*streets, *(cells(x, y, x, y) for x, y in parking)]).wkt, energy_weight=energy_weight,
    )  # fmt: skip


def _large_town(drones: int, seed: int, energy_weight: float, one_base: bool, rounds: int) -> Problem:
    c, rng = 0.15, random.Random(seed)

    def cells(x0: int, y0: int, x1: int, y1: int):
        return shapely.box(x0 * c, y0 * c, (x1 + 1) * c, (y1 + 1) * c)

    halves = max(math.ceil(2 * drones / 13), math.ceil(rounds * drones / 7) if one_base else 0)
    across = 2
    while across * math.ceil(across * 0.75) < halves:
        across += 2
    down = max(2, math.ceil(halves / across))
    cols, rows = across * 16 - 4, down * 14
    streets, parking, blocks, corridors = [], [], [], []
    for a in range(across):
        x = a * 16
        streets += [cells(x + 1, 2, x + 2, rows - 3), cells(x + 9, 2, x + 10, rows - 3)]
        for b in range(down):
            y = b * 14
            streets += [cells(x + 1, y + 2, x + 10, y + 3), cells(x + 1, y + 10, x + 10, y + 11)]
            blocks.append(cells(x + 4, y + 5, x + 7, y + 8))
            parking += [(x + i, y + j) for j in (1, 12) for i in (4, 6)]
            parking += [(x + i, y + j) for i in (0, 11) for j in (3, 5, 7, 9)]
    corridors = [cells(0, b * 14 + 4, cols - 1, b * 14 + 9) for b in range(down)]
    spots = [((x + 0.5) * c, (y + 0.5) * c, 0.0) for x, y in parking]
    rng.shuffle(spots)
    middle = cols * c / 2
    if one_base:
        base = [s for s in spots if s[0] < middle]
        if len(base) < drones:
            base = sorted(spots)[:drones]
        trips = [(s, s) for s in base[:drones]]
    else:
        starts, goals = spots[:drones], spots[drones : 2 * drones]
        trips = list(zip(starts, goals, strict=True))
    closed_air = shapely.box(0, 0, cols * c, rows * c).difference(shapely.union_all(corridors))
    return Problem(
        f"town-{drones}cars-s{seed}", cols, rows, c, [0.45, 0.85], _flying_cars(trips),
        obstacles=[
            *(Obstacle(f"block {i + 1}", b.wkt, 0.3) for i, b in enumerate(blocks)),
            Obstacle("no-fly zone", closed_air.wkt, None, 0.01),
        ],
        clearance_m=0.05, clearance_v_m=0.05, sep_h_m=0.14, sep_v_m=0.35, buffer_s=0.2, seed=seed,
        roads_wkt=shapely.union_all([*streets, *(cells(x, y, x, y) for x, y in parking)]).wkt, energy_weight=energy_weight,
    )  # fmt: skip


def _flying_cars(trips: list[tuple]) -> list[Drone]:
    return [
        Drone(
            f"CF{i + 1}", a, b, cruise_mps=0.3, survey_mps=0.3, climb_mps=0.3, cruise_w=7.83, hover_w=7.83,
            battery_wh=7.83 * 5.0 / 60, reserve_pct=20.0, drive_mps=0.1, drive_w=0.60,
        )
        for i, (a, b) in enumerate(trips)
    ]  # fmt: skip


def busy_town(drones: int = 6, seed: int = 0, energy_weight: float = 0.8, clock_s: float = 0.0) -> Problem:
    """Connected town with single-lane streets and twelve crossroads, so that cars get in each other's way.

    Every car can drive the whole way; flying is allowed everywhere and only needed to pass over traffic. Same
    vehicles as `town`. Each car goes at least 7.5 cells. Above 8 cars the town gets more streets, so that about
    the same number of cars share each crossroads.
    """
    c, across, down = 0.15, 4, 3  # streets in each direction
    while (across - 1) * (down + 1) + 2 * (down - 1) < 2 * drones:
        across, down = (across + 1, down) if across <= down else (across, down + 1)
    cols, rows = 4 * across + 1, 4 * down + 1
    rng = random.Random(seed)

    def cells(x0: int, y0: int, x1: int, y1: int):
        return shapely.box(x0 * c, y0 * c, (x1 + 1) * c, (y1 + 1) * c)

    streets = [cells(x, 2, x, rows - 3) for x in range(2, cols, 4)]
    streets += [cells(2, y, cols - 3, y) for y in range(2, rows, 4)]
    parking = [(x, y) for x in range(4, cols - 4, 4) for y in (1, *range(3, rows, 4))]
    parking += [(x, y) for x in (1, cols - 2) for y in range(4, rows - 4, 4)]
    blocks = [cells(x, y, x + 2, y + 1) for x in range(3, cols - 4, 4) for y in range(4, rows - 4, 4)]
    if drones < 1:
        raise ValueError("at least one vehicle is needed")
    spots = [((x + 0.5) * c, (y + 0.5) * c, 0.0) for x, y in parking]
    while True:
        picked = rng.sample(spots, 2 * drones)
        pairs = list(zip(picked[:drones], picked[drones:], strict=True))
        near = [i for i, (a, b) in enumerate(pairs) if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 7.5 * c]
        if drones > 8:  # a large draw always holds some short trips: pass their goals round
            for i in near:
                j = rng.randrange(drones)
                pairs[i], pairs[j] = (pairs[i][0], pairs[j][1]), (pairs[j][0], pairs[i][1])
            near = [1 for a, b in pairs if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 7.5 * c]
        if not near:
            break
    return Problem(
        f"busy-{drones}cars-s{seed}", cols, rows, c, [0.45, 0.85], _flying_cars(pairs),
        obstacles=[Obstacle(f"block {i + 1}", b.wkt, 0.3) for i, b in enumerate(blocks)],
        clearance_m=0.05, clearance_v_m=0.05, sep_h_m=0.14, sep_v_m=0.35, buffer_s=0.2, seed=seed,
        roads_wkt=shapely.union_all([*streets, *(cells(x, y, x, y) for x, y in parking)]).wkt,
        clock_s=clock_s, energy_weight=energy_weight,
    )  # fmt: skip


def crossing(drones: int = 8, seed: int = 0, size: int = 0, density: float = 0.1) -> Problem:
    """Classic MAPF: random blocked cells, random starts and goals, all in the air. Larger fleets get more room."""
    size = size or max(16, math.ceil(2.6 * math.sqrt(drones)))
    rng = random.Random(seed)
    cells = [(x, y) for y in range(size) for x in range(size)]
    blocked = set(rng.sample(cells, int(density * len(cells))))
    return _airborne(f"crossing-{drones}d-s{seed}", size, size, blocked, drones, seed, rng)


def movingai(text: str, drones: int, seed: int = 0, name: str = "map") -> Problem:
    """A MovingAI .map file (grid benchmark format), raised to three flight levels with closed cells at every level."""
    head, _, body = text.replace("\r", "").partition("\nmap\n")
    size = dict(line.split() for line in head.splitlines())
    w, h = int(size["width"]), int(size["height"])
    grid = body.split("\n")[:h]
    if len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("the map's size does not match its header")
    blocked = {(x, y) for y in range(h) for x in range(w) if grid[y][x] not in ".G"}
    return _airborne(f"{name}-{drones}d-s{seed}", w, h, blocked, drones, seed, random.Random(seed))


def _airborne(name: str, w: int, h: int, blocked: set, drones: int, seed: int, rng: random.Random) -> Problem:
    c, levels = 10.0, [20.0, 30.0, 40.0]
    # start and goal are drawn from the largest connected open area, so each drone alone has a route
    left, area = {(x, y) for x in range(w) for y in range(h)} - blocked, []
    while left:
        todo, seen = [min(left)], {min(left)}
        while todo:
            x, y = todo.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in left and q not in seen:
                    seen.add(q)
                    todo.append(q)
        left -= seen
        area = max(area, sorted(seen), key=len)
    spots = [((x + 0.5) * c, (y + 0.5) * c, z) for x, y in area for z in levels]
    if 2 * drones > len(spots):
        raise ValueError("too many drones for this map")
    starts, goals = rng.sample(spots, drones), rng.sample(spots, drones)
    fleet = [Drone(f"D{i + 1}", s, g, battery_wh=400.0) for i, (s, g) in enumerate(zip(starts, goals, strict=True))]
    walls = [shapely.box(x * c, y * c, (x + 1) * c, (y + 1) * c) for x, y in sorted(blocked)]
    obstacles = [Obstacle("blocked cells", shapely.union_all(walls).wkt)] if walls else []
    return Problem(
        name,
        w,
        h,
        c,
        levels,
        fleet,
        [],
        obstacles,
        clearance_m=0.0,
        clearance_v_m=0.0,
        sep_h_m=8.0,
        buffer_s=0.0,
        seed=seed,
    )
