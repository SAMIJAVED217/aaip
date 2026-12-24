"""Mission lifecycle, simulated execution, checklists and post-mission summaries.

Execution is *simulated only*: progress is computed from elapsed wall-clock time
multiplied by a speed-up factor and interpolated along the selected route. No
command is ever sent to an aircraft and there is no code path that could.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import UTC, datetime

from shapely.geometry import LineString
from shapely.ops import linemerge
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import MISSION_TRANSITIONS
from app.models import AircraftProfile, DataSource, Mission, MissionRoute, MonitoredArea, User
from app.services.freshness import fmt_age, source_health
from app.services.geo import LocalProjection, from_geom

CHECKLIST_BANNER = (
    "TEMPLATE — generated from simulated plan data. Must be validated against the operator's aircraft "
    "documentation, applicable aviation regulations and approved operating procedures before any real flight."
)


class TransitionError(ValueError):
    pass


def check_transition(mission: Mission, action: str, user: User) -> str:
    if action not in MISSION_TRANSITIONS:
        raise TransitionError(f"Unknown action '{action}'")
    allowed_from, to_status, perm = MISSION_TRANSITIONS[action]
    if perm not in user.permission_codes:
        raise PermissionError(f"Action '{action}' requires permission '{perm}'")
    if mission.status not in allowed_from:
        raise TransitionError(f"Cannot {action.replace('_', ' ')} a mission in status '{mission.status}'")
    if action == "submit" and not mission.selected_route_id:
        raise TransitionError("Run the route simulation and select a route before submitting for review")
    if action == "approve" and mission.created_by == user.id:
        raise PermissionError("Separation of duties: the mission author cannot approve their own plan")
    return to_status


def route_line(route: MissionRoute) -> LineString:
    g = from_geom(route.path)
    merged = linemerge(g) if g.geom_type == "MultiLineString" else g
    if merged.geom_type == "MultiLineString":
        coords = [c for part in merged.geoms for c in part.coords]
        merged = LineString(coords)
    return merged


def simulated_aircraft(mission: Mission, route: MissionRoute | None) -> set[str]:
    """Ids of the aircraft that take part in the mission's selected plan."""
    team = (route.metrics.get("team") if route else None) or {}
    return {d["aircraft_id"] for d in team.get("drones", [])} or {mission.aircraft_id}


def simulation_state(mission: Mission, route: MissionRoute | None, now: datetime | None = None) -> dict:
    sim = mission.simulation or {}
    if not sim.get("started_at") or route is None:
        return {"active": False, "progress": 0.0}
    now = now or datetime.now(UTC)
    started = datetime.fromisoformat(sim["started_at"])
    if mission.status != "Simulated In Progress" and sim.get("finished_at"):
        progress = 1.0
    else:
        elapsed = (now - started).total_seconds() * sim.get("speedup", 30)
        progress = min(1.0, elapsed / max(sim.get("duration_s", 1), 1))
    if route.metrics.get("team"):
        return _team_state(mission, route, sim, progress)
    line = route_line(route)
    proj = LocalProjection(line.centroid.y, line.centroid.x)
    local = proj.to_local(line)
    p = local.interpolate(progress * local.length)
    lon, lat = proj.lonlat(p.x, p.y)
    used = route.metrics.get("battery_used_pct", 0) * progress
    return {
        "active": mission.status == "Simulated In Progress",
        "progress": round(progress, 4),
        "position": {"lat": lat, "lon": lon},
        "battery_pct": round(100 - used, 1),
        "elapsed_sim_min": round(progress * sim.get("duration_s", 0) / 60, 1),
        "planned_min": round(sim.get("duration_s", 0) / 60, 1),
        "speedup": sim.get("speedup", 30),
        "finished": progress >= 1.0,
        "label": "SIMULATED — no aircraft is being controlled",
    }


