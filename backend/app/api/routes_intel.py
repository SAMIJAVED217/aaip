"""Unified intelligence: observations, events, conflicts, duplicates, timeline, alerts."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, paginate, require
from app.db import get_db
from app.errors import ApiError
from app.models import (
    Alert,
    AnalystReview,
    AuditLog,
    ChangeFinding,
    DataSource,
    Event,
    EventLink,
    EventObservation,
    EvidenceAsset,
    MonitoredArea,
    Observation,
    TelemetryReading,
    User,
)
from app.schemas import AlertAction, DuplicateResolution, EventLinkRequest, ObservationCreate, ReviewAction
from app.services import alerts as alert_rules
from app.services import audit, correlation
from app.services.geo import point

router = APIRouter(prefix="/api", tags=["intelligence"])

DECISION_STATUS = {
    "verify": "Verified",
    "dismiss": "Dismissed",
    "under_review": "Under Review",
    "reopen": "New",
    "archive": "Archived",
}


def _review_history(db: Session, target_type: str, target_id: str) -> list[dict]:
    rows = db.execute(
        select(AnalystReview, User)
        .join(User, User.id == AnalystReview.reviewer_id)
        .where(AnalystReview.target_type == target_type, AnalystReview.target_id == target_id)
        .order_by(AnalystReview.created_at)
    ).all()
    return [
        {
            "id": r.id,
            "decision": r.decision,
            "from_status": r.from_status,
            "to_status": r.to_status,
            "from_category": r.from_category,
            "to_category": r.to_category,
            "reason": r.reason,
            "linked_evidence": r.linked_evidence,
            "reviewer": u.full_name,
            "at": serial.iso(r.created_at),
        }
        for r, u in rows
    ]


# ----------------------------------------------------------------------------- observations


@router.get("/observations")
def list_observations(
    status: list[str] | None = Query(None),
    category: list[str] | None = Query(None),
    source_id: list[str] | None = Query(None),
    area_id: str | None = None,
    information_class: str | None = None,
    event_id: str | None = None,
    q: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    duplicates_only: bool = False,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    limit, offset = paginate(limit, offset)
    settings = org_settings(db, user)
    qy = (
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == user.org_id)
    )
    if status:
        qy = qy.where(Observation.status.in_(status))
    if category:
        qy = qy.where(Observation.category.in_(category))
    if source_id:
        qy = qy.where(Observation.data_source_id.in_(source_id))
    if area_id:
        qy = qy.where(Observation.area_id == area_id)
    if information_class:
        qy = qy.where(Observation.information_class == information_class)
    if event_id:
        qy = qy.where(Observation.event_id == event_id)
    if start:
        qy = qy.where(Observation.observed_at >= start)
    if end:
        qy = qy.where(Observation.observed_at <= end)
    if duplicates_only:
        qy = qy.where(Observation.duplicate_of_id.is_not(None))
    if q:
        like = f"%{q.strip()}%"
        qy = qy.where(
            or_(
                Observation.id.ilike(like),
                Observation.title.ilike(like),
                Observation.description.ilike(like),
                DataSource.name.ilike(like),
            )
        )
    total = db.scalar(select(func.count()).select_from(qy.subquery()))
    rows = db.execute(qy.order_by(Observation.observed_at.desc()).limit(limit).offset(offset)).all()
    return {
        "items": [serial.observation(o, settings, s) for o, s in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/observations/{obs_id}")
def get_observation(obs_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    o = owned(db, Observation, obs_id, user, "Observation")
    settings = org_settings(db, user)
    src = db.get(DataSource, o.data_source_id)
    dups = db.scalars(select(Observation).where(Observation.duplicate_of_id == o.id)).all()
    original = db.get(Observation, o.duplicate_of_id) if o.duplicate_of_id else None
    rel = db.scalars(select(EventObservation).where(EventObservation.observation_id == o.id)).first()
    findings = db.scalars(select(ChangeFinding).where(ChangeFinding.observation_id == o.id)).all()
    return {
        **serial.observation(o, settings, src),
        "source": serial.source(src, settings) if src else None,
        "assets": [serial.asset(a) for a in o.assets],
        "event": serial.event(db.get(Event, o.event_id)) if o.event_id else None,
        "event_relation": rel.relation if rel else None,
        "possible_duplicates_of_this": [serial.observation(d, settings) for d in dups],
        "duplicate_of": serial.observation(original, settings) if original else None,
        "duplicate_detail": (
            dict(zip(["distance_m", "minutes_apart", "text_similarity"], _dup_detail(o, original), strict=True))
            if original
            else None
        ),
        "linked_findings": [serial.finding(f) for f in findings],
        "reviews": _review_history(db, "observation", o.id),
    }


def _dup_detail(a: Observation, b: Observation) -> list:
    from app.services.geo import from_geom, haversine_m

    pa, pb = from_geom(a.location), from_geom(b.location)
    return [
        round(haversine_m(pa.y, pa.x, pb.y, pb.x), 1),
        round(abs((a.observed_at - b.observed_at).total_seconds()) / 60, 1),
        round(correlation.text_similarity(f"{a.title} {a.description}", f"{b.title} {b.description}"), 3),
    ]


@router.post(
    "/observations", status_code=201, summary="Create an observation (dedup + event linking run automatically)"
)
def create_observation(
    body: ObservationCreate,
    request: Request,
    user: User = Depends(require("observation:create")),
    db: Session = Depends(get_db),
):
    settings = org_settings(db, user)
    src = owned(db, DataSource, body.data_source_id, user, "Data source")
    if src.config_status != "configured":
        raise ApiError(400, "source_unavailable", f"Source '{src.name}' is {src.config_status}")
    info_class = body.information_class
    notes = []
    if src.source_type in ("human_report", "external_incident") and info_class == "observed_fact":
        info_class = "unverified_report"
        notes.append("Information class set to 'unverified report' — human/external reports need analyst verification.")
    area_id = body.area_id
    if area_id:
        owned(db, MonitoredArea, area_id, user, "Area")
    else:
        hit = db.scalars(
            select(MonitoredArea).where(
                MonitoredArea.org_id == user.org_id,
                MonitoredArea.kind == "monitored",
                func.ST_Contains(MonitoredArea.boundary, func.ST_SetSRID(func.ST_MakePoint(body.lon, body.lat), 4326)),
            )
        ).first()
        area_id = hit.id if hit else None
    assets = [owned(db, EvidenceAsset, a, user, "Asset") for a in body.asset_ids]
    now = datetime.now(UTC)
    observed = body.observed_at if body.observed_at.tzinfo else body.observed_at.replace(tzinfo=UTC)
    if observed > now + timedelta(minutes=5):
        raise ApiError(422, "validation_error", "observed_at cannot be in the future")
    o = Observation(
        org_id=user.org_id,
        data_source_id=src.id,
        area_id=area_id,
        category=body.category,
        title=body.title,
        description=body.description,
        location=point(body.lat, body.lon),
        observed_at=observed,
        ingested_at=now,
        information_class=info_class,
        assertion=body.assertion,
        confidence=body.confidence,
        confidence_method=body.confidence_method,
        status="New",
        is_simulated=src.is_simulated,
        created_by=user.id,
    )
    o.assets = assets
    db.add(o)
    db.flush()
    dup = correlation.flag_duplicates(db, o, settings)
    link = None
    if body.link_to_event:
        ev = correlation.find_matching_event(db, o, settings)
        if ev is None:
            ev = Event(
                org_id=user.org_id,
                area_id=area_id,
                category=o.category,
                title=o.title,
                description=o.description,
                location=o.location,
                first_observed_at=o.observed_at,
                last_observed_at=o.observed_at,
                status="New",
            )
            db.add(ev)
            db.flush()
            db.add(
                EventObservation(event_id=ev.id, observation_id=o.id, relation="supporting", note="created with event")
            )
            o.event_id = ev.id
            link = {"event_id": ev.id, "relation": "supporting", "conflict": False, "created": True}
        else:
            link = correlation.attach_to_event(db, o, ev)
    db.flush()
    alert_rules.evaluate(db, user.org_id, settings)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="observation.create",
        entity_type="observation",
        entity_id=o.id,
        summary=f"Created observation {o.id}: {o.title}",
        changes={"duplicate": dup, "event_link": link},
        ip=client_ip(request),
    )
    db.commit()
    return {**serial.observation(o, settings, src), "duplicate": dup, "event_link": link, "notes": notes}


@router.post("/observations/{obs_id}/review")
def review_observation(
    obs_id: str,
    body: ReviewAction,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    o = owned(db, Observation, obs_id, user, "Observation")
    before = o.status
    if body.decision == "annotate":
        stamp = f"[{datetime.now(UTC):%Y-%m-%d %H:%M} {user.full_name}] {body.reason.strip()}"
        o.analyst_notes = (o.analyst_notes + "\n" + stamp).strip()
    else:
        o.status = DECISION_STATUS[body.decision]
    db.add(
        AnalystReview(
            org_id=user.org_id,
            target_type="observation",
            target_id=o.id,
            reviewer_id=user.id,
            decision=body.decision,
            from_status=before,
            to_status=o.status,
            reason=body.reason,
        )
    )
    alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"observation.{body.decision}",
        entity_type="observation",
        entity_id=o.id,
        summary=f"{body.decision} {o.id}: {before} → {o.status}",
        changes={"reason": body.reason},
        ip=client_ip(request),
    )
    db.commit()
    return get_observation(o.id, user, db)


@router.post("/observations/{obs_id}/duplicate-resolution")
def resolve_duplicate(
    obs_id: str,
    body: DuplicateResolution,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    o = owned(db, Observation, obs_id, user, "Observation")
    if not o.duplicate_of_id:
        raise ApiError(400, "invalid_operation", "Observation is not flagged as a possible duplicate")
    before = o.status
    if body.action == "confirm_duplicate":
        o.status = "Dismissed"
        o.analyst_notes = (o.analyst_notes + f"\nConfirmed duplicate of {o.duplicate_of_id}: {body.reason}").strip()
    else:
        o.analyst_notes = (o.analyst_notes + f"\nNot a duplicate of {o.duplicate_of_id}: {body.reason}").strip()
        o.duplicate_of_id, o.duplicate_score = None, None
    db.add(
        AnalystReview(
            org_id=user.org_id,
            target_type="observation",
            target_id=o.id,
            reviewer_id=user.id,
            decision=body.action,
            from_status=before,
            to_status=o.status,
            reason=body.reason,
        )
    )
    alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"observation.{body.action}",
        entity_type="observation",
        entity_id=o.id,
        summary=f"Duplicate review on {o.id}: {body.action}",
        ip=client_ip(request),
    )
    db.commit()
    return get_observation(o.id, user, db)


@router.post("/observations/duplicates/scan", summary="Re-run duplicate detection over the last 7 days")
def scan_duplicates(
    request: Request, user: User = Depends(require("observation:review")), db: Session = Depends(get_db)
):
    settings = org_settings(db, user)
    found = []
    for o in db.scalars(
        select(Observation).where(
            Observation.org_id == user.org_id,
            Observation.duplicate_of_id.is_(None),
            Observation.status != "Dismissed",
            Observation.observed_at >= datetime.now(UTC) - timedelta(days=7),
        )
    ):
        r = correlation.flag_duplicates(db, o, settings)
        if r:
            found.append(r)
    alert_rules.evaluate(db, user.org_id, settings)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="observation.duplicate_scan",
        entity_type="observation",
        entity_id=None,
        summary=f"Duplicate scan flagged {len(found)} observation(s)",
        ip=client_ip(request),
    )
    db.commit()
    return {"flagged": found, "thresholds": settings["duplicates"]}


# ----------------------------------------------------------------------------- events


@router.get("/events")
def list_events(
    status: list[str] | None = Query(None),
    category: list[str] | None = Query(None),
    area_id: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    limit, offset = paginate(limit, offset)
    qy = select(Event).where(Event.org_id == user.org_id)
    if status:
        qy = qy.where(Event.status.in_(status))
    if category:
        qy = qy.where(Event.category.in_(category))
    if area_id:
        qy = qy.where(Event.area_id == area_id)
    if q:
        like = f"%{q.strip()}%"
        qy = qy.where(or_(Event.id.ilike(like), Event.title.ilike(like)))
    total = db.scalar(select(func.count()).select_from(qy.subquery()))
    counts = {
        eid: (sup, con)
        for eid, sup, con in db.execute(
            select(
                EventObservation.event_id,
                func.count().filter(EventObservation.relation == "supporting"),
                func.count().filter(EventObservation.relation == "contradicting"),
            ).group_by(EventObservation.event_id)
        ).all()
    }
    events = db.scalars(qy.order_by(Event.last_observed_at.desc()).limit(limit).offset(offset)).all()
    return {
        "items": [
            serial.event(
                e, {"supporting_count": counts.get(e.id, (0, 0))[0], "contradicting_count": counts.get(e.id, (0, 0))[1]}
            )
            for e in events
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/events/{event_id}")
def get_event(event_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    e = owned(db, Event, event_id, user, "Event")
    settings = org_settings(db, user)
    evd = correlation.event_evidence(db, e.id)
    src = {s.id: s for s in db.scalars(select(DataSource).where(DataSource.org_id == user.org_id))}

    def obs_list(pairs):
        out = []
        for o, note in pairs:
            d = serial.observation(o, settings, src.get(o.data_source_id))
            d["assets"] = [serial.asset(a) for a in o.assets]
            d["link_note"] = note
            out.append(d)
        return out

    related = db.execute(
        select(Event, EventLink.reason)
        .join(EventLink, EventLink.related_event_id == Event.id)
        .where(EventLink.event_id == e.id)
    ).all()
    alerts = db.scalars(
        select(Alert).where(Alert.org_id == user.org_id, Alert.entity_type == "event", Alert.entity_id == e.id)
    ).all()
    history = db.scalars(
        select(AuditLog)
        .where(AuditLog.org_id == user.org_id, AuditLog.entity_type == "event", AuditLog.entity_id == e.id)
        .order_by(AuditLog.created_at)
    ).all()
    return {
        **serial.event(e),
        "supporting": obs_list(evd["supporting"]),
        "contradicting": obs_list(evd["contradicting"]),
        "related_events": [{**serial.event(r), "reason": why} for r, why in related],
        "alerts": [serial.alert(a) for a in alerts],
        "reviews": _review_history(db, "event", e.id),
        "history": [
            {"action": h.action, "summary": h.summary, "actor": h.actor_label, "at": serial.iso(h.created_at)}
            for h in history
        ],
        "system_note": (
            "Conflicting accounts are shown side by side. The platform does not decide which is "
            "correct; an analyst must verify with independent evidence."
        )
        if evd["contradicting"]
        else None,
    }


@router.post("/events/{event_id}/review")
def review_event(
    event_id: str,
    body: ReviewAction,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    e = owned(db, Event, event_id, user, "Event")
    before = e.status
    if body.decision == "annotate":
        stamp = f"[{datetime.now(UTC):%Y-%m-%d %H:%M} {user.full_name}] {body.reason.strip()}"
        e.analyst_notes = (e.analyst_notes + "\n" + stamp).strip()
    else:
        e.status = DECISION_STATUS[body.decision]
    db.add(
        AnalystReview(
            org_id=user.org_id,
            target_type="event",
            target_id=e.id,
            reviewer_id=user.id,
            decision=body.decision,
            from_status=before,
            to_status=e.status,
            reason=body.reason,
        )
    )
    db.flush()
    alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"event.{body.decision}",
        entity_type="event",
        entity_id=e.id,
        summary=f"{body.decision} {e.id}: {before} → {e.status}",
        changes={"reason": body.reason},
        ip=client_ip(request),
    )
    db.commit()
    return get_event(e.id, user, db)


@router.post("/events/{event_id}/link")
def link_observation(
    event_id: str,
    body: EventLinkRequest,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    e = owned(db, Event, event_id, user, "Event")
    o = owned(db, Observation, body.observation_id, user, "Observation")
    db.merge(
        EventObservation(
            event_id=e.id, observation_id=o.id, relation=body.relation, note=body.note or f"linked by {user.full_name}"
        )
    )
    o.event_id = e.id
    if body.relation == "contradicting":
        e.status, o.status = "Conflicting", "Conflicting"
    db.flush()
    alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="event.link",
        entity_type="event",
        entity_id=e.id,
        summary=f"Linked {o.id} to {e.id} as {body.relation}",
        ip=client_ip(request),
    )
    db.commit()
    return get_event(e.id, user, db)


# ----------------------------------------------------------------------------- timeline


def _timeline(db: Session, user: User, start, end, area_id, categories, source_ids, statuses):
    settings = org_settings(db, user)
    qy = (
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == user.org_id, Observation.observed_at.between(start, end))
    )
    if area_id:
        qy = qy.where(Observation.area_id == area_id)
    if categories:
        qy = qy.where(Observation.category.in_(categories))
    if source_ids:
        qy = qy.where(Observation.data_source_id.in_(source_ids))
    if statuses:
        qy = qy.where(Observation.status.in_(statuses))
    items = [serial.observation(o, settings, s) for o, s in db.execute(qy.order_by(Observation.observed_at)).all()]

    gaps = []
    srcs = db.scalars(
        select(DataSource).where(
            DataSource.org_id == user.org_id,
            DataSource.expected_interval_s.is_not(None),
            DataSource.source_type.in_(["weather", "environmental_sensor", "fixed_camera"]),
            DataSource.config_status == "configured",
        )
    )
    for s in srcs:
        if source_ids and s.id not in source_ids:
            continue
        if area_id and s.area_id not in (None, area_id):
            continue
        times = [
            t
            for (t,) in db.execute(
                select(TelemetryReading.recorded_at)
                .where(TelemetryReading.data_source_id == s.id, TelemetryReading.recorded_at.between(start, end))
                .order_by(TelemetryReading.recorded_at)
            ).all()
        ]
        threshold = timedelta(seconds=s.expected_interval_s * settings["freshness"]["stale_factor"])
        prev = start
        for t in times + [min(end, datetime.now(UTC))]:
            t = t if t.tzinfo else t.replace(tzinfo=UTC)
            if t - prev > threshold:
                gaps.append(
                    {
                        "source_id": s.id,
                        "source_name": s.name,
                        "start": prev.isoformat(),
                        "end": t.isoformat(),
                        "minutes": round((t - prev).total_seconds() / 60),
                        "ongoing": t >= min(end, datetime.now(UTC)) - timedelta(seconds=1),
                    }
                )
            prev = t
    return items, gaps


@router.get("/timeline", summary="Chronological observations plus detected data gaps")
def timeline(
    start: datetime | None = None,
    end: datetime | None = None,
    area_id: str | None = None,
    categories: list[str] | None = Query(None),
    source_ids: list[str] | None = Query(None),
    statuses: list[str] | None = Query(None),
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    now = datetime.now(UTC)
    start, end = start or now - timedelta(hours=72), end or now
    items, gaps = _timeline(db, user, start, end, area_id, categories, source_ids, statuses)
    return {"start": start.isoformat(), "end": end.isoformat(), "items": items, "gaps": gaps}


@router.get("/timeline/export", summary="Export the filtered event history (CSV or JSON)")
def export_timeline(
    format: str = Query("csv", pattern="^(csv|json)$"),
    start: datetime | None = None,
    end: datetime | None = None,
    area_id: str | None = None,
    categories: list[str] | None = Query(None),
    source_ids: list[str] | None = Query(None),
    statuses: list[str] | None = Query(None),
    request: Request = None,
    user: User = Depends(require("report:export")),
    db: Session = Depends(get_db),
):
    now = datetime.now(UTC)
    start, end = start or now - timedelta(hours=72), end or now
    items, gaps = _timeline(db, user, start, end, area_id, categories, source_ids, statuses)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="timeline.export",
        entity_type="timeline",
        entity_id=None,
        summary=f"Exported {len(items)} timeline items as {format}",
        ip=client_ip(request) if request else None,
    )
    db.commit()
    stamp = now.strftime("%Y%m%d-%H%M")
    if format == "json":
        return Response(
            json.dumps({"start": start.isoformat(), "end": end.isoformat(), "items": items, "gaps": gaps}, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="event-history-{stamp}.json"'},
        )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "id",
            "observed_at",
            "ingested_at",
            "temporal_class",
            "simulated",
            "category",
            "title",
            "source_id",
            "source_name",
            "information_class",
            "assertion",
            "status",
            "event_id",
            "lat",
            "lon",
            "duplicate_of",
        ]
    )
    for i in items:
        loc = i.get("location") or {}
        w.writerow(
            [
                i["id"],
                i["observed_at"],
                i["ingested_at"],
                i["temporal_class"],
                i["simulated"],
                i["category"],
                i["title"],
                i["data_source_id"],
                i["source_name"],
                i["information_class"],
                i["assertion"],
                i["status"],
                i["event_id"],
                loc.get("lat"),
                loc.get("lon"),
                i["duplicate_of_id"],
            ]
        )
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="event-history-{stamp}.csv"'},
    )


# ----------------------------------------------------------------------------- alerts


@router.get("/alerts")
def list_alerts(
    status: list[str] | None = Query(None),
    severity: list[str] | None = Query(None),
    alert_type: list[str] | None = Query(None),
    area_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    limit, offset = paginate(limit, offset)
    qy = select(Alert).where(Alert.org_id == user.org_id)
    if status:
        qy = qy.where(Alert.status.in_(status))
    if severity:
        qy = qy.where(Alert.severity.in_(severity))
    if alert_type:
        qy = qy.where(Alert.alert_type.in_(alert_type))
    if area_id:
        qy = qy.where(Alert.area_id == area_id)
    total = db.scalar(select(func.count()).select_from(qy.subquery()))
    rows = db.scalars(qy.order_by(Alert.updated_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [serial.alert(a) for a in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/alerts/{alert_id}/action")
def alert_action(
    alert_id: str,
    body: AlertAction,
    request: Request,
    user: User = Depends(require("alert:manage")),
    db: Session = Depends(get_db),
):
    a = owned(db, Alert, alert_id, user, "Alert")
    before = a.status
    note = {"at": datetime.now(UTC).isoformat(), "by": user.full_name, "action": body.action, "text": body.note}
    if body.action == "acknowledge":
        a.status = "acknowledged"
    elif body.action == "escalate":
        a.status = "escalated"
        a.severity = {"info": "warning", "warning": "critical"}.get(a.severity, "critical")
    elif body.action == "dismiss":
        a.status = "dismissed"
    elif body.action == "reopen":
        a.status = "open"
    a.notes = a.notes + [note]
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"alert.{body.action}",
        entity_type="alert",
        entity_id=a.id,
        summary=f"{body.action} alert {a.id}: {before} → {a.status}",
        changes={"note": body.note},
        ip=client_ip(request),
    )
    db.commit()
    return serial.alert(a)


@router.post("/alerts/evaluate", summary="Re-run all alert rules now")
def evaluate_alerts(user: User = Depends(require("alert:manage")), db: Session = Depends(get_db)):
    counts = alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    db.commit()
    return {"raised_or_updated": counts}
