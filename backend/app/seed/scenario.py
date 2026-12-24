"""Demo scenario: "Critical Infrastructure Protection and Environmental Monitoring".

Everything here is FICTIONAL: the organisation, facility, people (role-named
demo accounts only), sources, imagery, telemetry and incidents. Timestamps are
relative to the moment of seeding so freshness logic behaves realistically.

Run:  python -m app.seed.scenario --reset
"""

from __future__ import annotations

import argparse
import math
import random
from datetime import UTC, datetime, timedelta

from shapely.geometry import Polygon
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.db import Base, SessionLocal, engine
from app.domain import PERMISSIONS, ROLES, merged_settings
from app.models import (
    AircraftProfile,
    AnalystReview,
    ChangeFinding,
    DataSource,
    Event,
    EventLink,
    EventObservation,
    FeedbackItem,
    IntelligenceReport,
    Mission,
    MissionConstraint,
    MonitoredArea,
    Observation,
    Organization,
    Permission,
    Role,
    TelemetryReading,
    User,
)
from app.seed import world
from app.seed.geography import (
    AREAS,
    BOUNDS,
    DOCK_PX,
    GSD_M,
    RESTRICTED,
    SOURCE_LOCATIONS_PX,
    asset_px,
    coast_x,
    crop_geo,
    px_poly_to_lonlat,
    px_to_latlon,
)
from app.services import alerts, analysis, audit, correlation, forecasting, reports
from app.services.assets import store_image
from app.services.geo import point, to_geom
from app.services.missions import build_checklist, build_summary, compute_routes
from app.services.security import hash_password
from app.services.storage import get_storage

ORG_ID = "ORG-HARBORLINE"
ORG2_ID = "ORG-NORTHWIND"
DEMO_PASSWORD = "demo-password"


def P(x, y):
    lat, lon = px_to_latlon(x, y)
    return point(lat, lon)


def LL(x, y):
    lat, lon = px_to_latlon(x, y)
    return {"lat": lat, "lon": lon}


def ensure_roles(db: Session) -> None:
    for code, desc in PERMISSIONS.items():
        if not db.get(Permission, code):
            db.add(Permission(code=code, description=desc))
    db.flush()
    for rid, spec in ROLES.items():
        role = db.get(Role, rid) or Role(id=rid, name=spec["name"])
        role.name, role.description = spec["name"], spec["description"]
        role.permissions = [db.get(Permission, c) for c in spec["permissions"]]
        db.add(role)
    db.flush()


def reset_all(db: Session) -> None:
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in ("roles", "permissions", "role_permissions"):
            continue
        db.execute(delete(table))
    db.commit()
    from app.config import get_settings

    if get_settings().storage_backend == "local":
        import shutil
        from pathlib import Path

        for org_id in (ORG_ID, ORG2_ID, "ORG-RIDGELINE"):
            shutil.rmtree(Path(get_settings().storage_dir) / org_id, ignore_errors=True)