def _team_state(mission: Mission, route: MissionRoute, sim: dict, progress: float) -> dict:
    """Positions of every drone at the same moment of the timed plan."""
    team = route.metrics["team"]
    t = progress * team["duration_s"]
    drones = []
    for d in team["drones"]:
        path = d["path"]
        i = max(1, min(bisect_right([w[0] for w in path], t), len(path) - 1))
        a, b = path[i - 1], path[min(i, len(path) - 1)]
        u = min(1.0, max(0.0, (t - a[0]) / (b[0] - a[0]))) if b[0] > a[0] else 1.0
        lat, lon, alt = (p + u * (q - p) for p, q in zip(a[1:], b[1:], strict=True))
        end = path[-1][0]
        drones.append(
            {
                "aircraft_id": d["aircraft_id"],
                "callsign": d["callsign"],
                "position": {"lat": lat, "lon": lon},
                "alt_m": round(alt, 1),
                # energy is spread evenly over the drone's own mission time
                "battery_pct": round(100 - d["battery_used_pct"] * (min(1.0, t / end) if end else 1.0), 1),
                "finished": t >= end,
            }
        )
    lead = next((d for d in drones if d["aircraft_id"] == mission.aircraft_id), drones[0])
    return {
        "active": mission.status == "Simulated In Progress",
        "progress": round(progress, 4),
        "position": lead["position"],
        "battery_pct": lead["battery_pct"],
        "drones": drones,
        "elapsed_sim_min": round(t / 60, 1),
        "planned_min": round(team["duration_s"] / 60, 1),
        "speedup": sim.get("speedup", 30),
        "finished": progress >= 1.0,
        "label": "SIMULATED — no aircraft is being controlled",
    }


def _band(m: dict) -> str:
    r = m.get("battery_range_pct")
    return f"wind band {r}" if r else "no wind band computed"


def build_checklist(db: Session, mission: Mission, settings: dict) -> dict:
    ac = db.get(AircraftProfile, mission.aircraft_id)
    route = db.get(MissionRoute, mission.selected_route_id) if mission.selected_route_id else None
    m = route.metrics if route else {}
    cons = {c.kind: c for c in mission.constraints}
    team = [d["callsign"] for d in (m.get("team") or {}).get("drones", [])]
    reserve = cons.get("battery_reserve_pct").value if cons.get("battery_reserve_pct") else 25
    wx = db.scalars(
        select(DataSource).where(DataSource.org_id == mission.org_id, DataSource.source_type == "weather")
    ).first()
    wx_h = source_health(wx, settings) if wx else None
    srcs = db.scalars(
        select(DataSource).where(DataSource.org_id == mission.org_id, DataSource.config_status == "configured")
    ).all()
    degraded = [(s, source_health(s, settings)) for s in srcs]
    degraded = [(s, h) for s, h in degraded if h["status"] in ("stale", "offline", "delayed")]

    def item(text, ref=None):
        return {"text": text, "checked": False, "ref": ref}

    sections = [
        {
            "key": "readiness",
            "title": "Pre-mission readiness",
            "items": [
                item(f"Mission objective reviewed and authorised: {mission.objective[:120]}"),
                item(
                    f"Aircraft {ac.callsign} ({ac.name}) airworthiness and maintenance status confirmed"
                    if ac
                    else "Aircraft assigned"
                ),
                *(
                    [
                        item(f"Every drone in the team confirmed ready: {', '.join(team)}"),
                        item("One remote pilot, or an authorised multi-drone arrangement, assigned per drone"),
                        item("Launch pads marked and spaced as planned; take-off order and times briefed"),
                    ]
                    if team
                    else []
                ),
                item("Remote pilot qualification and currency confirmed for this operation type"),
                item("Site access permission and facility notification completed"),
                item("Selected route reviewed on map, including restricted-zone detours", route.id if route else None),
            ],
        },
        {
            "key": "weather",
            "title": "Weather review",
            "items": [
                item(
                    f"Wind check: plan used {m.get('wind_factor') and 'live sample' or 'no'} wind data; aircraft limit "
                    f"{ac.max_wind_mps if ac else '?'} m/s; confirm on-site anemometer reading"
                ),
                item(
                    f"Weather source {wx.name if wx else 'NONE'} status: {wx_h['status'] if wx_h else 'missing'}"
                    f"{' — ' + wx_h['reason'] if wx_h else ''}",
                    wx.id if wx else None,
                ),
                item("Precipitation, visibility and temperature within aircraft limits"),
            ],
        },
        {
            "key": "battery",
            "title": "Battery reserve verification",
            "items": [
                item(
                    f"Simulated battery use {m.get('battery_used_pct', '?')}% ({_band(m)}); "
                    f"required reserve {reserve:.0f}% — confirm with actual pack state of charge"
                ),
                item("Battery cycle count / health within manufacturer limits; packs temperature-conditioned"),
                item("Spare charged pack available for contingency return"),
            ],
        },
        {
            "key": "sensors",
            "title": "Sensor and data-source checks",
            "items": [
                item("Camera/thermal payload calibrated; storage cleared; time sync verified"),
                *[
                    item(f"{s.name} is {h['status'].upper()} ({h['reason']}) — account for missing coverage", s.id)
                    for s, h in degraded
                ],
            ],
        },
        {
            "key": "comms",
            "title": "Communication-loss procedures",
            "items": [
                item(
                    "Return-to-home altitude set above highest obstacle on route (obstacles not modelled in simulation)"
                ),
                item("Link-loss behaviour configured per aircraft manual; tested on ground"),
                item("Radio/phone contact with facility control room confirmed"),
            ],
        },
        {
            "key": "emergency",
            "title": "Emergency landing considerations",
            "items": [
                item("Emergency landing areas identified clear of people, the switchyard and the intake channel"),
                item("Fire extinguisher suitable for lithium batteries on site"),
                item("Emergency contacts and incident-reporting procedure available"),
            ],
        },
        {
            "key": "data_quality",
            "title": "Data-quality review",
            "items": [
                item(
                    f"Planned coverage {m.get('coverage_pct', '?')}% vs required {mission.required_coverage_pct:.0f}%; "
                    f"{m.get('gap_count', '?')} gap(s) noted"
                ),
                item("Image overlap and ground sample distance adequate for the inspection objective"),
            ],
        },
        {
            "key": "evidence",
            "title": "Post-mission evidence preservation",
            "items": [
                item("Original imagery and flight logs uploaded unmodified; checksums recorded"),
                item("Observations created for each finding with source and timestamp"),
                item("Any conflicting or uncertain results flagged for analyst review"),
            ],
        },
    ]
    return {"banner": CHECKLIST_BANNER, "generated_at": datetime.now(UTC).isoformat(), "sections": sections}


