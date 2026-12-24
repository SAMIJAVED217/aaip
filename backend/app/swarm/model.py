"""Problem and plan data, stored as plain JSON so that runs can be repeated."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field

import shapely

Vec = tuple[float, float, float]
MIN_GROUND_MPS = 1.0  # flying straight into the wind must still make this much progress


def ground_speed(air_mps: float, dx: float, dy: float, wind: tuple[float, float]) -> float:
    """Speed over the ground along (dx, dy) when the aircraft turns into the wind to hold its track."""
    n = math.hypot(dx, dy)
    along = (wind[0] * dx + wind[1] * dy) / n
    cross = (wind[1] * dx - wind[0] * dy) / n
    return along + math.sqrt(air_mps * air_mps - cross * cross)


@dataclass(frozen=True)
class Drone:
    id: str
    start: Vec
    goal: Vec | None = None  # None = return to start
    cruise_mps: float = 6.0
    survey_mps: float = 5.0
    climb_mps: float = 3.0
    cruise_w: float = 165.0
    hover_w: float = 180.0
    battery_wh: float = 98.0
    reserve_pct: float = 25.0
    drive_mps: float = 0.0  # above zero for vehicles that can also drive on roads
    drive_w: float = 0.0

    @property
    def end(self) -> Vec:
        return self.goal or self.start

    @property
    def usable_wh(self) -> float:
        return self.battery_wh * (1 - self.reserve_pct / 100)


@dataclass(frozen=True)
class Lane:
    """A straight survey pass at one altitude. It may be flown in either direction, without stopping."""

    id: str
    a: Vec
    b: Vec


@dataclass(frozen=True)
class Obstacle:
    """A closed volume from base_m to top_m; top_m None means closed at every altitude above base_m."""

    name: str
    wkt: str
    top_m: float | None = None
    base_m: float = 0.0  # above zero closes the air but leaves the ground open to driving


@dataclass
class Problem:
    name: str
    cols: int
    rows: int
    cell_m: float
    levels_m: list[float]
    drones: list[Drone]
    lanes: list[Lane] = field(default_factory=list)
    obstacles: list[Obstacle] = field(default_factory=list)
    clearance_m: float = 5.0  # sideways distance to keep from obstacles
    clearance_v_m: float = 5.0  # height to keep above obstacles
    sep_h_m: float = 15.0  # two drones conflict when closer than BOTH sep_h_m and sep_v_m
    sep_v_m: float = 8.0
    buffer_s: float = 1.0  # any two drones may drift this far apart in time and stay safe
    seed: int = 0
    wind_mps: tuple[float, float] = (0.0, 0.0)  # where the air moves to: (x, y)
    roads_wkt: str | None = None  # drivable ground; flying cars only
    clock_s: float = 0.0  # above zero: every move takes a whole number of these steps
    energy_weight: float = 0.0  # flying cars: 0 = save time only, 1 = save energy only

    def check(self) -> None:
        """Reject input the solver cannot treat correctly."""

        def bad(msg: str):
            raise ValueError(f"{self.name}: {msg}")

        numbers = [self.cell_m, self.clearance_m, self.clearance_v_m, self.sep_h_m, self.sep_v_m, self.buffer_s]
        if not all(math.isfinite(n) and n >= 0 for n in [*numbers, *self.levels_m]) or self.cell_m <= 0:
            bad("sizes must be finite and not negative")
        if not all(math.isfinite(w) for w in self.wind_mps):
            bad("wind must be finite")
        if self.cols < 1 or self.rows < 1 or not self.levels_m or not self.drones:
            bad("needs a grid, at least one flight level and at least one drone")
        if any(b <= a for a, b in zip(self.levels_m, self.levels_m[1:], strict=False)) or self.levels_m[0] <= 0:
            bad("flight levels must be above ground and increasing")
        for what, items in (("drone", self.drones), ("lane", self.lanes)):
            if len({i.id for i in items}) != len(items):
                bad(f"{what} ids must be unique")
        for d in self.drones:
            if min(d.cruise_mps, d.survey_mps, d.climb_mps, d.cruise_w, d.hover_w, d.battery_wh) <= 0:
                bad(f"{d.id} speeds, power and battery must be positive")
            if d.drive_mps < 0 or d.drive_w < 0:
                bad(f"{d.id} driving speed and power must not be negative")
            if min(d.cruise_mps, d.survey_mps) - math.hypot(*self.wind_mps) < MIN_GROUND_MPS * min(1, d.cruise_mps):
                bad(f"the wind is too strong for {d.id} to hold its track in every direction")
            if not 0 <= d.reserve_pct < 100:
                bad(f"{d.id} reserve must be from 0 to below 100 percent")
        for lane in self.lanes:
            if lane.a[2] != lane.b[2] or lane.a == lane.b:
                bad(f"lane {lane.id} must have length and stay at one altitude")
        for attr in ("start", "end"):
            for i, d in enumerate(self.drones):
                for o in self.drones[i + 1 :]:
                    p, q = getattr(d, attr), getattr(o, attr)
                    if math.dist(p[:2], q[:2]) < self.sep_h_m and abs(p[2] - q[2]) < self.sep_v_m:
                        bad(f"{d.id} and {o.id} have {attr} points closer than the separation distance")
        if not (math.isfinite(self.clock_s) and self.clock_s >= 0):
            bad("clock step must be finite and not negative")
        if not 0 <= self.energy_weight <= 1:
            bad("energy weight must be from 0 to 1")
        if self.lanes and any(d.drive_mps for d in self.drones):
            bad("survey lanes are for drones that only fly")
        for o in self.obstacles:
            if not shapely.from_wkt(o.wkt).is_valid:
                bad(f"obstacle {o.name} has an invalid shape")

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @classmethod
    def from_json(cls, text: str) -> Problem:
        d = json.loads(text)
        for x in d["drones"]:
            x["start"], x["goal"] = tuple(x["start"]), tuple(x["goal"]) if x.get("goal") else None
        for x in d.get("lanes", []):
            x["a"], x["b"] = tuple(x["a"]), tuple(x["b"])
        d["wind_mps"] = tuple(d.get("wind_mps", (0.0, 0.0)))
        d["drones"] = [Drone(**x) for x in d["drones"]]
        d["lanes"] = [Lane(**x) for x in d.get("lanes", [])]
        d["obstacles"] = [Obstacle(**x) for x in d.get("obstacles", [])]
        return cls(**d)


@dataclass
class Plan:
    problem: str
    method: str
    status: str  # solved | partial (some lanes cannot be flown) | failed
    reason: str | None = None
    assignment: dict[str, list[str]] = field(default_factory=dict)  # drone -> lanes in flying order
    unassigned: dict[str, str] = field(default_factory=dict)  # lane -> why
    paths: dict[str, list[tuple[float, float, float, float]]] = field(default_factory=dict)  # (t, x, y, z)
    stats: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @classmethod
    def from_json(cls, text: str) -> Plan:
        d = json.loads(text)
        d["paths"] = {k: [tuple(w) for w in v] for k, v in d["paths"].items()}
        return cls(**d)
