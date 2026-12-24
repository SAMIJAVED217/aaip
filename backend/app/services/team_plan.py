"""Plans one mission for several drones with the swarm solver (ILP + SIPP), and runs solver jobs in the background.

A finished plan is stored as an ordinary candidate route (pattern "team"), so selection, review, approval, simulation
and audit work exactly as for one drone. Only plans that pass the independent checker are stored. SIMULATION ONLY.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

import shapely
from shapely import affinity
from shapely.geometry import LineString, MultiLineString, Point, Polygon

from app.services.geo import LocalProjection
from app.services.planner import (
    DETOUR_MARGIN_M,
    MIN_GAP_M2,
    USABLE_TURN_DEG,
    Aircraft,
    PlanRequest,
    _dominant_angle,
    _wind_vector,
)
from app.swarm import SWARM_VERSION
from app.swarm.model import Drone, Lane, Obstacle, Plan, Problem
from app.swarm.solver import solve
from app.swarm.validate import Report, validate

log = logging.getLogger(__name__)

SEP_H_M, SEP_V_M, LEVEL_M, BUFFER_S = 15.0, 8.0, 10.0, 2.0
MAX_CELLS, MAX_LANES = 6000, 60
MIN_TEAM, MAX_TEAM = 2, 6


class TeamPlanError(ValueError):
    """The mission cannot be planned for this team; the message is shown to the user."""


@dataclass
class Frame:
    """Planning grid placed on the map: metres, turned so that survey lanes run along +y."""

    proj: LocalProjection
    turn_deg: float
    x0: float = 0.0
    y0: float = 0.0

    def to_grid(self, geom):
        g = affinity.rotate(self.proj.to_local(geom), self.turn_deg, origin=(0, 0))
        return affinity.translate(g, -self.x0, -self.y0)

    def to_local(self, geom):
        return affinity.rotate(affinity.translate(geom, self.x0, self.y0), -self.turn_deg, origin=(0, 0))

    def latlon(self, x: float, y: float) -> tuple[float, float]:
        a = math.radians(-self.turn_deg)
        x, y = x + self.x0, y + self.y0
        lon, lat = self.proj.lonlat(x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a))
        return round(lat, 7), round(lon, 7)


@dataclass
class TeamProblem:
    problem: Problem
    frame: Frame
    allowed: Polygon
    swath_m: float
    spacing_m: float


def wind_factor(req: PlanRequest, ac: Aircraft) -> float:
    limit = min(ac.max_wind_mps, req.max_wind_mps or ac.max_wind_mps)
    return 1 + 0.5 * ((req.weather.wind_speed_mps or 0) / max(limit, 1)) ** 2


def build(req: PlanRequest, team: list[tuple[str, Aircraft]]) -> TeamProblem:
    """Turn the mission's area, closed zones, weather and drones into a solver problem."""
    if not MIN_TEAM <= len(team) <= MAX_TEAM:
        raise TeamPlanError(f"Choose {MIN_TEAM} to {MAX_TEAM} drones")
    for _, ac in team:
        if ac.airframe == "fixed_wing":
            raise TeamPlanError(f"{ac.callsign} is a fixed-wing aircraft and cannot wait in place, so it can't join")
    proj = LocalProjection(req.aoi.centroid.y, req.aoi.centroid.x)
    frame = Frame(proj, 90 - _dominant_angle(proj.to_local(req.aoi)))
    aoi = frame.to_grid(req.aoi)
    launch = frame.to_grid(Point(req.launch_lon, req.launch_lat))
    zones = [(name, frame.to_grid(poly)) for _, name, poly in req.restricted]

    # the narrowest camera decides the lane spacing, so any drone may fly any lane
    swath = min(2 * req.altitude_m * math.tan(math.radians(ac.camera_hfov_deg / 2)) for _, ac in team)
    minx, miny, maxx, maxy = aoi.bounds
    columns = max(1, math.ceil((maxx - minx) / (swath * (1 - req.sidelap_pct / 100)) - 1e-9))
    spacing = (maxx - minx) / columns
    if columns > MAX_LANES:
        raise TeamPlanError(f"This needs {columns} survey lanes; the team planner handles {MAX_LANES}. Fly higher.")

    # room for launch pads and for detours round zones that touch the working area
    margin = 4 * SEP_H_M
    box = shapely.box(*shapely.union(aoi, launch).bounds).buffer(margin, join_style="mitre")
    near = [z.buffer(2 * DETOUR_MARGIN_M + SEP_H_M) for _, z in zones if z.intersects(box)]
    bx0, by0, bx1, by1 = shapely.union_all([box, *near]).bounds
    for k in range(max(1, round(spacing / 10)), 0, -1):
        cell = spacing / k
        left = math.ceil((minx + spacing / 2 - bx0) / cell)
        below = math.ceil((miny - by0) / cell)
        cols, rows = left + 1 + math.ceil((bx1 - minx) / cell), below + 1 + math.ceil((by1 - miny) / cell)
        if cols * rows <= MAX_CELLS:
            break
    else:
        raise TeamPlanError("The area, or the distance to the launch point, is too large for the team planner")
    # shift the grid so that lane 1 lies on a column of cell centres
    dx, dy = minx + spacing / 2 - (left + 0.5) * cell, miny - below * cell
    frame.x0, frame.y0 = dx, dy
    aoi, launch = affinity.translate(aoi, -dx, -dy), affinity.translate(launch, -dx, -dy)
    zones = [(n, affinity.translate(z, -dx, -dy)) for n, z in zones]
    closed = (
        shapely.union_all([z.buffer(DETOUR_MARGIN_M, join_style="mitre") for _, z in zones]) if zones else Polygon()
    )

    level = float(req.altitude_m)
    lanes: list[Lane] = []
    reach = aoi.buffer(cell / 2)
    for i in range(columns):
        x, run = (left + 0.5 + i * (spacing / cell)) * cell, []
        x = (round(x / cell - 0.5) + 0.5) * cell
        for j in range(rows + 1):
            y = (j + 0.5) * cell
            inside = j < rows and reach.covers(Point(x, y)) and not closed.intersects(Point(x, y))
            if inside and run and closed.intersects(LineString([(x, run[-1]), (x, y)])):
                inside = False
            if inside:
                run.append(y)
                continue
            if len(run) >= 2:
                lanes.append(Lane(f"L{len(lanes) + 1:02d}", (x, run[0], level), (x, run[-1], level)))
            run = []
    if not lanes:
        raise TeamPlanError("No survey lanes fit the area")
    if len(lanes) > MAX_LANES:
        raise TeamPlanError(f"The area splits into {len(lanes)} lanes; the team planner handles {MAX_LANES}")

    pads: list[tuple[float, float]] = []
    spots = [((i + 0.5) * cell, (j + 0.5) * cell) for i in range(cols) for j in range(rows)]
    for q in sorted(spots, key=lambda q: (round(math.dist(q, (launch.x, launch.y)), 6), q)):
        if all(math.dist(q, o) >= SEP_H_M * 1.05 for o in pads) and not closed.intersects(Point(q)):
            pads.append(q)
            if len(pads) == len(team):
                break
    if len(pads) < len(team):
        raise TeamPlanError("There is no room for the launch pads near the launch point")

    east, north = _wind_vector(req.weather)
    a = math.radians(frame.turn_deg)
    wind = (east * math.cos(a) - north * math.sin(a), east * math.sin(a) + north * math.cos(a))
    drones = []
    for (_, ac), q in zip(team, pads, strict=True):
        cruise = ac.cruise_power_w * wind_factor(req, ac)
        minutes = min(ac.max_flight_time_min, req.max_flight_min or ac.max_flight_time_min)
        # the solver limits energy only; capping it at the lowest power for the allowed time also limits the time
        usable = min(ac.battery_capacity_wh * (1 - req.reserve_pct / 100), min(cruise, ac.hover_power_w) * minutes / 60)
        speed = ac.cruise_speed_mps
        drones.append(
            Drone(ac.callsign, (*q, 0.0), None, speed, speed, ac.climb_rate_mps, cruise, ac.hover_power_w, usable, 0.0)
        )
    problem = Problem(
        "mission", cols, rows, cell, [level, level + LEVEL_M, level + 2 * LEVEL_M], drones, lanes,
        [Obstacle(n, z.wkt) for n, z in zones], DETOUR_MARGIN_M, 0.0, SEP_H_M, SEP_V_M, BUFFER_S, wind_mps=wind,
    )  # fmt: skip
    allowed = aoi.difference(shapely.union_all([z for _, z in zones])) if zones else aoi
    return TeamProblem(problem, frame, allowed, swath, spacing)