def build_summary(db: Session, mission: Mission) -> dict:
    route = db.get(MissionRoute, mission.selected_route_id) if mission.selected_route_id else None
    area = db.get(MonitoredArea, mission.area_id)
    ac = db.get(AircraftProfile, mission.aircraft_id)
    m = route.metrics if route else {}
    sim = mission.simulation or {}
    return {
        "label": "POST-MISSION SUMMARY — SIMULATION",
        "mission_id": mission.id,
        "area": area.name if area else None,
        "aircraft": ", ".join(d["callsign"] for d in m["team"]["drones"])
        if m.get("team")
        else (ac.callsign if ac else None),
        "route": {"id": route.id, "name": route.name} if route else None,
        "planned": {
            k: m.get(k)
            for k in ("distance_m", "duration_min", "battery_used_pct", "coverage_pct", "gap_count", "gap_area_m2")
        },
        "simulated": {
            "started_at": sim.get("started_at"),
            "finished_at": sim.get("finished_at"),
            "speedup": sim.get("speedup"),
            "final_battery_pct": round(100 - m.get("battery_used_pct", 0), 1),
        },
        "notes": [
            "The simulation replays the planned route; it does not generate imagery or new observations.",
            "Coverage and battery figures are the planner's estimates, not measured values.",
            f"{m.get('gap_count', 0)} coverage gap(s) totalling {m.get('gap_area_m2', 0)} m² remain unobserved.",
        ],
        "generated_at": datetime.now(UTC).isoformat(),
    }


