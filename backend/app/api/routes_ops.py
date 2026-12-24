"""Overview dashboard, operational map, data sources, fleet and monitored areas."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from shapely.geometry import shape
from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, picture_response, require
from app.db import get_db
from app.errors import ApiError
from app.models import (
    AircraftProfile,
    Alert,
    AuditLog,
    DataSource,
    Event,
    EvidenceAsset,
    IntelligenceReport,
    Mission,
    MonitoredArea,
    Observation,
    Organization,
    TelemetryReading,
    User,
)
from app.schemas import AreaCreate, AreaUpdate, SourceUpdate
from app.services import audit, ingest
from app.services.adapters import REGISTRY, poll_source
from app.services.coverage import sector_coverage
from app.services.freshness import source_health
from app.services.geo import area_m2, latlon, to_geom
from app.services.storage import get_storage, sha256

router = APIRouter(prefix="/api", tags=["operations"])


def _latest_positions(db: Session, org_id: str) -> dict[str, dict]:
    cs = literal_column("telemetry_readings.values->>'callsign'")
    rows = db.scalars(
        select(TelemetryReading)
        .where(
            TelemetryReading.org_id == org_id,
            TelemetryReading.kind == "drone_position",
            TelemetryReading.recorded_at >= datetime.now(UTC) - timedelta(days=2),
        )
        .ext(distinct_on(cs))
        .order_by(cs, TelemetryReading.recorded_at.desc())
    ).all()
    return {
        r.values.get("callsign"): {
            **r.values,
            "recorded_at": serial.iso(r.recorded_at),
            "position": latlon(r.location),
            "simulated": r.is_simulated,
        }
        for r in rows
    }


# ----------------------------------------------------------------------------- dashboard


@router.get("/dashboard/overview", summary="Overview metrics — all derived from stored records")
def overview(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    settings = org_settings(db, user)
    now = datetime.now(UTC)
    srcs = db.scalars(select(DataSource).where(DataSource.org_id == user.org_id)).all()
    health = [(s, source_health(s, settings, now)) for s in srcs]
    by_status: dict[str, int] = {}
    for _, h in health:
        by_status[h["status"]] = by_status.get(h["status"], 0) + 1
    aircraft = db.scalars(select(AircraftProfile).where(AircraftProfile.org_id == user.org_id)).all()
    src_by_id = {s.id: h for s, h in health}
    ac_online = sum(
        1
        for a in aircraft
        if a.telemetry_source_id and src_by_id.get(a.telemetry_source_id, {}).get("status") == "online"
    )
    positions = _latest_positions(db, user.org_id)
    airborne = sum(1 for p in positions.values() if str(p.get("state", "")).startswith("simulated_mission"))
    count = lambda q: db.scalar(select(func.count()).select_from(q.subquery()))  # noqa: E731
    awaiting = count(
        select(Observation.id).where(Observation.org_id == user.org_id, Observation.status.in_(["New", "Under Review"]))
    )
    conflicting = count(select(Event.id).where(Event.org_id == user.org_id, Event.status == "Conflicting"))
    open_alerts = db.scalars(
        select(Alert).where(Alert.org_id == user.org_id, Alert.status.in_(["open", "escalated"]))
    ).all()
    active_missions = count(
        select(Mission.id).where(Mission.org_id == user.org_id, Mission.status == "Simulated In Progress")
    )
    pending_missions = count(
        select(Mission.id).where(Mission.org_id == user.org_id, Mission.status == "Awaiting Review")
    )
    recent = db.scalars(
        select(AuditLog)
        .where(AuditLog.org_id == user.org_id, AuditLog.action != "auth.login")
        .order_by(AuditLog.created_at.desc())
        .limit(8)
    ).all()
    recent_obs = db.execute(
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == user.org_id)
        .order_by(Observation.observed_at.desc())
        .limit(6)
    ).all()
    reports = db.scalars(
        select(IntelligenceReport)
        .where(IntelligenceReport.org_id == user.org_id)
        .order_by(IntelligenceReport.created_at.desc())
        .limit(5)
    ).all()
    src_type_counts: dict[str, int] = {}
    for _o, s in db.execute(
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == user.org_id, Observation.observed_at >= now - timedelta(days=7))
    ).all():
        src_type_counts[s.source_type] = src_type_counts.get(s.source_type, 0) + 1
    return {
        "generated_at": now.isoformat(),
        "metrics": {
            "aircraft_registered": len(aircraft),
            "aircraft_telemetry_online": ac_online,
            "aircraft_in_simulated_flight": airborne,
            "sources_total": len(srcs),
            "sources_by_status": by_status,
            "active_simulated_missions": active_missions,
            "missions_awaiting_review": pending_missions,
            "observations_awaiting_review": awaiting,
            "conflicting_events": conflicting,
            "alerts_open": len(open_alerts),
            "alerts_by_severity": {
                sev: sum(1 for a in open_alerts if a.severity == sev) for sev in ("critical", "warning", "info")
            },
        },
        "source_health": [{"id": s.id, "name": s.name, "source_type": s.source_type, **h} for s, h in health],
        "observations_by_source_type_7d": src_type_counts,
        "recent_observations": [serial.observation(o, settings, s) for o, s in recent_obs],
        "recent_activity": [
            {
                "id": a.id,
                "action": a.action,
                "summary": a.summary,
                "actor": a.actor_label,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "at": serial.iso(a.created_at),
            }
            for a in recent
        ],
        "top_alerts": [
            serial.alert(a)
            for a in sorted(
                open_alerts,
                key=lambda a: ({"critical": 0, "warning": 1, "info": 2}[a.severity], -a.created_at.timestamp()),
            )[:6]
        ],
        "recent_reports": [serial.report(r) for r in reports],
    }


# ----------------------------------------------------------------------------- map


@router.get("/map/config")
def map_config(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.org_id)
    s = org_settings(db, user)
    m = (org.settings or {}).get("map", {})
    return {
        "basemap_url": f"/api/map/basemap?org={user.org_id}" if m.get("basemap_key") else None,
        "basemap_bounds": m.get("basemap_bounds"),
        "center": m.get("center"),
        "default_zoom": s["map"].get("default_zoom", 15),
        "show_reference_tiles": s["map"].get("show_reference_tiles", False),
        "reference_tiles": {
            "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "attribution": "© OpenStreetMap contributors",
        },
        "note": "Demo facility is fictional and placed in open ocean (30°N 140°W); reference tiles show only sea.",
    }


@router.get("/map/basemap", response_class=Response)
def basemap(request: Request, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.org_id)
    key = (org.settings or {}).get("map", {}).get("basemap_key")
    if not key or not get_storage().exists(key):
        raise ApiError(404, "not_found", "No basemap configured for this organisation")
    data = get_storage().get(key)
    return picture_response(request, sha256(data), lambda: data, "image/jpeg")


@router.get("/map/features", summary="All map layers as GeoJSON-ish collections, filtered")
def map_features(
    start: datetime | None = None,
    end: datetime | None = None,
    categories: list[str] | None = Query(None),
    source_ids: list[str] | None = Query(None),
    statuses: list[str] | None = Query(None),
    area_id: str | None = None,
    q: str | None = None,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    settings = org_settings(db, user)
    now = datetime.now(UTC)
    start = start or now - timedelta(days=4)
    end = end or now + timedelta(minutes=5)
    oq = (
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == user.org_id, Observation.observed_at.between(start, end))
    )
    eq = select(Event).where(
        Event.org_id == user.org_id, Event.last_observed_at >= start, Event.first_observed_at <= end
    )
    if categories:
        oq, eq = oq.where(Observation.category.in_(categories)), eq.where(Event.category.in_(categories))
    if source_ids:
        oq = oq.where(Observation.data_source_id.in_(source_ids))
        eq = eq.where(Event.id.in_(select(Observation.event_id).where(Observation.data_source_id.in_(source_ids))))
    if statuses:
        oq, eq = oq.where(Observation.status.in_(statuses)), eq.where(Event.status.in_(statuses))
    if area_id:
        oq, eq = oq.where(Observation.area_id == area_id), eq.where(Event.area_id == area_id)
    if q:
        like = f"%{q.strip()}%"
        oq = oq.where(
            or_(
                Observation.id.ilike(like),
                Observation.title.ilike(like),
                Observation.category.ilike(like),
                DataSource.name.ilike(like),
                Observation.event_id.ilike(like),
            )
        )
        eq = eq.where(or_(Event.id.ilike(like), Event.title.ilike(like), Event.category.ilike(like)))
    areas = db.scalars(select(MonitoredArea).where(MonitoredArea.org_id == user.org_id)).all()
    srcs = db.scalars(
        select(DataSource).where(DataSource.org_id == user.org_id, DataSource.location.is_not(None))
    ).all()
    positions = _latest_positions(db, user.org_id)
    wx = db.scalars(
        select(TelemetryReading)
        .where(TelemetryReading.org_id == user.org_id, TelemetryReading.kind == "weather")
        .order_by(TelemetryReading.recorded_at.desc())
    ).first()
    pq = select(EvidenceAsset).where(
        EvidenceAsset.org_id == user.org_id,
        EvidenceAsset.kind == "image",
        EvidenceAsset.is_synthetic.is_(False),
        EvidenceAsset.location.is_not(None),
        func.coalesce(EvidenceAsset.captured_at, EvidenceAsset.created_at).between(start, end),
    )
    if area_id:
        pq = pq.where(EvidenceAsset.area_id == area_id)
    if source_ids:
        pq = pq.where(EvidenceAsset.data_source_id.in_(source_ids))
    photos = db.scalars(pq.order_by(EvidenceAsset.created_at.desc()).limit(500)).all()
    active = db.scalars(
        select(Mission).where(
            Mission.org_id == user.org_id, Mission.status.in_(["Simulated In Progress", "Approved", "Awaiting Review"])
        )
    ).all()
    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "areas": [serial.area(a) for a in areas if a.kind == "monitored"],
        "restricted": [serial.area(a) for a in areas if a.kind == "restricted"],
        "assets": [{**a, "area_id": ar.id} for ar in areas for a in (ar.assets or [])],
        "sources": [
            {
                "id": s.id,
                "name": s.name,
                "source_type": s.source_type,
                "location": latlon(s.location),
                "health": source_health(s, settings, now),
                "is_simulated": s.is_simulated,
            }
            for s in srcs
        ],
        "drones": [{"callsign": k, **v} for k, v in positions.items()],
        "photos": [
            {
                "id": p.id,
                "title": p.title,
                "captured_at": serial.iso(p.captured_at),
                "location": latlon(p.location),
                "thumb_url": f"/api/assets/{p.id}/thumb?v={p.sha256[:12]}",
            }
            for p in photos
        ],
        "observations": [
            serial.observation(o, settings, s) for o, s in db.execute(oq.order_by(Observation.observed_at)).all()
        ],
        "events": [serial.event(e) for e in db.scalars(eq.order_by(Event.first_observed_at))],
        "weather": (
            {
                "recorded_at": serial.iso(wx.recorded_at),
                "location": latlon(wx.location),
                **wx.values,
                "simulated": wx.is_simulated,
            }
            if wx
            else None
        ),
        "mission_routes": [
            {
                "mission_id": m.id,
                "name": m.name,
                "status": m.status,
                "route": serial.route(next(r for r in m.routes if r.id == m.selected_route_id)),
            }
            for m in active
            if m.selected_route_id and any(r.id == m.selected_route_id for r in m.routes)
        ],
    }


# ----------------------------------------------------------------------------- sources & fleet


@router.get("/sources")
def list_sources(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    settings = org_settings(db, user)
    counts = dict(
        db.execute(
            select(Observation.data_source_id, func.count())
            .where(Observation.org_id == user.org_id)
            .group_by(Observation.data_source_id)
        ).all()
    )
    rcounts = dict(
        db.execute(
            select(TelemetryReading.data_source_id, func.count())
            .where(TelemetryReading.org_id == user.org_id)
            .group_by(TelemetryReading.data_source_id)
        ).all()
    )
    return [
        serial.source(s, settings, {"observation_count": counts.get(s.id, 0), "reading_count": rcounts.get(s.id, 0)})
        for s in db.scalars(select(DataSource).where(DataSource.org_id == user.org_id).order_by(DataSource.name))
    ]


@router.get("/sources/adapters", summary="Registered adapters (all mock in this MVP)")
def adapters(user: User = Depends(require("dashboard:view"))):
    return [a.info.__dict__ for a in REGISTRY.values()]


@router.get("/sources/{source_id}")
def get_source(source_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    s = owned(db, DataSource, source_id, user, "Data source")
    settings = org_settings(db, user)
    readings = db.scalars(
        select(TelemetryReading)
        .where(TelemetryReading.data_source_id == s.id)
        .order_by(TelemetryReading.recorded_at.desc())
        .limit(25)
    ).all()
    obs = db.scalars(
        select(Observation).where(Observation.data_source_id == s.id).order_by(Observation.observed_at.desc()).limit(50)
    ).all()
    logs = db.scalars(
        select(AuditLog)
        .where(AuditLog.entity_type == "data_source", AuditLog.entity_id == s.id)
        .order_by(AuditLog.created_at.desc())
        .limit(20)
    ).all()
    frame = ingest.frame_info(s)
    return {
        **serial.source(s, settings),
        "accepts_kinds": ingest.SOURCE_KINDS.get(s.source_type, []) if s.adapter == ingest.ADAPTER else [],
        "latest_frame": frame,
        "recent_readings": [
            {
                "recorded_at": serial.iso(r.recorded_at),
                "ingested_at": serial.iso(r.ingested_at),
                "kind": r.kind,
                "values": r.values,
                "simulated": r.is_simulated,
            }
            for r in readings
        ],
        "observations": [serial.observation(o, settings, s) for o in obs],
        "diagnostics": {
            "last_error": s.last_error,
            "last_attempt_at": serial.iso(s.last_attempt_at),
            "config": {k: v for k, v in (s.config or {}).items() if "key" not in k.lower()},
        },
        "audit": [
            {"action": a.action, "summary": a.summary, "actor": a.actor_label, "at": serial.iso(a.created_at)}
            for a in logs
        ],
    }


@router.patch("/sources/{source_id}")
def update_source(
    source_id: str,
    body: SourceUpdate,
    request: Request,
    user: User = Depends(require("source:manage")),
    db: Session = Depends(get_db),
):
    s = owned(db, DataSource, source_id, user, "Data source")
    if s.config_status == "not_configured" and body.config_status == "configured":
        raise ApiError(400, "not_configured", "This provider has no adapter credentials; it cannot be enabled here")
    changes = body.model_dump(exclude_none=True)
    notes = changes.pop("reliability_notes", None)
    for k, v in changes.items():
        setattr(s, k, v)
    if notes is not None:
        s.reliability = {**(s.reliability or {}), "notes": notes}
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="source.update",
        entity_type="data_source",
        entity_id=s.id,
        summary=f"Updated source {s.name}",
        changes=body.model_dump(exclude_none=True),
        ip=client_ip(request),
    )
    db.commit()
    return serial.source(s, org_settings(db, user))


@router.post("/sources/{source_id}/poll", summary="Poll the source's adapter now (mock adapters only in MVP)")
def poll(
    source_id: str, request: Request, user: User = Depends(require("source:manage")), db: Session = Depends(get_db)
):
    s = owned(db, DataSource, source_id, user, "Data source")
    result = poll_source(db, s, datetime.now(UTC), force=True)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="source.poll",
        entity_type="data_source",
        entity_id=s.id,
        summary=f"Manual poll of {s.name}: {'ok' if result.get('ok') else result.get('error')}",
        ip=client_ip(request),
    )
    db.commit()
    return {"result": result, "source": serial.source(s, org_settings(db, user))}


@router.get("/fleet", summary="Aircraft profiles with latest simulated telemetry")
def fleet(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    settings = org_settings(db, user)
    pos = _latest_positions(db, user.org_id)
    out = []
    for a in db.scalars(
        select(AircraftProfile).where(AircraftProfile.org_id == user.org_id).order_by(AircraftProfile.callsign)
    ):
        src = db.get(DataSource, a.telemetry_source_id) if a.telemetry_source_id else None
        out.append(
            {
                **serial.aircraft(a),
                "telemetry": pos.get(a.callsign),
                "telemetry_source": {"id": src.id, "name": src.name, "health": source_health(src, settings)}
                if src
                else None,
            }
        )
    return out


@router.get("/aircraft")
def aircraft(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    return [
        serial.aircraft(a)
        for a in db.scalars(
            select(AircraftProfile).where(AircraftProfile.org_id == user.org_id).order_by(AircraftProfile.callsign)
        )
    ]


# ----------------------------------------------------------------------------- areas


@router.get("/areas")
def list_areas(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    return [
        serial.area(a)
        for a in db.scalars(
            select(MonitoredArea)
            .where(MonitoredArea.org_id == user.org_id)
            .order_by(MonitoredArea.kind, MonitoredArea.name)
        )
    ]


@router.get("/areas/{area_id}/coverage", summary="Sectors with/without direct observation in a window")
def area_coverage(
    area_id: str,
    hours: float = Query(24, gt=0, le=720),
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    a = owned(db, MonitoredArea, area_id, user, "Area")
    return {"area_id": a.id, "hours": hours, "sectors": sector_coverage(db, a, hours)}


def _check_polygon(geojson: dict):
    poly = shape(geojson)
    if not poly.is_valid:
        raise ApiError(422, "validation_error", "Boundary polygon is self-intersecting or invalid")
    if area_m2(poly) > 50_000_000:
        raise ApiError(422, "validation_error", "Boundary larger than 50 km² is not supported in the MVP")
    return poly


@router.post("/areas", status_code=201)
def create_area(
    body: AreaCreate, request: Request, user: User = Depends(require("settings:manage")), db: Session = Depends(get_db)
):
    poly = _check_polygon(body.boundary.model_dump())
    a = MonitoredArea(
        org_id=user.org_id,
        name=body.name,
        description=body.description,
        kind=body.kind,
        boundary=to_geom(poly),
        observation_schedule_hours=body.observation_schedule_hours,
        launch_point={"lat": poly.centroid.y, "lon": poly.centroid.x},
        is_fictional=False,
    )
    db.add(a)
    db.flush()
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="area.create",
        entity_type="area",
        entity_id=a.id,
        summary=f"Created {a.kind} area {a.name}",
        ip=client_ip(request),
    )
    db.commit()
    return serial.area(a)


@router.patch("/areas/{area_id}")
def update_area(
    area_id: str,
    body: AreaUpdate,
    request: Request,
    user: User = Depends(require("settings:manage")),
    db: Session = Depends(get_db),
):
    a = owned(db, MonitoredArea, area_id, user, "Area")
    changes = body.model_dump(exclude_none=True)
    if body.boundary:
        a.boundary = to_geom(_check_polygon(body.boundary.model_dump()))
        changes["boundary"] = "updated"
    for k in ("name", "description", "observation_schedule_hours"):
        if k in changes:
            setattr(a, k, changes[k])
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="area.update",
        entity_type="area",
        entity_id=a.id,
        summary=f"Updated area {a.name}",
        changes=changes,
        ip=client_ip(request),
    )
    db.commit()
    return serial.area(a)
