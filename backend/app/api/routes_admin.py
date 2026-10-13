"""Intelligence reports, audit log, settings/retention, feedback and vocabulary."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, paginate, require
from app.config import get_settings
from app.db import get_db
from app.domain import (
    ALERT_STATUSES,
    CHANGE_CATEGORIES,
    EVENT_STATUSES,
    FINDING_STATUSES,
    INFORMATION_CLASSES,
    MISSION_OBJECTIVES,
    MISSION_STATUSES,
    OBSERVATION_CATEGORIES,
    SOURCE_TYPES,
    merged_settings,
)
from app.errors import ApiError
from app.models import (
    AuditLog,
    Event,
    EvidenceAsset,
    FeedbackItem,
    IntelligenceReport,
    Mission,
    MonitoredArea,
    Observation,
    Organization,
    ReportEvidence,
    TelemetryReading,
    User,
)
from app.schemas import FeedbackCreate, FeedbackUpdate, OrgSettingsUpdate, ReportCreate, ReportUpdate
from app.services import assistant, audit, reports
from app.services.adapters import REGISTRY
from app.services.geo import from_geom
from app.services.storage import get_storage

router = APIRouter(prefix="/api", tags=["reports, audit & settings"])


# ----------------------------------------------------------------------------- reports


@router.get("/reports")
def list_reports(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.org_id == user.org_id))}
    counts = dict(db.execute(select(ReportEvidence.report_id, func.count()).group_by(ReportEvidence.report_id)).all())
    return [
        {**serial.report(r), "created_by_name": users.get(r.created_by), "evidence_count": counts.get(r.id, 0)}
        for r in db.scalars(
            select(IntelligenceReport)
            .where(IntelligenceReport.org_id == user.org_id)
            .order_by(IntelligenceReport.created_at.desc())
        )
    ]


@router.post("/reports", status_code=201, summary="Generate a draft report from selected records")
def create_report(
    body: ReportCreate, request: Request, user: User = Depends(require("report:create")), db: Session = Depends(get_db)
):
    if body.area_id:
        owned(db, MonitoredArea, body.area_id, user, "Area")
    for mid in body.mission_ids or []:
        owned(db, Mission, mid, user, "Mission")
    for eid in body.event_ids or []:
        owned(db, Event, eid, user, "Event")
    sel = body.model_dump(exclude={"title", "area_id", "period_start", "period_end"}, exclude_none=True)
    r = IntelligenceReport(
        org_id=user.org_id,
        title=body.title,
        area_id=body.area_id,
        mission_id=(body.mission_ids or [None])[0],
        period_start=body.period_start,
        period_end=body.period_end,
        created_by=user.id,
        selection=sel,
        status="draft",
    )
    db.add(r)
    db.flush()
    reports.build(db, r, user)
    if r.mission_id:
        m = db.get(Mission, r.mission_id)
        if m.status == "Completed":
            m.status = "Report Generated"
            m.report_id = r.id
            audit.record(
                db,
                org_id=user.org_id,
                actor=user,
                action="mission.report_generated",
                entity_type="mission",
                entity_id=m.id,
                summary=f"Completed → Report Generated ({r.id})",
                ip=client_ip(request),
            )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="report.create",
        entity_type="report",
        entity_id=r.id,
        summary=f"Generated draft report {r.id}: {r.title}",
        ip=client_ip(request),
    )
    db.commit()
    return serial.report(r, full=True)


@router.get("/reports/{report_id}")
def get_report(report_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    r = owned(db, IntelligenceReport, report_id, user, "Report")
    ev = db.scalars(select(ReportEvidence).where(ReportEvidence.report_id == r.id)).all()
    return {
        **serial.report(r, full=True),
        "evidence": [{"entity_type": e.entity_type, "entity_id": e.entity_id, "section": e.section} for e in ev],
    }


@router.patch("/reports/{report_id}")
def update_report(
    report_id: str,
    body: ReportUpdate,
    request: Request,
    user: User = Depends(require("report:create")),
    db: Session = Depends(get_db),
):
    r = owned(db, IntelligenceReport, report_id, user, "Report")
    if r.status == "final":
        raise ApiError(409, "invalid_state", "Final reports are immutable; generate a new report instead")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(r, k, v)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="report.update",
        entity_type="report",
        entity_id=r.id,
        summary=f"Edited report {r.id}",
        ip=client_ip(request),
    )
    db.commit()
    return serial.report(r, full=True)


@router.post("/reports/{report_id}/regenerate")
def regenerate_report(
    report_id: str, request: Request, user: User = Depends(require("report:create")), db: Session = Depends(get_db)
):
    r = owned(db, IntelligenceReport, report_id, user, "Report")
    if r.status == "final":
        raise ApiError(409, "invalid_state", "Final reports are immutable")
    reports.build(db, r, user)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="report.regenerate",
        entity_type="report",
        entity_id=r.id,
        summary=f"Regenerated report {r.id} from current records",
        ip=client_ip(request),
    )
    db.commit()
    return serial.report(r, full=True)


@router.post("/reports/{report_id}/finalize")
def finalize_report(
    report_id: str, request: Request, user: User = Depends(require("report:create")), db: Session = Depends(get_db)
):
    r = owned(db, IntelligenceReport, report_id, user, "Report")
    if r.status == "final":
        raise ApiError(409, "invalid_state", "Report is already final")
    if len((r.analyst_conclusions or "").strip()) < 20:
        raise ApiError(422, "validation_error", "Analyst conclusions (≥20 characters) are required before finalising")
    r.status, r.finalized_by, r.finalized_at = "final", user.id, datetime.now(UTC)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="report.finalize",
        entity_type="report",
        entity_id=r.id,
        summary=f"Finalized report {r.id}",
        ip=client_ip(request),
    )
    db.commit()
    return serial.report(r, full=True)


def _pdf_assets(db: Session, r: IntelligenceReport) -> tuple[bytes | None, dict[str, bytes]]:
    org = db.get(Organization, r.org_id)
    m = (org.settings or {}).get("map", {})
    st = get_storage()
    map_png = None
    if m.get("basemap_key") and r.area_id and st.exists(m["basemap_key"]):
        area = db.get(MonitoredArea, r.area_id)
        events = []
        for e in db.scalars(select(Event).where(Event.org_id == r.org_id, Event.area_id == r.area_id)):
            p = from_geom(e.location)
            if p is not None:
                events.append((p.y, p.x, e.status))
        map_png = reports.render_map_snapshot(
            st.get(m["basemap_key"]), m["basemap_bounds"], from_geom(area.boundary), events
        )
    images = {}
    for im in r.content.get("imagery", []):
        aid = im.get("overlay_asset_id")
        a = db.get(EvidenceAsset, aid) if aid else None
        if a and a.org_id == r.org_id:
            images[aid] = st.get(a.storage_key)
    return map_png, images


@router.get("/reports/{report_id}/export", summary="Download as PDF, CSV (appendix + timeline) or JSON")
def export_report(
    report_id: str,
    request: Request,
    format: str = Query("pdf", pattern="^(pdf|csv|json)$"),
    user: User = Depends(require("report:export")),
    db: Session = Depends(get_db),
):
    r = owned(db, IntelligenceReport, report_id, user, "Report")
    if format == "json":
        data, mime = reports.export_json(r), "application/json"
    elif format == "csv":
        data, mime = reports.export_csv(r), "text/csv"
    else:
        map_png, images = _pdf_assets(db, r)
        data, mime = reports.export_pdf(r, map_png, images), "application/pdf"
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="report.export",
        entity_type="report",
        entity_id=r.id,
        summary=f"Exported {r.id} as {format.upper()}",
        ip=client_ip(request),
    )
    db.commit()
    return Response(
        data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{r.id}-{r.status}.{format}"'}
    )


# ----------------------------------------------------------------------------- audit


def _audit_query(user, action, entity_type, entity_id, actor_id, start, end):
    q = select(AuditLog).where(AuditLog.org_id == user.org_id)
    if action:
        q = q.where(AuditLog.action.ilike(f"{action}%"))
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    if start:
        q = q.where(AuditLog.created_at >= start)
    if end:
        q = q.where(AuditLog.created_at <= end)
    return q


@router.get("/audit")
def list_audit(
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    actor_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(require("audit:view")),
    db: Session = Depends(get_db),
):
    limit, offset = paginate(limit, offset)
    q = _audit_query(user, action, entity_type, entity_id, actor_id, start, end)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return {
        "items": [
            {
                "id": a.id,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "summary": a.summary,
                "actor": a.actor_label,
                "actor_id": a.actor_id,
                "changes": a.changes,
                "ip_address": a.ip_address,
                "at": serial.iso(a.created_at),
            }
            for a in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/audit/export")
def export_audit(
    request: Request,
    action: str | None = None,
    entity_type: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    user: User = Depends(require("audit:view")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        _audit_query(user, action, entity_type, None, None, start, end)
        .order_by(AuditLog.created_at.desc())
        .limit(10000)
    ).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "at", "actor", "action", "entity_type", "entity_id", "summary", "ip_address"])
    for a in rows:
        w.writerow(
            [
                a.id,
                serial.iso(a.created_at),
                a.actor_label,
                a.action,
                a.entity_type,
                a.entity_id,
                a.summary,
                a.ip_address,
            ]
        )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="audit.export",
        entity_type="audit",
        entity_id=None,
        summary=f"Exported {len(rows)} audit records",
        ip=client_ip(request),
    )
    db.commit()
    return Response(
        buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'}
    )


# ----------------------------------------------------------------------------- settings


@router.get("/settings")
def get_settings_view(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    s = get_settings()
    provider = assistant.get_provider()
    return {
        "settings": org_settings(db, user),
        "can_edit": "settings:manage" in user.permission_codes,
        "integrations": {
            "adapters": [{**a.info.__dict__} for a in REGISTRY.values()],
            "storage_backend": s.storage_backend,
            "llm": {
                "provider": s.llm_provider,
                "configured": provider is not None,
                "note": "API keys are read from server environment variables and never exposed to the browser.",
            },
            "environment": s.environment,
            "simulator_enabled": s.simulator_enabled,
        },
        "descriptions": {
            "freshness": "When sources/observations count as delayed, stale or historical (multiples of expected interval).",
            "duplicates": "Time/distance/text thresholds for flagging possible duplicates (flag only, never delete).",
            "change_detection": "Pixel-difference threshold, minimum region size and 'significant change' alert level.",
            "alerts": "Sensor anomaly z-score, rainfall-rate and forecast alert thresholds.",
            "forecast": "Age after which a dynamic forecast input is treated as stale.",
            "retention": "How long raw telemetry, observations and audit records are kept.",
            "map": "Reference tile layer (OpenStreetMap) visibility and default zoom.",
            "ai": "Allow sending retrieved records to the configured external language model.",
        },
    }


@router.put("/settings")
def put_settings(
    body: OrgSettingsUpdate,
    request: Request,
    user: User = Depends(require("settings:manage")),
    db: Session = Depends(get_db),
):
    org = db.get(Organization, user.org_id)
    current = dict(org.settings or {})
    changed = body.model_dump(exclude_none=True)
    for section, values in changed.items():
        current[section] = {**current.get(section, {}), **values}
    org.settings = current
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="settings.update",
        entity_type="organization",
        entity_id=org.id,
        summary=f"Updated settings: {', '.join(changed)}",
        changes=changed,
        ip=client_ip(request),
    )
    db.commit()
    return {"settings": merged_settings(org.settings)}


def _retention_counts(db: Session, user: User) -> dict:
    s = org_settings(db, user)["retention"]
    now = datetime.now(UTC)
    t_cut, o_cut, a_cut = (
        now - timedelta(days=s["telemetry_days"]),
        now - timedelta(days=s["observations_days"]),
        now - timedelta(days=s["audit_days"]),
    )
    return {
        "policy": s,
        "telemetry_to_delete": db.scalar(
            select(func.count())
            .select_from(TelemetryReading)
            .where(TelemetryReading.org_id == user.org_id, TelemetryReading.recorded_at < t_cut)
        ),
        "observations_to_archive": db.scalar(
            select(func.count())
            .select_from(Observation)
            .where(Observation.org_id == user.org_id, Observation.observed_at < o_cut, Observation.status != "Archived")
        ),
        "audit_records_past_retention": db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.org_id == user.org_id, AuditLog.created_at < a_cut)
        ),
        "cutoffs": {"telemetry": t_cut.isoformat(), "observations": o_cut.isoformat(), "audit": a_cut.isoformat()},
        "note": "Observations are archived (status 'Archived'), not deleted. Audit records are reported but never "
        "purged automatically in this MVP.",
    }


@router.get("/settings/retention/preview")
def retention_preview(user: User = Depends(require("settings:manage")), db: Session = Depends(get_db)):
    return _retention_counts(db, user)


@router.post("/settings/retention/apply")
def retention_apply(request: Request, user: User = Depends(require("settings:manage")), db: Session = Depends(get_db)):
    c = _retention_counts(db, user)
    t_cut = datetime.fromisoformat(c["cutoffs"]["telemetry"])
    o_cut = datetime.fromisoformat(c["cutoffs"]["observations"])
    db.execute(
        delete(TelemetryReading).where(TelemetryReading.org_id == user.org_id, TelemetryReading.recorded_at < t_cut)
    )
    db.execute(
        update(Observation)
        .where(Observation.org_id == user.org_id, Observation.observed_at < o_cut, Observation.status != "Archived")
        .values(status="Archived")
    )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="retention.apply",
        entity_type="organization",
        entity_id=user.org_id,
        summary=f"Retention applied: {c['telemetry_to_delete']} telemetry rows deleted, "
        f"{c['observations_to_archive']} observations archived",
        changes=c,
        ip=client_ip(request),
    )
    db.commit()
    return {"applied": c}


# ----------------------------------------------------------------------------- feedback & meta


@router.post("/feedback", status_code=201)
def create_feedback(
    body: FeedbackCreate,
    request: Request,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    f = FeedbackItem(org_id=user.org_id, user_id=user.id, **body.model_dump())
    db.add(f)
    db.flush()
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="feedback.create",
        entity_type="feedback",
        entity_id=f.id,
        summary=f"Feedback ({f.category}) on {f.page}",
        ip=client_ip(request),
    )
    db.commit()
    return {"id": f.id, "status": f.status}


@router.get("/feedback")
def list_feedback(user: User = Depends(require("feedback:manage")), db: Session = Depends(get_db)):
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.org_id == user.org_id))}
    return [
        {
            "id": f.id,
            "page": f.page,
            "category": f.category,
            "message": f.message,
            "status": f.status,
            "user": users.get(f.user_id),
            "created_at": serial.iso(f.created_at),
        }
        for f in db.scalars(
            select(FeedbackItem).where(FeedbackItem.org_id == user.org_id).order_by(FeedbackItem.created_at.desc())
        )
    ]


@router.patch("/feedback/{feedback_id}")
def update_feedback(
    feedback_id: str,
    body: FeedbackUpdate,
    request: Request,
    user: User = Depends(require("feedback:manage")),
    db: Session = Depends(get_db),
):
    f = owned(db, FeedbackItem, feedback_id, user, "Feedback")
    f.status = body.status
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="feedback.update",
        entity_type="feedback",
        entity_id=f.id,
        summary=f"Feedback {f.id} → {f.status}",
        ip=client_ip(request),
    )
    db.commit()
    return {"id": f.id, "status": f.status}


@router.get("/meta/vocabulary", summary="Enumerations used across the API")
def vocabulary(user: User = Depends(require("dashboard:view"))):
    return {
        "source_types": SOURCE_TYPES,
        "observation_categories": OBSERVATION_CATEGORIES,
        "change_categories": CHANGE_CATEGORIES,
        "information_classes": INFORMATION_CLASSES,
        "event_statuses": EVENT_STATUSES,
        "finding_statuses": FINDING_STATUSES,
        "alert_statuses": ALERT_STATUSES,
        "mission_statuses": MISSION_STATUSES,
        "mission_objectives": MISSION_OBJECTIVES,
    }
