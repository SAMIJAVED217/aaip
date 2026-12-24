"""City deliveries: drones of different sizes fly from a hub to a customer and back, round buildings and through
airspace with no-fly zones that open and close. The setting of Sow et al., "Multi UAVs Preflight Planning in a Shared
and Dynamic Airspace" (2026), on a generated city.

The air is a grid of cubes ("cells"). Layer 0 is the ground and holds only landing places; drones fly in the layers above.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

Cell = tuple[int, int, int]
Box = tuple[int, int, int, int, int, int]  # x0, y0, z0, x1, y1, z1 in cells; the second corner is not included

SIDE, LAYERS, CELL_M = 60, 10, 5.0
BLOCK, STREET = 7, 3  # cells
PADS = 36  # landing places per hub
MAX_DRONES = 3 * PADS
KINDS = {  # radius m, speed m/s, power W, battery Wh
    "small": (0.5, 8.0, 180.0, 90.0),
    "medium": (0.8, 6.5, 420.0, 260.0),
    "large": (1.2, 5.0, 900.0, 640.0),
}


@dataclass(frozen=True)
class Courier:
    id: str
    kind: str
    hub: Cell
    goal: Cell
    ready_s: float  # may not take off earlier
    radius_m: float
    speed_mps: float
    power_w: float
    battery_wh: float


@dataclass(frozen=True)
class Zone:
    """No flying inside the box from from_s until until_s. A drone may stay on its own hub place or at its customer."""

    name: str
    box: Box
    from_s: float
    until_s: float


@dataclass
class City:
    couriers: list[Courier]
    buildings: list[Box]
    zones: list[Zone] = field(default_factory=list)
    hubs: list[Box] = field(default_factory=list)
    nx: int = SIDE
    ny: int = SIDE
    nz: int = LAYERS
    cell_m: float = CELL_M
    gap_m: float = 1.5  # free space to keep between the hulls of two drones
    handover_s: float = 10.0  # hovering or standing at the customer
    on_time: bool = False  # drones have to take off when they are ready; they may wait in the air only

    def point(self, c: Cell) -> tuple[float, float, float]:
        """Centre of a cell in metres. Layer 0 is at height 0, so a building of n layers ends half a cell below layer n."""
        return (c[0] + 0.5) * self.cell_m, (c[1] + 0.5) * self.cell_m, c[2] * self.cell_m

    def bounds(self, b: Box) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Corners of a box of cells in metres."""
        m = self.cell_m
        return (b[0] * m, b[1] * m, max(0.0, (b[2] - 0.5) * m)), (b[3] * m, b[4] * m, (b[5] - 0.5) * m)


def generate(
    n: int,
    seed: int,
    zones: int = 2,
    side: int = SIDE,
    layers: int = LAYERS,
    hub_count: int = 3,
    window_s: float | None = None,
    on_time: bool = False,
) -> City:
    """A city of side x side cells. A short departure window and few layers of air make it crowded."""
    if not 1 <= n <= hub_count * PADS:
        raise ValueError(f"A city has room for 1 to {hub_count * PADS} drones")
    rng = random.Random(f"city-{seed}")  # noqa: S311 - repeatable test problems, not security
    step, count = BLOCK + STREET, side // (BLOCK + STREET)
    low = STREET // 2 + 1
    places = [(i, j) for i in range(count) for j in range(count)]
    hub_at = [(rng.randrange(0, 2), rng.randrange(0, 2)), (rng.randrange(4, 6), rng.randrange(1, 3))]
    hub_at.append((rng.randrange(1, 4), rng.randrange(4, 6)))
    if hub_count != 3 or side != SIDE:
        hub_at = rng.sample([p for p in places if (p[0] + p[1]) % 2 == 0], hub_count)
    parks = rng.sample([p for p in places if p not in hub_at], 4)

    hubs, buildings, roofs, open_cells = [], [], [], []
    for i, j in places:
        x, y = low + i * step, low + j * step
        if (i, j) in hub_at:
            hubs.append((x, y, 0, x + BLOCK, y + BLOCK, 1))
        elif (i, j) in parks:
            open_cells += [(x + a, y + b, 0) for a in range(1, BLOCK - 1) for b in range(1, BLOCK - 1)]
        else:  # one, two or four buildings with a lane between them
            xs = [(0, BLOCK)] if rng.random() < 0.35 else [(0, 3), (4, BLOCK)]
            ys = [(0, BLOCK)] if rng.random() < 0.35 else [(0, 3), (4, BLOCK)]
            for a0, a1 in xs:
                for b0, b1 in ys:
                    top = min(rng.choice([2, 2, 3, 3, 4, 5, 6, 7]), layers - 2)
                    buildings.append((x + a0, y + b0, 0, x + a1, y + b1, top))
                    roofs.append((x + (a0 + a1) // 2, y + (b0 + b1) // 2, top))
    streets = [(low + i * step - 2, low + j * step + 3, 0) for i in range(1, count) for j in range(count)]
    streets += [(low + i * step + 3, low + j * step - 2, 0) for i in range(count) for j in range(1, count)]
    hubs.sort(key=lambda b: b[:2])

    # customers stay two cells apart, so that two deliveries never get in each other's way
    wanted = roofs * 2 + streets + open_cells
    rng.shuffle(wanted)
    goals: list[Cell] = []
    for c in wanted:
        if len(goals) < n and all(max(abs(c[0] - g[0]), abs(c[1] - g[1])) >= 2 for g in goals):
            goals.append(c)
    if len(goals) < n:
        raise ValueError("This layout has too few places for customers; try another layout number")
    pads = []
    for b in hubs:
        mine = [(b[0] + a, b[1] + c, 0) for a in range(6) for c in range(6)]
        rng.shuffle(mine)
        pads.append(mine)
    window = (
        10.0 + 0.6 * n if window_s is None else window_s
    )  # close departures, so that the drones have to share the air
    ready = sorted(round(rng.uniform(0, window), 1) for _ in range(n))
    couriers = []
    for k in range(n):
        kind = rng.choices(list(KINDS), weights=[5, 3, 2])[0]
        couriers.append(Courier(f"D{k + 1}", kind, pads[k % hub_count].pop(), goals[k], ready[k], *KINDS[kind]))

    closed = []
    for k in range(zones):
        for _ in range(200):  # zones keep clear of the hubs, as a hub inside one could not work
            w, h = rng.randrange(10, 17), rng.randrange(10, 17)
            x, y = rng.randrange(0, side - w), rng.randrange(0, side - h)
            if all(x + w + 1 < b[0] or b[3] + 1 < x or y + h + 1 < b[1] or b[4] + 1 < y for b in hubs):
                start = round(rng.uniform(0, 70), 0)
                until = start + round(rng.uniform(40, 100), 0)
                closed.append(Zone(f"Zone {k + 1}", (x, y, 0, x + w, y + h, layers), start, until))
                break
    return City(couriers, buildings, closed, hubs, side, side, layers, on_time=on_time)
