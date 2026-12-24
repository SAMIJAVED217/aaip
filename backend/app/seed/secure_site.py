"""Second demo: a FICTIONAL secure storage depot watched by its own operator.

It shows protective monitoring of a fence line, a yard and stores: what changed, which reports disagree, and which
explanations are innocent. It never identifies people or vehicles. The organisation is separate from the main demo,
so it can be added to an existing database.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from shapely.geometry import Polygon
from sqlalchemy.orm import Session

from app.domain import merged_settings
from app.models import (
    AircraftProfile,
    DataSource,
    Event,
    EventObservation,
    Mission,
    MissionConstraint,
    MonitoredArea,
    Observation,
    Organization,
    TelemetryReading,
    User,
)
from app.seed.world import encode
from app.services import alerts, analysis, audit
from app.services.assets import store_image
from app.services.geo import point, to_geom
from app.services.missions import build_checklist, compute_routes
from app.services.security import hash_password
from app.services.storage import get_storage

ORG_ID = "ORG-RIDGELINE"
IMAGES = Path(__file__).parent / "images"
W, H_PX, GSD_M = 1200, 896, 0.2
# open ocean, like the main demo, so no real place is shown
NORTH, WEST = 31.0, -142.0
SOUTH = NORTH - H_PX * GSD_M / 110_852.0
EAST = WEST + W * GSD_M / (111_320.0 * 0.857167)

AREAS = {
    "AREA-SEC-PERIM": (
        "South Perimeter & Gate",
        "Fence line, vehicle gate and open ground outside.",
        (330, 600, 900, 820),
    ),
    "AREA-SEC-YARD": ("Vehicle Yard", "Parking, deliveries and site works.", (630, 170, 1020, 410)),
    "AREA-SEC-CORE": ("Stores Buildings", "Four stores buildings and the roads between them.", (170, 180, 620, 620)),
}


def _ll(x: float, y: float) -> tuple[float, float]:
    return NORTH - y / H_PX * (NORTH - SOUTH), WEST + x / W * (EAST - WEST)


def _pt(x, y):
    return point(*_ll(x, y))


def _d(x, y) -> dict:
    lat, lon = _ll(x, y)
    return {"lat": lat, "lon": lon}


def _poly(x0, y0, x1, y1) -> Polygon:
    return Polygon([_ll(x, y)[::-1] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])


def _picture(name: str, brightness: float = 1.0, seed: int = 0) -> np.ndarray:
    a = np.asarray(Image.open(IMAGES / name).convert("RGB")).astype(np.float32) * brightness
    return (a + np.random.default_rng(seed).normal(0, 1.5, a.shape)).clip(0, 255).astype(np.uint8)


def seed(db: Session, now: datetime | None = None) -> dict:
    now = (now or datetime.now(UTC)).replace(microsecond=0)

    def ago(h: float) -> datetime:
        return now - timedelta(hours=h)

    org = Organization(
        id=ORG_ID, name="Ridgeline Secure Depot (Fictional Demo)", slug="ridgeline-demo", is_demo=True, settings={}
    )
    db.add(org)
    db.flush()
    pw = hash_password("demo-password")
    users = {}
    for role, name in (
        ("admin", "Depot Administrator (Demo)"),
        ("supervisor", "Security Supervisor (Demo)"),
        ("analyst", "Site Analyst (Demo)"),
        ("operator", "Flight Operations (Demo)"),
    ):
        users[role] = User(
            id=f"USR-RL-{role.upper()}",
            org_id=ORG_ID,
            email=f"{role}@ridgeline.demo",
            full_name=name,
            password_hash=pw,
            role_id=role,
        )
        db.add(users[role])

    for aid, (name, desc, box) in AREAS.items():
        x0, y0, x1, y1 = box
        db.add(
            MonitoredArea(
                id=aid,
                org_id=ORG_ID,
                name=name,
                description=desc,
                kind="monitored",
                boundary=to_geom(_poly(*box)),
                sectors=[],
                assets=[],
                launch_point=_d(943, 600),
                observation_schedule_hours=24,
                is_fictional=True,
            )
        )
    db.add(
        MonitoredArea(
            id="AREA-SEC-POWER",
            org_id=ORG_ID,
            name="Power compound — no overflight",
            description="Energised equipment inside its own fence.",
            kind="restricted",
            boundary=to_geom(_poly(650, 410, 840, 568)),
            is_fictional=True,
        )
    )
    db.flush()

    # ---- sources
    sources = {}
    for sid, name, stype, adapter, interval, xy, area in (
        ("SRC-RL-UAV", "Patrol drone telemetry (simulated)", "drone_telemetry", "sim_drone_telemetry", 15, None, None),
        ("SRC-RL-CAM", "Gate camera (simulated)", "fixed_camera", "sim_camera", 300, (370, 670), "AREA-SEC-PERIM"),
        ("SRC-RL-WX", "Depot weather station (simulated)", "weather", "sim_weather", 300, (1015, 300), None),
        (
            "SRC-RL-FENCE",
            "Fence vibration log, south line",
            "environmental_sensor",
            "static_dataset",
            None,
            (590, 712),
            "AREA-SEC-PERIM",
        ),
        ("SRC-RL-PATROL", "Guard patrol reports", "human_report", "manual_entry", None, None, None),
        ("SRC-RL-WORKS", "Works and delivery register", "human_report", "manual_entry", None, None, None),
    ):
        s = DataSource(
            id=sid,
            org_id=ORG_ID,
            name=name,
            source_type=stype,
            adapter=adapter,
            expected_interval_s=interval,
            reliability={"score": 0.8 if interval else 0.6, "basis": "Synthetic sample"},
            area_id=area,
            location=_pt(*xy) if xy else None,
            is_simulated=adapter != "manual_entry",
            last_success_at=now if interval else ago(5),
            last_attempt_at=now if interval else ago(5),
        )
        sources[sid] = s
        db.add(s)
    sources["SRC-RL-WX"].config = {"wind_base": 4.5, "wind_dir": 210, "forecast_rain_24h_mm": 0.0}
    db.flush()

    rng = random.Random(7)
    for i in range(24 * 12):
        t = ago(29) + timedelta(minutes=5 * i)
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id="SRC-RL-FENCE",
                kind="sensor",
                recorded_at=t,
                ingested_at=t,
                location=sources["SRC-RL-FENCE"].location,
                values={"vibration_mm_s": round(rng.uniform(0.1, 0.5), 2)},
            )
        )
    db.add(
        TelemetryReading(
            org_id=ORG_ID,
            data_source_id="SRC-RL-FENCE",
            kind="sensor",
            recorded_at=ago(5),
            ingested_at=ago(5),
            location=sources["SRC-RL-FENCE"].location,
            values={"vibration_mm_s": 4.8},
        )
    )
    db.add(
        TelemetryReading(
            org_id=ORG_ID,
            data_source_id="SRC-RL-WX",
            kind="weather",
            recorded_at=now,
            ingested_at=now,
            location=sources["SRC-RL-WX"].location,
            values={"temp_c": 18.0, "rh_pct": 55, "wind_mps": 4.5, "wind_from_deg": 210, "rain_mm": 0, "rain_mm_h": 0},
        )
    )

    for i, (cs, name) in enumerate(
        (("PATROL-1", "Patrol quad (synthetic)"), ("PATROL-2", "Patrol quad #2 (synthetic)"))
    ):
        dock = _d(925 + i * 36, 600)
        db.add(
            AircraftProfile(
                id=cs,
                org_id=ORG_ID,
                callsign=cs,
                name=name,
                airframe="multirotor",
                role="visual",
                cruise_speed_mps=6,
                max_flight_time_min=35,
                battery_capacity_wh=98,
                cruise_power_w=165,
                hover_power_w=180,
                climb_rate_mps=3,
                max_wind_mps=11,
                camera_hfov_deg=70,
                default_altitude_m=30,
                sensors=["RGB 20 MP"],
                telemetry_source_id="SRC-RL-UAV",
                dock_location=dock,
            )
        )
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id="SRC-RL-UAV",
                kind="drone_position",
                recorded_at=now,
                ingested_at=now,
                location=point(dock["lat"], dock["lon"]),
                values={"callsign": cs, "state": "docked", "battery_pct": 100.0, "alt_m": 0, "speed_mps": 0},
            )
        )
    db.flush()

    # ---- pictures
    before, after = _picture("secure_before.jpg", 1.0, 1), _picture("secure_after.jpg", 0.95, 2)
    small = cv2.resize(before, (1600, round(H_PX * 1600 / W)), interpolation=cv2.INTER_CUBIC)
    get_storage().put(f"{ORG_ID}/basemap.jpg", encode(small, "JPEG", 88))
    org.settings = {
        "map": {
            "basemap_key": f"{ORG_ID}/basemap.jpg",
            "basemap_bounds": {"north": NORTH, "south": SOUTH, "west": WEST, "east": EAST},
            "center": {"lat": (NORTH + SOUTH) / 2, "lon": (WEST + EAST) / 2},
        }
    }
    settings = merged_settings(org.settings)
    images = {}
    for key, aid, label in (
        ("PERIM", "AREA-SEC-PERIM", "South perimeter"),
        ("YARD", "AREA-SEC-YARD", "Vehicle yard"),
        ("CORE", "AREA-SEC-CORE", "Stores buildings"),
    ):
        x0, y0, x1, y1 = AREAS[aid][2]
        north, west = _ll(x0, y0)
        south, east = _ll(x1, y1)
        for tag, arr, hours, when in (("A", before, 27, "yesterday's patrol"), ("B", after, 3, "latest patrol")):
            iid = f"IMG-RL-{key}-{tag}"
            images[iid] = store_image(
                db,
                org_id=ORG_ID,
                data=encode(cv2.resize(arr[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), "PNG"),
                title=f"{label}: {when}",
                filename=f"{iid.lower()}.png",
                captured_at=ago(hours),
                data_source_id="SRC-RL-UAV",
                area_id=aid,
                geo={"north": north, "south": south, "west": west, "east": east, "gsd_m": GSD_M / 2},
                tags=["synthetic", "demo"],
                is_synthetic=True,
                asset_id=iid,
            )
    db.flush()

    # ---- observations and events
    obs = {}
    P_, Y_, C_ = AREAS
    for oid, hours, src, aid, cat, title, desc, xy, info, status, assertion, pics in (
        ("OBS-RL-01", 27, "SRC-RL-UAV", P_, "routine_inspection", "South fence complete on routine patrol",
         "No gap or damage visible along the south line.", (590, 712), "observed_fact", "Verified", "present", ["IMG-RL-PERIM-A"]),
        ("OBS-RL-02", 5, "SRC-RL-FENCE", P_, "infrastructure_damage", "Strong vibration on the south fence",
         "One reading of 4.8 mm/s; normal is below 0.5. A vehicle, an animal, wind-blown debris or contact with the fence could "
         "cause this.", (590, 712), "observed_fact", "New", "present", []),
        ("OBS-RL-03", 4, "SRC-RL-PATROL", P_, "infrastructure_damage", "Guard patrol reports the south fence intact",
         "Checked from the inside road, in the dark. The patrol did not walk the outside of the fence.", (590, 705),
         "unverified_report", "New", "absent", []),
        ("OBS-RL-04", 3, "SRC-RL-UAV", P_, "infrastructure_damage", "Gap in the south fence with worn ground through it",
         "About 10 m of fence is down in the latest picture, with bare ground running through the opening.", (590, 712),
         "observed_fact", "New", "present", ["IMG-RL-PERIM-B"]),
        ("OBS-RL-05", 3, "SRC-RL-UAV", P_, "other", "Two parked vehicles outside the south fence",
         "Not present in yesterday's picture. The picture does not show who they belong to or why they are there.",
         (560, 772), "observed_fact", "New", "present", ["IMG-RL-PERIM-B"]),
        ("OBS-RL-06", 3, "SRC-RL-UAV", Y_, "construction_change", "Crane and container in the yard",
         "Visible in the latest picture and not in yesterday's.", (925, 352), "observed_fact", "New", "present", ["IMG-RL-YARD-B"]),
        ("OBS-RL-07", 26, "SRC-RL-WORKS", Y_, "construction_change", "Crane delivery booked for the yard",
         "Booked in the works register. The register does not mention a container.", (925, 352), "unverified_report",
         "Under Review", "present", []),
        ("OBS-RL-08", 3, "SRC-RL-UAV", C_, "routine_inspection", "Stores buildings: no visible change",
         "Comparison with yesterday's picture found no changed regions.", (395, 400), "observed_fact", "Verified", "present",
         ["IMG-RL-CORE-B"]),
    ):  # fmt: skip
        o = Observation(
            id=oid,
            org_id=ORG_ID,
            data_source_id=src,
            area_id=aid,
            category=cat,
            title=title,
            description=desc,
            location=_pt(*xy),
            observed_at=ago(hours),
            ingested_at=ago(hours) + timedelta(minutes=2),
            information_class=info,
            assertion=assertion,
            status=status,
            measurements={"vibration_mm_s": 4.8} if oid == "OBS-RL-02" else {},
            is_simulated=True,
        )
        o.assets = [images[p] for p in pics]
        db.add(o)
        obs[oid] = o
    db.flush()

    for eid, aid, cat, title, desc, xy, status, supporting, against in (
        ("EVT-RL-1", P_, "infrastructure_damage", "Possible gap in the south fence",
         "The sensor and the drone picture suggest damage; the night patrol reported the fence intact. Needs a check on foot.",
         (590, 712), "Conflicting", ["OBS-RL-02", "OBS-RL-04"], ["OBS-RL-03"]),
        ("EVT-RL-2", P_, "other", "Unexplained vehicles outside the south fence",
         "Being near the fence gap does not show a link. Check visitor and contractor records first.", (560, 772), "New",
         ["OBS-RL-05"], []),
        ("EVT-RL-3", Y_, "construction_change", "New equipment in the vehicle yard",
         "The crane matches a booked delivery. The container is not in the register.", (925, 352),
         "Under Review", ["OBS-RL-06", "OBS-RL-07"], []),
    ):  # fmt: skip
        linked = [obs[i] for i in supporting + against]
        db.add(
            Event(
                id=eid,
                org_id=ORG_ID,
                area_id=aid,
                category=cat,
                title=title,
                description=desc,
                location=_pt(*xy),
                first_observed_at=min(o.observed_at for o in linked),
                last_observed_at=max(o.observed_at for o in linked),
                status=status,
            )
        )
        db.flush()
        for i in supporting + against:
            relation = "contradicting" if i in against else "supporting"
            db.add(EventObservation(event_id=eid, observation_id=i, relation=relation))
            obs[i].event_id = eid
            if relation == "contradicting":
                obs[i].status = "Conflicting"
    db.flush()

    for key, title in (
        ("PERIM", "South perimeter: yesterday vs latest"),
        ("YARD", "Vehicle yard: yesterday vs latest"),
        ("CORE", "Stores buildings: yesterday vs latest"),
    ):
        analysis.run_comparison(
            db,
            org_id=ORG_ID,
            before=images[f"IMG-RL-{key}-A"],
            after=images[f"IMG-RL-{key}-B"],
            title=title,
            settings=settings,
            user=users["analyst"],
            comparison_id=f"CMP-RL-{key}",
        )

    # ---- a follow-up flight waiting for a supervisor
    m = Mission(
        id="MSN-RL-1",
        org_id=ORG_ID,
        name="South fence re-check",
        description="",
        objective_type="protective_monitoring",
        objective="Visual check of the south fence line and gate after the sensor reading and conflicting reports.",
        area_id="AREA-SEC-PERIM",
        planned_start=now + timedelta(hours=1),
        data_source_id="SRC-RL-UAV",
        aircraft_id="PATROL-1",
        required_coverage_pct=90,
        status="Draft",
        created_by=users["operator"].id,
        reviewer_id=users["supervisor"].id,
        created_at=ago(1),
    )
    db.add(m)
    db.flush()
    for kind, value, unit in (
        ("max_flight_minutes", 25, "min"),
        ("battery_reserve_pct", 25, "%"),
        ("max_wind_mps", 10, "m/s"),
        ("altitude_m", 30, "m"),
        ("sidelap_pct", 30, "%"),
        ("no_precipitation", 1, "flag"),
    ):
        m.constraints.append(MissionConstraint(kind=kind, value=value, unit=unit))
    db.flush()
    compute_routes(db, m, settings)
    m.checklist = build_checklist(db, m, settings)
    m.status = "Awaiting Review"

    alerts.evaluate(db, ORG_ID, settings, now)
    audit.record(
        db,
        org_id=ORG_ID,
        actor=None,
        action="seed",
        entity_type="organization",
        entity_id=ORG_ID,
        summary="Fictional secure-site demo added (all data synthetic)",
    )
    db.commit()
    return {"org": ORG_ID, "observations": len(obs), "routes": len(m.routes)}