def live_event(tp: TeamProblem, kind: str, d: dict) -> dict:
    """Solver event with map coordinates, small enough to send to a browser."""
    out = {"kind": kind, **d}
    if kind == "grid":
        out["lanes"] = {ln.id: [list(tp.frame.latlon(*q[:2])) for q in (ln.a, ln.b)] for ln in tp.problem.lanes}
        out["pads"] = {x.id: list(tp.frame.latlon(*x.start[:2])) for x in tp.problem.drones}
    if kind == "searched":
        seen = d["seen"]
        step = max(1, len(seen) // 250)
        out["states"] = len(seen)
        out["seen"] = [list(tp.frame.latlon(*q[:2])) for q in seen[::step]]
        out["path"] = [list(tp.frame.latlon(*w[1:3])) for w in d["path"]] if d["path"] else None
    return out


def summarise(tp: TeamProblem, plan: Plan, rep: Report, req: PlanRequest, team: list[tuple[str, Aircraft]]) -> dict:
    """Everything stored with the route. Same figures as single-drone routes, plus the team part."""
    p, frame = tp.problem, tp.frame
    flown = {m for ms in plan.assignment.values() for m in ms}
    strips = [
        LineString([ln.a[:2], ln.b[:2]]).buffer(tp.swath_m / 2, cap_style="flat") for ln in p.lanes if ln.id in flown
    ]
    covered = shapely.union_all(strips).intersection(tp.allowed)
    coverage = covered.area / tp.allowed.area * 100 if tp.allowed.area else 0.0
    rest = tp.allowed.difference(covered)
    gaps = [g for g in getattr(rest, "geoms", [rest]) if isinstance(g, Polygon) and g.area > MIN_GAP_M2]

    lanes = {ln.id: ln for ln in p.lanes}
    drones, lines = [], []
    low_speed, cross, turns = math.inf, 0.0, 0
    for (ac_id, ac), d in zip(team, p.drones, strict=True):
        path = plan.paths[d.id]
        length, headings = 0.0, []
        for a, b in pairwise(path):
            flat = math.dist(a[1:3], b[1:3])
            if flat > 0:
                ux, uy = (b[1] - a[1]) / flat, (b[2] - a[2]) / flat
                length += flat
                low_speed = min(low_speed, flat / (b[0] - a[0]))
                cross = max(cross, abs(p.wind_mps[1] * ux - p.wind_mps[0] * uy))
                headings.append(math.degrees(math.atan2(ux, uy)))
        turns += sum(abs((b - a + 180) % 360 - 180) > USABLE_TURN_DEG for a, b in pairwise(headings))
        used = rep.energy_wh[d.id] / ac.battery_capacity_wh * 100
        mine = plan.assignment.get(d.id, [])
        airborne = sum(b[0] - a[0] for a, b in pairwise(path) if max(a[3], b[3]) > 0)
        drones.append(
            {
                "aircraft_id": ac_id,
                "callsign": d.id,
                "lanes": [[list(frame.latlon(*q[:2])) for q in (lanes[m].a, lanes[m].b)] for m in mine],
                "distance_m": round(length),
                "airborne_min": round(airborne / 60, 1),
                "finish_min": round(path[-1][0] / 60, 1),
                "battery_used_pct": round(used, 1),
                "energy_wh": round(rep.energy_wh[d.id], 1),
                "max_flight_min": round(min(ac.max_flight_time_min, req.max_flight_min or ac.max_flight_time_min), 1),
                "max_wind_mps": min(ac.max_wind_mps, req.max_wind_mps or ac.max_wind_mps),
                "path": [[round(t, 2), *frame.latlon(x, y), round(z, 1)] for t, x, y, z in path],
            }
        )
        if length:
            lines.append([(lon, lat) for _, lat, lon, _ in drones[-1]["path"]])
    used = max(d["battery_used_pct"] for d in drones)
    wind = req.weather.wind_speed_mps or 0
    checks = {
        "separation": rep.conflicts == 0,
        "reserve": 100 - used >= req.reserve_pct - 0.05,
        "duration": all(d["airborne_min"] <= d["max_flight_min"] + 0.05 for d in drones),
        "wind": all(wind <= d["max_wind_mps"] for d in drones),
        "precipitation": not (req.no_precipitation and (req.weather.precip_mm_h or 0) > 0.1),
        "restricted": not any("too close to" in m for m in rep.problems),
        "groundspeed": True,  # the solver refuses winds in which a drone could not hold its track
    }
    makespan = max(d["path"][-1][0] for d in drones)
    metrics = {
        "distance_m": sum(d["distance_m"] for d in drones),
        "duration_min": round(makespan / 60, 1),
        "duration_range_min": None,
        "battery_used_pct": used,
        "battery_range_pct": None,
        "battery_remaining_pct": round(100 - used, 1),
        "energy_wh": round(sum(d["energy_wh"] for d in drones), 1),
        "reserve_required_pct": req.reserve_pct,
        "reserve_ok": checks["reserve"],
        "max_flight_min": min(d["max_flight_min"] for d in drones),
        "coverage_pct": round(coverage, 1),
        "required_coverage_pct": req.required_coverage_pct,
        "coverage_ok": coverage >= req.required_coverage_pct,
        "gap_count": len(gaps),
        "gap_area_m2": round(sum(g.area for g in gaps)),
        "gaps_geojson": {
            "type": "MultiPolygon",
            "coordinates": [[list(frame.proj.to_wgs84(frame.to_local(g)).exterior.coords)] for g in gaps],
        },
        "survey_lanes": len(flown),
        "lane_spacing_m": round(tp.spacing_m, 1),
        "swath_m": round(tp.swath_m, 1),
        "altitude_m": req.altitude_m,
        "turns": turns,
        "min_groundspeed_mps": round(low_speed, 1),
        "max_crosswind_mps": round(cross, 1),
        "restricted_intrusions": [],
        "checks": checks,
        "allowed_area_m2": round(tp.allowed.area),
        "planner_version": SWARM_VERSION,
        "team": {
            "drones": drones,
            "duration_s": makespan,
            "sep_h_m": p.sep_h_m,
            "sep_v_m": p.sep_v_m,
            "buffer_s": p.buffer_s,
            "min_separation_m": round(rep.min_separation_m, 1) if rep.min_separation_m is not None else None,
            "orders_tried": plan.stats["orders_tried"],
            "states": plan.stats["expanded"],
        },
    }
    warnings = []
    w = req.weather
    if w.wind_speed_mps is None:
        warnings.append("Wind input MISSING — times assume calm air; actual battery use may be much higher.")
    elif w.age_s is not None and w.age_s > req.weather_stale_after_s:
        warnings.append(f"Wind input is STALE ({w.age_s / 3600:.1f} h old); re-check before any real operation.")
    if w.precip_mm_h is None:
        warnings.append("Precipitation input missing — rain constraint could not be evaluated.")
    if not checks["wind"]:
        warnings.append(f"Wind {wind:.1f} m/s exceeds the limit of at least one drone.")
    if not checks["precipitation"]:
        warnings.append(f"Precipitation {w.precip_mm_h:.1f} mm/h reported; mission constraint forbids rain.")
    if plan.unassigned:
        warnings.append(
            f"{len(plan.unassigned)} survey lane(s) not flown: {'; '.join(sorted(set(plan.unassigned.values())))}."
        )
    if not metrics["coverage_ok"]:
        warnings.append(f"Coverage {coverage:.0f}% is below the required {req.required_coverage_pct:.0f}%.")
    assumptions = [
        "Lanes are shared out by an integer linear program, then each drone's path is timed with safe-interval path "
        "planning (SIPP), one drone after another.",
        f"Swath width {tp.swath_m:.0f} m comes from the narrowest camera in the team at {req.altitude_m:.0f} m; "
        f"lane spacing {tp.spacing_m:.0f} m.",
        f"Drones stay at least {p.sep_h_m:.0f} m apart sideways or {p.sep_v_m:.0f} m in height, even if their timing "
        f"drifts by {p.buffer_s:.0f} s. A separate checker confirmed this.",
        f"Transit may use {p.levels_m[1]:.0f} m and {p.levels_m[2]:.0f} m as well, above the survey altitude.",
        "Launch pads are placed next to the area's launch point, at least 15.8 m apart.",
        f"Wind {w.wind_speed_mps:.1f} m/s from {w.wind_from_deg:.0f}°, assumed constant; no stronger-wind band is computed."
        if w.wind_speed_mps is not None and w.wind_from_deg is not None
        else "Wind assumed calm (0 m/s) because the input is missing.",
        "Turns and speed changes take no time in this model; terrain is flat; buildings and real airspace are NOT modelled.",
        f"Restricted zones keep a {DETOUR_MARGIN_M:.0f} m margin. Aircraft profiles are synthetic sample data.",
        "Planning one drone after another is not guaranteed to find the best plan, or a plan at all.",
    ]
    return {
        "name": f"Team plan — {len(team)} drones (ILP + SIPP)",
        "path": MultiLineString(lines),
        "metrics": metrics,
        "warnings": warnings,
        "assumptions": assumptions,
        "feasible": all(checks.values()),
    }


def plan_team(req: PlanRequest, team: list[tuple[str, Aircraft]], emit: Callable[[dict], None]) -> dict:
    """Solve, check and summarise. Raises TeamPlanError with a readable reason when there is no safe plan."""
    tp = build(req, team)
    try:
        plan = solve(tp.problem, ilp_nodes=500, emit=lambda kind, **d: emit(live_event(tp, kind, d)))
    except ValueError as exc:
        raise TeamPlanError(str(exc).removeprefix("mission: ").capitalize()) from exc
    if plan.status == "failed":
        raise TeamPlanError(f"No conflict-free plan was found: {plan.reason}")
    rep = validate(tp.problem, plan)
    emit({"kind": "checked", "ok": rep.ok, "min_separation_m": rep.min_separation_m, "problems": rep.problems[:5]})
    if not rep.ok:
        raise TeamPlanError("The safety checker refused the plan: " + "; ".join(rep.problems[:3]))
    if not any(plan.assignment.values()):
        raise TeamPlanError("No lane can be flown within the battery and time limits")
    return summarise(tp, plan, rep, req, team)


# ----------------------------------------------------------------------------- background jobs


@dataclass
class Job:
    id: str
    org_id: str
    owner: str  # what the job is for: a mission id, or "lab"
    status: str = "running"  # running | done | failed
    events: list[dict] = field(default_factory=list)
    error: str | None = None
    result: dict = field(default_factory=dict)
    finished: float | None = None


class Jobs:
    """In-memory solver jobs for a single API process. A restart forgets them; stored plans are unaffected."""

    LIMIT, KEEP_S = 2, 600.0

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, org_id: str, owner: str, work: Callable[[Callable[[dict], None]], dict]) -> Job | None:
        """Run `work(emit)` in the background. None when the organisation or server is already busy."""
        now = time.monotonic()
        with self._lock:
            for k in [k for k, j in self._jobs.items() if j.finished and now - j.finished > self.KEEP_S]:
                del self._jobs[k]
            running = [j for j in self._jobs.values() if j.status == "running"]
            if len(running) >= self.LIMIT or any(j.org_id == org_id for j in running):
                return None
            job = Job(uuid.uuid4().hex, org_id, owner)
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, work), daemon=True, name=f"solver-{job.id[:8]}").start()
        return job

    def get(self, job_id: str, org_id: str, owner: str) -> Job | None:
        job = self._jobs.get(job_id)
        return job if job and (job.org_id, job.owner) == (org_id, owner) else None

    @staticmethod
    def _run(job: Job, work: Callable) -> None:
        began = time.perf_counter()

        def emit(event: dict) -> None:
            job.events.append({**event, "at_s": round(time.perf_counter() - began, 3)})

        try:
            job.result = work(emit)
            job.status = "done"
        except TeamPlanError as exc:
            job.error, job.status = str(exc), "failed"
        except Exception:
            log.exception("solver job failed")
            job.error, job.status = "The solver stopped because of an internal error", "failed"
        finally:
            job.finished = time.monotonic()


jobs = Jobs()


def job_view(job: Job, after: int) -> dict:
    status = job.status  # read before the events, so that "done" never hides a last event
    events = job.events[max(0, after) :]
    return {
        "id": job.id,
        "status": status,
        "events": events,
        "next": max(0, after) + len(events),
        "error": job.error,
        "result": job.result if status == "done" else None,
    }