def weather_for_planning(db: Session, org_id: str, settings: dict) -> dict:
    """Latest weather reading + health for the planner."""
    from app.models import TelemetryReading  # local import avoids cycle

    row = db.execute(
        select(TelemetryReading, DataSource)
        .join(DataSource, DataSource.id == TelemetryReading.data_source_id)
        .where(TelemetryReading.org_id == org_id, TelemetryReading.kind == "weather")
        .order_by(TelemetryReading.recorded_at.desc())
        .limit(1)
    ).first()
    if not row:
        return {}
    r, s = row
    rec = r.recorded_at if r.recorded_at.tzinfo else r.recorded_at.replace(tzinfo=UTC)
    age = (datetime.now(UTC) - rec).total_seconds()
    return {
        "wind_speed_mps": r.values.get("wind_mps"),
        "wind_from_deg": r.values.get("wind_from_deg"),
        "precip_mm_h": r.values.get("rain_mm_h", r.values.get("rain_mm")),
        "observed_at": rec.isoformat(),
        "age_s": age,
        "age_label": fmt_age(age),
        "source_id": s.id,
        "source_name": s.name,
    }


# ----------------------------------------------------------------------------- route computation


def constraint_value(mission: Mission, kind: str, default: float | None = None) -> float | None:
    for c in mission.constraints:
        if c.kind == kind:
            return c.value
    return default


def performance(ac: AircraftProfile):
    from app.services import planner

    return planner.Aircraft(
        ac.callsign,
        ac.airframe,
        ac.cruise_speed_mps,
        ac.max_flight_time_min,
        ac.battery_capacity_wh,
        ac.cruise_power_w,
        ac.hover_power_w,
        ac.climb_rate_mps,
        ac.max_wind_mps,
        ac.camera_hfov_deg,
    )


def plan_request(db: Session, mission: Mission, settings: dict):
    """Everything the planners need to know about a mission."""
    from shapely.geometry import Polygon

    from app.services import planner

    area = db.get(MonitoredArea, mission.area_id)
    ac = db.get(AircraftProfile, mission.aircraft_id)
    aoi = from_geom(mission.custom_aoi) if mission.custom_aoi is not None else from_geom(area.boundary)
    restricted = [
        (r.id, r.name, from_geom(r.boundary))
        for r in db.scalars(
            select(MonitoredArea).where(MonitoredArea.org_id == mission.org_id, MonitoredArea.kind == "restricted")
        )
    ]
    launch = area.launch_point or {"lat": aoi.centroid.y, "lon": aoi.centroid.x}
    wx = weather_for_planning(db, mission.org_id, settings)
    return planner.PlanRequest(
        aoi=Polygon(aoi.exterior.coords),
        launch_lat=launch["lat"],
        launch_lon=launch["lon"],
        aircraft=performance(ac),
        altitude_m=constraint_value(mission, "altitude_m", ac.default_altitude_m),
        sidelap_pct=constraint_value(mission, "sidelap_pct", 30),
        max_flight_min=constraint_value(mission, "max_flight_minutes"),
        reserve_pct=constraint_value(mission, "battery_reserve_pct", 25),
        max_wind_mps=constraint_value(mission, "max_wind_mps"),
        no_precipitation=bool(constraint_value(mission, "no_precipitation", 1)),
        required_coverage_pct=mission.required_coverage_pct,
        weather=planner.Weather(
            **{
                k: wx.get(k)
                for k in (
                    "wind_speed_mps",
                    "wind_from_deg",
                    "precip_mm_h",
                    "observed_at",
                    "age_s",
                    "source_id",
                    "source_name",
                )
            }
        ),
        restricted=restricted,
    )


def compute_routes(db: Session, mission: Mission, settings: dict) -> list[MissionRoute]:
    """Run the planning simulator and replace the mission's candidate routes, including any team plan."""
    from app.services import planner
    from app.services.geo import to_geom

    req = plan_request(db, mission, settings)
    results = planner.plan(req)
    for r in list(mission.routes):
        db.delete(r)
    db.flush()
    mission.routes = []
    out = []
    for r in results:
        route = MissionRoute(
            mission_id=mission.id,
            name=r.name,
            pattern=r.pattern,
            path=to_geom(r.path_wgs84),
            metrics=r.metrics,
            assumptions=r.assumptions,
            warnings=r.warnings,
            feasible=r.feasible,
            recommended=r.recommended,
        )
        mission.routes.append(route)
        out.append(route)
    db.flush()
    rec = next((r for r in out if r.recommended), None)
    mission.selected_route_id = rec.id if rec else None
    return out