def seed(db: Session, now: datetime | None = None) -> dict:
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    H = lambda h: now - timedelta(hours=h)  # noqa: E731
    ensure_roles(db)

    # ------------------------------------------------------------------ organisations & users
    org = Organization(
        id=ORG_ID, name="Harborline Utilities (Fictional Demo Org)", slug="harborline-demo", is_demo=True, settings={}
    )
    db.add(org)
    org2 = Organization(
        id=ORG2_ID, name="Northwind Inspection Co. (Fictional)", slug="northwind-demo", is_demo=False, settings={}
    )
    db.add(org2)
    db.flush()
    pw = hash_password(DEMO_PASSWORD)
    users = {}
    for uid, email, name, role in [
        ("USR-ADMIN", "admin@harborline.demo", "Demo Administrator", "admin"),
        ("USR-SUPER", "supervisor@harborline.demo", "Shift Supervisor (Demo)", "supervisor"),
        ("USR-ANALYST", "analyst@harborline.demo", "Intelligence Analyst (Demo)", "analyst"),
        ("USR-OPS", "operator@harborline.demo", "Flight Operations (Demo)", "operator"),
        ("USR-VIEW", "viewer@harborline.demo", "Read-only Viewer (Demo)", "viewer"),
    ]:
        users[role] = User(id=uid, org_id=ORG_ID, email=email, full_name=name, password_hash=pw, role_id=role)
        db.add(users[role])
    db.add(
        User(
            id="USR-NW-ADMIN",
            org_id=ORG2_ID,
            email="admin@northwind.demo",
            full_name="Northwind Admin (Demo)",
            password_hash=pw,
            role_id="admin",
        )
    )
    db.flush()
    super_, analyst, ops = users["supervisor"], users["analyst"], users["operator"]

    # ------------------------------------------------------------------ areas
    for aid, a in AREAS.items():
        db.add(
            MonitoredArea(
                id=aid,
                org_id=ORG_ID,
                name=a["name"],
                description=a["description"],
                kind="monitored",
                boundary=to_geom(Polygon(px_poly_to_lonlat(a["polygon"]))),
                sectors=[
                    {"id": sid, "name": n, "polygon": {"type": "Polygon", "coordinates": [px_poly_to_lonlat(poly)]}}
                    for sid, n, poly in a["sectors"]
                ],
                assets=[{"id": t[0], "name": t[1], "type": t[2], **LL(*asset_px(t))} for t in a["assets"]],
                launch_point=LL(*a["launch"]),
                observation_schedule_hours=a["schedule_h"],
                is_fictional=True,
            )
        )
    for rid, r in RESTRICTED.items():
        db.add(
            MonitoredArea(
                id=rid,
                org_id=ORG_ID,
                name=r["name"],
                description=r["description"],
                kind="restricted",
                boundary=to_geom(Polygon(px_poly_to_lonlat(r["polygon"]))),
                is_fictional=True,
            )
        )
    db.flush()

    # ------------------------------------------------------------------ data sources
    tide_px = (coast_x(1180) - 25, 1180)
    src_specs = [
        (
            "SRC-UAV-1",
            "UAV-001 / UAV-004 telemetry (simulated)",
            "drone_telemetry",
            "sim_drone_telemetry",
            15,
            None,
            None,
            {"score": 0.9, "basis": "Synthetic sample"},
        ),
        (
            "SRC-UAV-2",
            "UAV-002 / UAV-005 thermal telemetry (simulated)",
            "drone_telemetry",
            "sim_drone_telemetry",
            15,
            None,
            None,
            {"score": 0.9, "basis": "Synthetic sample"},
        ),
        (
            "SRC-UAV-3",
            "UAV-003 / UAV-006 survey telemetry (simulated)",
            "drone_telemetry",
            "sim_drone_telemetry",
            15,
            None,
            None,
            {"score": 0.9, "basis": "Synthetic sample"},
        ),
        (
            "SRC-AER-ARCH",
            "Aerial imagery archive (synthetic)",
            "aerial_imagery",
            "static_dataset",
            None,
            None,
            None,
            {"score": 0.85, "basis": "Archive of earlier synthetic flights"},
        ),
        (
            "SRC-CAM-N",
            "Fixed Camera North (seawall)",
            "fixed_camera",
            "sim_camera_outage",
            300,
            SOURCE_LOCATIONS_PX["SRC-CAM-N"],
            "AREA-COAST",
            {"score": 0.7, "basis": "Outage-prone (simulated)"},
        ),
        (
            "SRC-CAM-SW",
            "Fixed Camera Seawall South",
            "fixed_camera",
            "sim_camera",
            300,
            SOURCE_LOCATIONS_PX["SRC-CAM-SW"],
            "AREA-COAST",
            {"score": 0.8, "basis": "Synthetic sample"},
        ),
        (
            "SRC-WX-1",
            "Weather Station WX-1",
            "weather",
            "sim_weather",
            300,
            SOURCE_LOCATIONS_PX["SRC-WX-1"],
            None,
            {"score": 0.85, "basis": "Synthetic sample"},
        ),
        (
            "SRC-TIDE-2",
            "Tide Gauge TG-2",
            "environmental_sensor",
            "sim_tide",
            300,
            tide_px,
            "AREA-COAST",
            {"score": 0.75, "basis": "Known to spike on debris strikes (simulated)"},
        ),
        (
            "SRC-ENV-A3",
            "Ground Sensor A3 (soil)",
            "environmental_sensor",
            "sim_soil_delayed",
            300,
            SOURCE_LOCATIONS_PX["SRC-ENV-A3"],
            "AREA-SOLAR",
            {"score": 0.7, "basis": "Batch uploads, often late"},
        ),
        (
            "SRC-GIS",
            "Facility GIS layer v3 (fictional)",
            "geographic_dataset",
            "static_dataset",
            None,
            None,
            None,
            {"score": 0.95, "basis": "Surveyed reference layer (fictional)"},
        ),
        (
            "SRC-FIELD",
            "Field team reports",
            "human_report",
            "manual_entry",
            None,
            None,
            None,
            {"score": 0.6, "basis": "Human reports are unverified until reviewed"},
        ),
        (
            "SRC-MUNI",
            "Municipal incident feed (mock)",
            "external_incident",
            "sim_feed",
            900,
            None,
            None,
            {"score": 0.5, "basis": "Third-party; mock adapter"},
        ),
        (
            "SRC-FIRE",
            "Regional fire-service feed",
            "external_incident",
            "unconfigured_provider",
            900,
            None,
            None,
            {"score": None, "basis": "Not connected — requires agreement and credentials"},
        ),
    ]
    sources = {}
    for sid, name, stype, adapter, interval, loc, area_id, rel in src_specs:
        s = DataSource(
            id=sid,
            org_id=ORG_ID,
            name=name,
            source_type=stype,
            adapter=adapter,
            expected_interval_s=interval,
            reliability=rel,
            area_id=area_id,
            location=P(*loc) if loc else None,
            is_simulated=adapter.startswith("sim_") or adapter == "static_dataset",
            config_status="not_configured" if adapter == "unconfigured_provider" else "configured",
            last_success_at=now if interval else None,
            last_attempt_at=now if interval else None,
        )
        sources[sid] = s
        db.add(s)
    sources["SRC-WX-1"].config = {"wind_base": 6.2, "wind_dir": 250, "forecast_rain_24h_mm": 24.0}
    sources["SRC-ENV-A3"].config = {"deliver_every_s": 1800}
    sources["SRC-ENV-A3"].last_success_at = sources["SRC-ENV-A3"].last_attempt_at = now - timedelta(minutes=14)
    sources["SRC-CAM-N"].last_success_at = H(3.1)
    sources["SRC-CAM-N"].last_error = "Connection timed out after 10 s (simulated outage)"
    sources["SRC-MUNI"].last_success_at = sources["SRC-MUNI"].last_attempt_at = now - timedelta(minutes=6)
    sources["SRC-AER-ARCH"].last_success_at = H(2.2)
    db.flush()

    # ------------------------------------------------------------------ aircraft (synthetic profiles)
    ac_specs = [
        (
            "UAV-001",
            "SQ-4 Recon quad (synthetic)",
            "multirotor",
            "visual",
            12,
            38,
            98,
            190,
            230,
            3,
            12,
            82,
            60,
            "SRC-UAV-1",
            ["RGB 20 MP"],
        ),
        (
            "UAV-002",
            "TH-6 Thermal hexa (synthetic)",
            "multirotor",
            "thermal",
            10,
            32,
            160,
            330,
            380,
            2.5,
            11,
            57,
            50,
            "SRC-UAV-2",
            ["LWIR 640", "RGB 12 MP"],
        ),
        (
            "UAV-003",
            "FW-2 Survey wing (synthetic)",
            "fixed_wing",
            "survey",
            17,
            75,
            180,
            140,
            200,
            4,
            14,
            74,
            100,
            "SRC-UAV-3",
            ["RGB 42 MP"],
        ),
        (
            "UAV-004",
            "SQ-4 Recon quad #2 (synthetic)",
            "multirotor",
            "visual",
            12,
            38,
            98,
            190,
            230,
            3,
            12,
            82,
            60,
            "SRC-UAV-1",
            ["RGB 20 MP"],
        ),
        (
            "UAV-005",
            "MX-8 Heavy octo (synthetic)",
            "multirotor",
            "mapping",
            9,
            28,
            350,
            700,
            800,
            2,
            10,
            70,
            60,
            "SRC-UAV-2",
            ["LiDAR (sample)", "RGB 45 MP"],
        ),
        (
            "UAV-006",
            "VT-3 VTOL mapper (synthetic)",
            "vtol",
            "survey",
            20,
            90,
            300,
            180,
            900,
            3,
            13,
            70,
            110,
            "SRC-UAV-3",
            ["RGB 61 MP"],
        ),
    ]
    for i, (aid, name, frame, role, v, tmax, wh, pc, ph, climb, wmax, fov, alt, src, sens) in enumerate(ac_specs):
        db.add(
            AircraftProfile(
                id=aid,
                org_id=ORG_ID,
                callsign=aid,
                name=name,
                airframe=frame,
                role=role,
                cruise_speed_mps=v,
                max_flight_time_min=tmax,
                battery_capacity_wh=wh,
                cruise_power_w=pc,
                hover_power_w=ph,
                climb_rate_mps=climb,
                max_wind_mps=wmax,
                camera_hfov_deg=fov,
                default_altitude_m=alt,
                sensors=sens,
                telemetry_source_id=src,
                dock_location=LL(DOCK_PX[0] + (i % 3) * 14 - 14, DOCK_PX[1] + (i // 3) * 14 - 7),
            )
        )
    db.flush()

    # ------------------------------------------------------------------ telemetry history
    wx = sources["SRC-WX-1"]
    t = now - timedelta(hours=96)
    while t <= now:
        hrs_ago = (now - t).total_seconds() / 3600
        hour = t.hour + t.minute / 60
        r = random.Random(int(t.timestamp()))
        rain = 0.0
        if 44 <= hrs_ago <= 50:
            rain = round(max(0.0, 4.5 * math.sin((50 - hrs_ago) / 6 * math.pi) + r.uniform(-0.4, 0.4)), 2)
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id=wx.id,
                kind="weather",
                recorded_at=t,
                ingested_at=t,
                location=wx.location,
                values={
                    "temp_c": round(
                        24 + 7 * math.sin((hour - 9) / 24 * 2 * math.pi) - (3 if rain else 0) + r.uniform(-0.6, 0.6), 1
                    ),
                    "rh_pct": round(
                        min(98, (88 if rain else 46 - 18 * math.sin((hour - 9) / 24 * 2 * math.pi)) + r.uniform(-3, 3)),
                        1,
                    ),
                    "wind_mps": round(max(0.5, (11 if rain else 6.2) + r.uniform(-1.4, 1.8)), 1),
                    "wind_from_deg": round(250 + r.uniform(-15, 15)),
                    "rain_mm": rain,
                    "rain_mm_h": round(rain * 4, 1),
                    "pressure_hpa": round(1003 if rain else 1012 + r.uniform(-1, 1), 1),
                },
            )
        )
        t += timedelta(minutes=15)
    db.add(
        TelemetryReading(
            org_id=ORG_ID,
            data_source_id=wx.id,
            kind="forecast",
            recorded_at=now,
            ingested_at=now,
            values={"rain_24h_mm": 24.0, "product": "SAMPLE synthetic forecast — not a meteorological model"},
        )
    )
    tide = sources["SRC-TIDE-2"]
    t = now - timedelta(hours=96)
    while t < now - timedelta(minutes=25):
        r = random.Random(int(t.timestamp()))
        lvl = 1.3 + 0.75 * math.sin(2 * math.pi * (t.timestamp() / 3600) / 12.42) + r.uniform(-0.04, 0.04)
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id=tide.id,
                kind="tide",
                recorded_at=t,
                ingested_at=t,
                values={"level_m": round(lvl, 3)},
                location=tide.location,
            )
        )
        t += timedelta(minutes=10)
    db.add(
        TelemetryReading(
            org_id=ORG_ID,
            data_source_id=tide.id,
            kind="tide",
            recorded_at=H(25 / 60),
            ingested_at=H(25 / 60),
            values={"level_m": 2.94},
            location=tide.location,
        )
    )
    soil = sources["SRC-ENV-A3"]
    t = now - timedelta(hours=96)
    while t < now - timedelta(minutes=26):
        r = random.Random(int(t.timestamp()))
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id=soil.id,
                kind="soil",
                recorded_at=t,
                ingested_at=t + timedelta(minutes=12 + r.randint(0, 20)),
                location=soil.location,
                values={
                    "moisture_pct": round(17 + r.uniform(-1.5, 1.5), 1),
                    "surface_temp_c": round(38 + r.uniform(-2, 3), 1),
                },
            )
        )
        t += timedelta(minutes=5)
    for cam_id, outages in (("SRC-CAM-SW", []), ("SRC-CAM-N", [(30, 27.2), (3.1, -1)])):
        cam = sources[cam_id]
        t = now - timedelta(hours=96)
        while t <= now:
            hrs_ago = (now - t).total_seconds() / 3600
            if not any(lo >= hrs_ago >= hi for lo, hi in outages):
                db.add(
                    TelemetryReading(
                        org_id=ORG_ID,
                        data_source_id=cam.id,
                        kind="camera_frame",
                        recorded_at=t,
                        ingested_at=t,
                        location=cam.location,
                        values={"frame": "synthetic-heartbeat", "exposure": "auto"},
                    )
                )
            t += timedelta(minutes=5)
    for aid in ("UAV-001", "UAV-002", "UAV-003", "UAV-004", "UAV-005", "UAV-006"):
        ac = db.get(AircraftProfile, aid)
        db.add(
            TelemetryReading(
                org_id=ORG_ID,
                data_source_id=ac.telemetry_source_id,
                kind="drone_position",
                recorded_at=now,
                ingested_at=now,
                location=point(ac.dock_location["lat"], ac.dock_location["lon"]),
                values={"callsign": aid, "state": "docked", "battery_pct": 100.0, "alt_m": 0, "speed_mps": 0},
            )
        )
    db.flush()

    # ------------------------------------------------------------------ synthetic imagery
    storage = get_storage()
    base = world.render(world.Variant(noise_seed=1))
    storage.put(f"{ORG_ID}/basemap.jpg", world.basemap(base, 1600))
    org.settings = {
        "map": {
            "basemap_key": f"{ORG_ID}/basemap.jpg",
            "basemap_bounds": BOUNDS,
            "center": {"lat": (BOUNDS["north"] + BOUNDS["south"]) / 2, "lon": (BOUNDS["east"] + BOUNDS["west"]) / 2},
        }
    }
    img_specs = [
        (
            "IMG-COAST-T72",
            "AREA-COAST",
            world.Variant(noise_seed=1),
            72,
            "SRC-UAV-1",
            "Seawall & intake baseline (UAV-001)",
        ),
        (
            "IMG-COAST-T46",
            "AREA-COAST",
            world.Variant(flood=True, brightness=0.74, noise_seed=11),
            46,
            "SRC-UAV-1",
            "Seawall & intake during storm (UAV-001)",
        ),
        (
            "IMG-COAST-T20",
            "AREA-COAST",
            world.Variant(flood=True, brightness=0.88, noise_seed=5),
            20,
            "SRC-UAV-1",
            "Seawall & intake post-storm pass (UAV-001)",
        ),
        ("IMG-SOLAR-T120", "AREA-SOLAR", world.Variant(noise_seed=2), 120, "SRC-AER-ARCH", "Solar field archive (5 d)"),
        (
            "IMG-SOLAR-T2",
            "AREA-SOLAR",
            world.Variant(smoke=True, vegetation_cleared=True, brightness=1.05, warmth=0.03, noise_seed=7),
            2.2,
            "SRC-UAV-1",
            "Solar field visual pass (UAV-001)",
        ),
        (
            "IMG-GEN-T240",
            "AREA-GEN",
            world.Variant(noise_seed=3),
            240,
            "SRC-AER-ARCH",
            "Generation block archive (10 d)",
        ),
        (
            "IMG-GEN-T6",
            "AREA-GEN",
            world.Variant(new_structure=True, brightness=0.95, shift=(4, -3), noise_seed=9),
            6,
            "SRC-UAV-3",
            "Generation block survey (UAV-003)",
        ),
    ]
    assets = {}
    rendered = {}
    for iid, area_id, variant, hrs, src, title in img_specs:
        key = repr(variant)
        if key not in rendered:
            rendered[key] = base if variant == world.Variant(noise_seed=1) else world.render(variant)
        arr = world.crop(rendered[key], area_id)
        x0, y0, x1, y1 = AREAS[area_id]["crop"]
        assets[iid] = store_image(
            db,
            org_id=ORG_ID,
            data=world.encode(arr, "PNG"),
            title=title,
            filename=f"{iid.lower()}.png",
            captured_at=H(hrs),
            data_source_id=src,
            area_id=area_id,
            geo=crop_geo(x0, y0, x1, y1),
            tags=["synthetic", "demo"],
            is_synthetic=True,
            asset_id=iid,
        )
    db.flush()

    # ------------------------------------------------------------------ observations
    settings = merged_settings(org.settings)
    fx = coast_x(1260) + 80
    O = {}  # noqa: E741

    def obs(
        oid,
        hrs,
        src,
        area,
        cat,
        title,
        desc,
        xy,
        info,
        status,
        assertion="present",
        ingest_lag_min=1.0,
        measurements=None,
        asset_ids=(),
        created_by=None,
        confidence=None,
        cmethod=None,
    ):
        o = Observation(
            id=oid,
            org_id=ORG_ID,
            data_source_id=src,
            area_id=area,
            category=cat,
            title=title,
            description=desc,
            location=P(*xy),
            observed_at=H(hrs),
            ingested_at=H(hrs) + timedelta(minutes=ingest_lag_min),
            information_class=info,
            assertion=assertion,
            status=status,
            measurements=measurements or {},
            is_simulated=True,
            created_by=created_by,
            confidence=confidence,
            confidence_method=cmethod,
        )
        o.assets = [assets[a] for a in asset_ids]
        db.add(o)
        O[oid] = o
        return o

    s3 = asset_px(AREAS["AREA-COAST"]["assets"][2])
    d2 = asset_px(AREAS["AREA-COAST"]["assets"][5])
    obs(
        "OBS-1031",
        72,
        "SRC-UAV-1",
        "AREA-COAST",
        "routine_inspection",
        "Seawall S-3 baseline visual inspection — no visible damage",
        "Scheduled visual pass along S-1 to S-4 before forecast storm. No cracking or displacement visible at 0.7 m GSD.",
        s3,
        "observed_fact",
        "Verified",
        asset_ids=["IMG-COAST-T72"],
    )
    obs(
        "OBS-1033",
        49,
        "SRC-WX-1",
        "AREA-COAST",
        "environmental_reading",
        "Heavy rainfall: 18 mm/h peak recorded at WX-1",
        "Storm cell passed between 50 h and 44 h ago; 6-hour total approx. 70 mm.",
        SOURCE_LOCATIONS_PX["SRC-WX-1"],
        "observed_fact",
        "Verified",
        measurements={"rain_peak_mm_h": 18, "rain_6h_mm": 70},
    )
    obs(
        "OBS-1034",
        46,
        "SRC-FIELD",
        "AREA-COAST",
        "flooding",
        "Standing water on service road during storm (cleared within 6 h)",
        "Field team reported ankle-deep water near the intake; drained by morning.",
        (fx, 1270),
        "unverified_report",
        "Verified",
        asset_ids=["IMG-COAST-T46"],
    )
    obs(
        "OBS-1036",
        30,
        "SRC-UAV-2",
        "AREA-GEN",
        "thermal_anomaly",
        "Transformer T-2 elevated surface temperature (71 °C)",
        "Radiometric thermal pass; T-1 and T-3 at 52–54 °C under similar load. Emissivity assumed 0.95.",
        asset_px(AREAS["AREA-GEN"]["assets"][4]),
        "observed_fact",
        "Under Review",
        measurements={"max_temp_c": 71, "reference_temp_c": 53, "ambient_c": 26, "emissivity": 0.95},
    )
    obs(
        "OBS-1037",
        26,
        "SRC-UAV-1",
        "AREA-COAST",
        "infrastructure_damage",
        "Drainage culvert D-2 partially blocked by debris",
        "Storm debris (vegetation, timber) covering roughly half of the culvert inlet.",
        d2,
        "observed_fact",
        "Verified",
    )
    obs(
        "OBS-1039",
        20,
        "SRC-UAV-1",
        "AREA-COAST",
        "flooding",
        "Post-storm pass: standing water on service road near intake",
        "Approx. 40 m section of the service road south of the intake channel under water.",
        (fx, 1260),
        "observed_fact",
        "New",
        asset_ids=["IMG-COAST-T20"],
    )
    obs(
        "OBS-1040",
        19.8,
        "SRC-FIELD",
        "AREA-COAST",
        "flooding",
        "Standing water on service road near the intake, approx. 40 m long",
        "Reported by field team on foot.",
        (fx + 8, 1268),
        "unverified_report",
        "New",
        created_by=ops.id,
    )
    obs(
        "OBS-1043",
        19.7,
        "SRC-FIELD",
        "AREA-COAST",
        "flooding",
        "Standing water on service road near intake — about 40 m long",
        "Reported by field team on foot (submitted from second handset).",
        (fx + 5, 1262),
        "unverified_report",
        "New",
        created_by=ops.id,
    )
    gate = asset_px(AREAS["AREA-SOLAR"]["assets"][2])
    obs(
        "OBS-1041",
        14,
        "SRC-MUNI",
        "AREA-SOLAR",
        "blocked_access",
        "Access road B blocked by fallen debris (municipal report)",
        "Third-party incident feed item #M-5521 (mock): 'debris across road near east gate'.",
        gate,
        "unverified_report",
        "New",
        ingest_lag_min=22,
    )
    obs(
        "OBS-1042",
        13,
        "SRC-UAV-3",
        "AREA-SOLAR",
        "blocked_access",
        "Access road B clear — no obstruction visible on survey pass",
        "Survey wing pass at 100 m AGL; road surface continuous at the reported location. Small objects < 0.5 m may not be resolved.",
        (gate[0] - 10, gate[1] + 6),
        "observed_fact",
        "New",
        assertion="absent",
    )
    obs(
        "OBS-1044",
        6,
        "SRC-UAV-3",
        "AREA-GEN",
        "construction_change",
        "New temporary structures near admin building (image-derived)",
        "Image comparison CMP-GEN-01 detected new rectilinear objects; interpretation as site cabins is a hypothesis.",
        (1140, 900),
        "model_interpretation",
        "New",
        asset_ids=["IMG-GEN-T6"],
    )
    obs(
        "OBS-1045",
        3,
        "SRC-ENV-A3",
        "AREA-SOLAR",
        "environmental_reading",
        "Soil moisture 17 % / surface 41 °C at solar field SW",
        "Batch upload arrived 38 minutes after measurement.",
        SOURCE_LOCATIONS_PX["SRC-ENV-A3"],
        "observed_fact",
        "New",
        ingest_lag_min=38,
        measurements={"moisture_pct": 17, "surface_temp_c": 41},
    )
    invc = asset_px(AREAS["AREA-SOLAR"]["assets"][0])
    obs(
        "OBS-1048",
        2.2,
        "SRC-UAV-1",
        "AREA-SOLAR",
        "fire_smoke",
        "Possible smoke/haze plume over rows A–C east (image-derived)",
        "Diffuse grey plume drifting east from near inverter row C in visual imagery. Could be smoke, dust or haze.",
        (invc[0] + 80, invc[1] + 20),
        "model_interpretation",
        "New",
        asset_ids=["IMG-SOLAR-T2"],
    )
    obs(
        "OBS-1046",
        2.0,
        "SRC-FIELD",
        "AREA-SOLAR",
        "fire_smoke",
        "Smoke seen near inverter row C",
        "Field technician saw grey smoke from the access lane; did not approach.",
        (invc[0] + 10, invc[1]),
        "unverified_report",
        "New",
        created_by=ops.id,
    )
    obs(
        "OBS-1047",
        1.9,
        "SRC-UAV-2",
        "AREA-SOLAR",
        "fire_smoke",
        "Thermal pass: no heat signature or smoke at inverter row C",
        "LWIR pass shows inverter housing at 44 °C (normal under load); no hot spot or plume detected in thermal band.",
        (invc[0] + 5, invc[1] + 5),
        "observed_fact",
        "New",
        assertion="absent",
        measurements={"max_temp_c": 44},
    )
    obs(
        "OBS-1049",
        25 / 60,
        "SRC-TIDE-2",
        "AREA-COAST",
        "sensor_anomaly",
        "Tide gauge TG-2 reading 2.94 m — outside recent range",
        "Single reading well above the 24 h envelope; adjacent readings normal. Possible debris strike or real surge.",
        tide_px,
        "observed_fact",
        "New",
        measurements={"level_m": 2.94},
    )
    obs(
        "OBS-1050",
        10 / 60,
        "SRC-FIELD",
        "AREA-SOLAR",
        "vegetation_terrain",
        "Vegetation cleared along north fence line of solar field",
        "Contractor appears to have cleared the buffer strip east of the north gate.",
        (2070, 920),
        "unverified_report",
        "New",
        created_by=ops.id,
    )
    obs(
        "OBS-1051",
        216,
        "SRC-UAV-1",
        "AREA-GEN",
        "routine_inspection",
        "Weekly generation block inspection — no defects noted",
        "Visual pass of turbine hall roof, tanks and transformer bay.",
        (1230, 600),
        "observed_fact",
        "Verified",
    )
    obs(
        "OBS-1052",
        3.1,
        "SRC-CAM-N",
        "AREA-COAST",
        "routine_inspection",
        "North seawall camera frame — conditions normal",
        "Last frame received before the camera stopped reporting.",
        (900, 420),
        "observed_fact",
        "Verified",
    )
    db.flush()

    # ------------------------------------------------------------------ events
    def event(eid, area, cat, title, desc, xy, status, supporting, contradicting=(), notes=""):
        os_ = [O[i] for i in supporting] + [O[i] for i in contradicting]
        e = Event(
            id=eid,
            org_id=ORG_ID,
            area_id=area,
            category=cat,
            title=title,
            description=desc,
            location=P(*xy),
            first_observed_at=min(o.observed_at for o in os_),
            last_observed_at=max(o.observed_at for o in os_),
            status=status,
            analyst_notes=notes,
        )
        db.add(e)
        db.flush()
        for i in supporting:
            db.add(EventObservation(event_id=eid, observation_id=i, relation="supporting"))
            O[i].event_id = eid
        for i in contradicting:
            db.add(
                EventObservation(
                    event_id=eid,
                    observation_id=i,
                    relation="contradicting",
                    note="Assertion disagrees with supporting reports",
                )
            )
            O[i].event_id = eid
            O[i].status = "Conflicting"
        return e

    event(
        "EVT-201",
        "AREA-COAST",
        "flooding",
        "Standing water on service road near intake",
        "Post-storm standing water reported by drone and field team.",
        (fx, 1262),
        "Under Review",
        ["OBS-1039", "OBS-1040", "OBS-1043"],
    )
    event(
        "EVT-202",
        "AREA-SOLAR",
        "blocked_access",
        "Access road B obstruction",
        "Municipal feed reports debris; drone survey 1 h later shows road clear.",
        gate,
        "Conflicting",
        ["OBS-1041"],
        ["OBS-1042"],
    )
    event(
        "EVT-203",
        "AREA-SOLAR",
        "fire_smoke",
        "Smoke report at inverter row C",
        "Visual imagery and a field report suggest smoke; a thermal pass found no heat signature.",
        invc,
        "Conflicting",
        ["OBS-1048", "OBS-1046"],
        ["OBS-1047"],
    )
    event(
        "EVT-204",
        "AREA-GEN",
        "thermal_anomaly",
        "Transformer T-2 thermal anomaly",
        "T-2 ~18 °C above sister units.",
        asset_px(AREAS["AREA-GEN"]["assets"][4]),
        "Under Review",
        ["OBS-1036"],
    )
    event(
        "EVT-205",
        "AREA-COAST",
        "infrastructure_damage",
        "Drainage culvert D-2 blockage",
        "Debris blocking culvert inlet after storm.",
        d2,
        "Verified",
        ["OBS-1037"],
        notes="Verified from imagery; maintenance ticket raised (fictional).",
    )
    event(
        "EVT-206",
        "AREA-GEN",
        "construction_change",
        "New temporary structures near admin building",
        "Image-derived; not yet confirmed with site management.",
        (1140, 900),
        "New",
        ["OBS-1044"],
    )
    event(
        "EVT-207",
        "AREA-COAST",
        "sensor_anomaly",
        "Tide gauge TG-2 spike",
        "Single out-of-range reading.",
        tide_px,
        "New",
        ["OBS-1049"],
    )
    event(
        "EVT-208",
        "AREA-SOLAR",
        "vegetation_terrain",
        "Vegetation clearing along north fence",
        "Unverified field report.",
        (2070, 920),
        "New",
        ["OBS-1050"],
    )
    for a, b, why in [
        ("EVT-201", "EVT-205", "Blocked culvert D-2 may have contributed to standing water"),
        ("EVT-201", "EVT-207", "Tide spike near intake — check for surge vs sensor fault"),
        ("EVT-203", "EVT-208", "Vegetation clearing may explain dust/haze plume"),
    ]:
        db.add(EventLink(event_id=a, related_event_id=b, reason=why))
        db.add(EventLink(event_id=b, related_event_id=a, reason=why))
    db.flush()
    correlation.flag_duplicates(db, O["OBS-1043"], settings)

    db.add(
        AnalystReview(
            org_id=ORG_ID,
            target_type="observation",
            target_id="OBS-1037",
            reviewer_id=analyst.id,
            decision="verify",
            from_status="New",
            to_status="Verified",
            reason="Debris clearly visible in imagery; consistent with storm timing.",
            created_at=H(24),
        )
    )
    db.add(
        AnalystReview(
            org_id=ORG_ID,
            target_type="observation",
            target_id="OBS-1034",
            reviewer_id=analyst.id,
            decision="verify",
            from_status="New",
            to_status="Verified",
            reason="Corroborated by storm imagery IMG-COAST-T46.",
            created_at=H(40),
        )
    )

    # ------------------------------------------------------------------ comparisons
    cmp_specs = [
        ("CMP-COAST-01", "IMG-COAST-T72", "IMG-COAST-T20", "Seawall & intake: baseline vs post-storm"),
        ("CMP-SOLAR-01", "IMG-SOLAR-T120", "IMG-SOLAR-T2", "Solar field: 5-day archive vs latest pass"),
        ("CMP-GEN-01", "IMG-GEN-T240", "IMG-GEN-T6", "Generation block: 10-day archive vs survey"),
    ]
    for cid, b, a, title in cmp_specs:
        analysis.run_comparison(
            db,
            org_id=ORG_ID,
            before=assets[b],
            after=assets[a],
            title=title,
            settings=settings,
            user=analyst,
            comparison_id=cid,
        )
    db.flush()
    f_gen = db.scalars(
        select(ChangeFinding).where(ChangeFinding.comparison_id == "CMP-GEN-01").order_by(ChangeFinding.area_m2.desc())
    ).first()
    if f_gen:
        f_gen.observation_id = "OBS-1044"
    f_smoke = db.scalars(
        select(ChangeFinding)
        .where(ChangeFinding.comparison_id == "CMP-SOLAR-01", ChangeFinding.category == "fire_smoke")
        .order_by(ChangeFinding.area_m2.desc())
    ).first()
    if f_smoke:
        f_smoke.observation_id = "OBS-1048"
    f_flood = db.scalars(
        select(ChangeFinding)
        .where(ChangeFinding.comparison_id == "CMP-COAST-01")
        .order_by(ChangeFinding.area_m2.desc())
    ).first()
    if f_flood:
        f_flood.status = "accepted"
        f_flood.observation_id = "OBS-1039"
        db.add(
            AnalystReview(
                org_id=ORG_ID,
                target_type="finding",
                target_id=f_flood.id,
                reviewer_id=analyst.id,
                decision="accept",
                from_status="pending_review",
                to_status="accepted",
                reason="Matches standing water reported by OBS-1039.",
                created_at=H(18),
            )
        )
    after = assets["IMG-COAST-T20"]
    bbox = {"x": 40, "y": 520, "w": 70, "h": 70}
    db.add(
        ChangeFinding(
            org_id=ORG_ID,
            comparison_id="CMP-COAST-01",
            area_id="AREA-COAST",
            category="infrastructure_damage",
            title="Analyst ROI: seawall S-3 toe — check for scour",
            origin="analyst_annotation",
            method="manual_annotation",
            bbox=bbox,
            location=analysis.annotation_location(after, bbox),
            status="needs_more_evidence",
            created_by=analyst.id,
            limitations=["Analyst-drawn region of interest; not computed. Scour is not resolvable at 0.7 m GSD."],
            original_result={"origin": "analyst_annotation", "bbox": bbox},
        )
    )
    bbox2 = {"x": 330, "y": 150, "w": 60, "h": 40}
    db.add(
        ChangeFinding(
            org_id=ORG_ID,
            comparison_id="CMP-SOLAR-01",
            area_id="AREA-SOLAR",
            category="fire_smoke",
            title="ILLUSTRATIVE SAMPLE — how a thermal hot-spot annotation would appear",
            origin="illustrative_sample",
            method="illustrative",
            bbox=bbox2,
            location=analysis.annotation_location(assets["IMG-SOLAR-T2"], bbox2),
            status="pending_review",
            limitations=["Hand-placed for demonstration only. Not derived from any data."],
            original_result={"origin": "illustrative_sample"},
        )
    )
    db.flush()

    # ------------------------------------------------------------------ missions
    def mission(
        mid,
        name,
        area,
        aircraft,
        objective_type,
        objective,
        created_hours,
        status,
        creator,
        approver=None,
        sim_started=None,
        sim_finished=None,
        speedup=30.0,
        description="",
        custom_aoi=None,
    ):
        m = Mission(
            id=mid,
            org_id=ORG_ID,
            name=name,
            description=description,
            objective_type=objective_type,
            objective=objective,
            area_id=area,
            planned_start=H(created_hours - 0.5),
            data_source_id=db.get(AircraftProfile, aircraft).telemetry_source_id,
            aircraft_id=aircraft,
            required_coverage_pct=90,
            status="Draft",
            created_by=creator.id,
            reviewer_id=super_.id,
            created_at=H(created_hours),
            custom_aoi=to_geom(custom_aoi) if custom_aoi is not None else None,
        )
        db.add(m)
        db.flush()
        for kind, val, unit in [
            ("max_flight_minutes", 30, "min"),
            ("battery_reserve_pct", 25, "%"),
            ("max_wind_mps", 10, "m/s"),
            ("altitude_m", None, "m"),
            ("sidelap_pct", 30, "%"),
            ("no_precipitation", 1, "flag"),
        ]:
            if kind == "altitude_m":
                val = db.get(AircraftProfile, aircraft).default_altitude_m
            m.constraints.append(MissionConstraint(kind=kind, value=val, unit=unit))
        db.flush()
        compute_routes(db, m, settings)
        m.checklist = build_checklist(db, m, settings)
        m.status = status
        if approver:
            m.approved_by, m.approved_at = approver.id, H(created_hours - 0.3)
        if sim_started is not None:
            route = next(r for r in m.routes if r.id == m.selected_route_id)
            m.simulation = {
                "started_at": sim_started.isoformat(),
                "speedup": speedup,
                "duration_s": route.metrics["duration_min"] * 60,
                "route_id": route.id,
            }
            if sim_finished is not None:
                m.simulation["finished_at"] = sim_finished.isoformat()
        return m

    m1 = mission(
        "MSN-001",
        "Post-storm seawall & intake inspection",
        "AREA-COAST",
        "UAV-001",
        "infrastructure_inspection",
        "Visual inspection of seawall S-1–S-4, intake channel and service road "
        "after the storm; document damage and standing water.",
        22,
        "Report Generated",
        ops,
        super_,
        sim_started=H(21),
        sim_finished=H(20.8),
    )
    m1.summary = build_summary(db, m1)
    m2 = mission(
        "MSN-002",
        "Thermal sweep — solar field rows A–F",
        "AREA-SOLAR",
        "UAV-002",
        "environmental_monitoring",
        "Thermal survey of PV rows A–F to locate the source of the reported smoke "
        "near inverter row C and check for hot spots.",
        1.5,
        "Simulated In Progress",
        ops,
        super_,
        sim_started=now - timedelta(minutes=1),
        speedup=1.0,
        custom_aoi=Polygon(px_poly_to_lonlat([(1660, 890), (2320, 890), (2320, 1280), (1660, 1280)])),
    )
    mission(
        "MSN-003",
        "Weekly generation block inspection",
        "AREA-GEN",
        "UAV-004",
        "infrastructure_inspection",
        "Routine weekly visual inspection of turbine hall roof, fuel tanks, transformer bay and switchyard perimeter "
        "(no overflight of the energised switchyard).",
        0.8,
        "Awaiting Review",
        ops,
    )
    db.flush()
    _ = m2

    # ------------------------------------------------------------------ forecasts & alerts
    for aid, risks in forecasting.AREA_RISKS.items():
        area = db.get(MonitoredArea, aid)
        for rt in risks:
            forecasting.run_forecast(db, ORG_ID, area, rt, settings, now)
    db.flush()
    alerts.evaluate(db, ORG_ID, settings, now)

    # ------------------------------------------------------------------ completed report
    rpt = IntelligenceReport(
        id="RPT-001",
        org_id=ORG_ID,
        title="Post-storm assessment — Coastal Intake & Seawall",
        area_id="AREA-COAST",
        mission_id="MSN-001",
        period_start=H(72),
        period_end=now,
        created_by=analyst.id,
        selection={"mission_ids": ["MSN-001"]},
    )
    db.add(rpt)
    db.flush()
    reports.build(db, rpt, analyst)
    rpt.analyst_conclusions = (
        "Standing water on the service road south of the intake (EVT-201) is supported by a direct drone observation "
        "(OBS-1039) and two field reports (OBS-1040, OBS-1043 — the latter flagged as a probable duplicate submission). "
        "The verified blockage of culvert D-2 (EVT-205) is a plausible contributing cause but this is not established. "
        "The TG-2 tide spike (EVT-207) is a single reading and is treated as unverified pending sensor checks. "
        "Fixed Camera North has been stale for ~3 h, so the north seawall has no current direct coverage. "
        "Recommend clearing D-2, re-surveying the service road, and restoring the north camera before the forecast rain."
    )
    rpt.status, rpt.finalized_by, rpt.finalized_at = "final", analyst.id, now
    m1.report_id = rpt.id

    # ------------------------------------------------------------------ second org (isolation tests)
    db.add(
        MonitoredArea(
            id="AREA-NW-1",
            org_id=ORG2_ID,
            name="Northwind yard (fictional)",
            kind="monitored",
            boundary=to_geom(Polygon([(-139.99, 30.0), (-139.98, 30.0), (-139.98, 30.01), (-139.99, 30.01)])),
        )
    )
    db.add(
        DataSource(
            id="SRC-NW-FIELD",
            org_id=ORG2_ID,
            name="Northwind field reports",
            source_type="human_report",
            adapter="manual_entry",
            is_simulated=False,
        )
    )
    db.flush()
    db.add(
        Observation(
            id="OBS-NW-1",
            org_id=ORG2_ID,
            data_source_id="SRC-NW-FIELD",
            area_id="AREA-NW-1",
            category="other",
            title="Northwind private observation",
            location=point(30.005, -139.985),
            observed_at=H(2),
            information_class="unverified_report",
            status="New",
        )
    )

    # ------------------------------------------------------------------ feedback & audit
    db.add(
        FeedbackItem(
            org_id=ORG_ID,
            user_id=analyst.id,
            page="/insights",
            category="feature_request",
            message="Would like to compare three images in a time series, not just two.",
            status="triaged",
        )
    )
    audit.record(
        db,
        org_id=ORG_ID,
        actor=None,
        action="seed",
        entity_type="organization",
        entity_id=ORG_ID,
        summary="Fictional demo scenario seeded (all data synthetic)",
    )
    for mid, who, action, summ, hrs in [
        ("MSN-001", ops, "mission.create", "Created mission MSN-001", 22),
        ("MSN-001", super_, "mission.approve", "Approved mission MSN-001", 21.8),
        ("MSN-001", ops, "mission.start_simulation", "Started simulation for MSN-001", 21),
        ("MSN-001", ops, "mission.complete", "Completed simulation for MSN-001", 20.8),
        ("MSN-002", ops, "mission.create", "Created mission MSN-002", 1.5),
        ("MSN-002", super_, "mission.approve", "Approved mission MSN-002", 1.2),
        ("MSN-003", ops, "mission.create", "Created mission MSN-003", 0.8),
        ("MSN-003", ops, "mission.submit", "Submitted MSN-003 for review", 0.7),
    ]:
        rec = audit.record(
            db, org_id=ORG_ID, actor=who, action=action, entity_type="mission", entity_id=mid, summary=summ
        )
        rec.created_at = H(hrs)
    rec = audit.record(
        db,
        org_id=ORG_ID,
        actor=analyst,
        action="report.finalize",
        entity_type="report",
        entity_id="RPT-001",
        summary="Finalized report RPT-001",
    )
    db.commit()
    return {"org": ORG_ID, "observations": len(O), "now": now.isoformat(), "gsd_m": GSD_M}


def main() -> None:
    ap = argparse.ArgumentParser(description="Seed the fictional AAIP demo scenario")
    ap.add_argument("--reset", action="store_true", help="delete existing data first")
    args = ap.parse_args()
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
        if args.reset:
            reset_all(db)
        if db.get(Organization, ORG_ID):
            print("Demo organisation already exists; use --reset to recreate.")
        else:
            print("Seeded:", seed(db))
        # separate organisation, so it can be added without touching existing data
        from app.seed import secure_site

        if db.get(Organization, secure_site.ORG_ID):
            print("Secure-site demo already exists.")
        else:
            print("Seeded:", secure_site.seed(db))


if __name__ == "__main__":
    _ = engine
    main()
