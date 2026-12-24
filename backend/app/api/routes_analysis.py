"""Aerial data centre, image comparison, change findings and risk forecasts."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, picture_response, require
from app.db import get_db
from app.domain import CHANGE_CATEGORIES
from app.errors import ApiError
from app.models import (
    AnalystReview,
    ChangeFinding,
    DataSource,
    EvidenceAsset,
    ImageComparison,
    MonitoredArea,
    Observation,
    RiskForecast,
    User,
)
from app.schemas import AnnotationCreate, ComparisonCreate, FindingReview, ForecastReview, ForecastRun
from app.services import alerts as alert_rules
from app.services import analysis, audit, forecasting, photo_meta
from app.services.assets import UploadRejected, store_image, thumbnail
from app.services.geo import point
from app.services.ratelimit import limiter
from app.services.storage import get_storage

router = APIRouter(prefix="/api", tags=["imagery & analysis"])


# ----------------------------------------------------------------------------- assets


@router.get("/assets")
def list_assets(
    area_id: str | None = None,
    kind: str | None = None,
    include_derived: bool = False,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    q = select(EvidenceAsset).where(EvidenceAsset.org_id == user.org_id)
    if area_id:
        q = q.where(EvidenceAsset.area_id == area_id)
    if kind:
        q = q.where(EvidenceAsset.kind == kind)
    elif not include_derived:
        q = q.where(EvidenceAsset.kind != "derived")
    return [serial.asset(a) for a in db.scalars(q.order_by(EvidenceAsset.captured_at.desc().nullslast()))]


@router.get("/assets/{asset_id}")
def get_asset(asset_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    a = owned(db, EvidenceAsset, asset_id, user, "Asset")
    used_in = db.scalars(
        select(ImageComparison).where(
            (ImageComparison.before_asset_id == a.id) | (ImageComparison.after_asset_id == a.id)
        )
    ).all()
    obs = db.scalars(select(Observation).where(Observation.assets.any(EvidenceAsset.id == a.id))).all()
    src = db.get(DataSource, a.data_source_id) if a.data_source_id else None
    return {
        **serial.asset(a),
        "source_name": src.name if src else None,
        "comparisons": [{"id": c.id, "title": c.title} for c in used_in],
        "observations": [{"id": o.id, "title": o.title} for o in obs],
    }


@router.get("/assets/{asset_id}/file", response_class=Response)
def asset_file(
    asset_id: str, request: Request, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)
):
    a = owned(db, EvidenceAsset, asset_id, user, "Asset")
    return picture_response(request, a.sha256, lambda: get_storage().get(a.storage_key), a.content_type)


@router.get("/assets/{asset_id}/thumb", response_class=Response)
def asset_thumb(
    asset_id: str, request: Request, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)
):
    a = owned(db, EvidenceAsset, asset_id, user, "Asset")
    return picture_response(
        request, f"thumb-{a.sha256}", lambda: thumbnail(get_storage().get(a.storage_key)), "image/jpeg"
    )


@router.post(
    "/assets", status_code=201, summary="Upload an aerial image (PNG/JPEG/TIFF/WebP; size & pixel limits enforced)"
)
async def upload_asset(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=3, max_length=200),
    area_id: str | None = Form(None),
    data_source_id: str | None = Form(None),
    captured_at: datetime | None = Form(None),
    north: float | None = Form(None),
    south: float | None = Form(None),
    east: float | None = Form(None),
    west: float | None = Form(None),
    user: User = Depends(require("imagery:upload")),
    db: Session = Depends(get_db),
):
    ok, retry = limiter.check(f"upload:{user.id}", 60, 60)
    if not ok:
        raise ApiError(429, "rate_limited", f"Upload rate limit reached; retry in {retry:.0f} s")
    if area_id:
        owned(db, MonitoredArea, area_id, user, "Area")
    if data_source_id:
        owned(db, DataSource, data_source_id, user, "Data source")
    geo = None
    bounds = [north, south, east, west]
    if any(v is not None for v in bounds):
        if not all(v is not None for v in bounds) or not (north > south and east > west):
            raise ApiError(422, "validation_error", "Provide all four bounds with north > south and east > west")
        geo = {"north": north, "south": south, "east": east, "west": west}
    data = await file.read()
    meta = photo_meta.read(data)
    position = {"lat": meta["lat"], "lon": meta["lon"]} if "lat" in meta and not geo else None
    from_file = []
    if captured_at is None and "captured_at" in meta:
        captured_at = datetime.fromisoformat(meta["captured_at"])
        from_file.append("captured_at")
    if position:
        from_file.append("location")
        if not area_id:
            area_id = db.scalar(
                select(MonitoredArea.id)
                .where(
                    MonitoredArea.org_id == user.org_id,
                    MonitoredArea.kind == "monitored",
                    func.ST_Covers(MonitoredArea.boundary, point(**position)),
                )
                .order_by(MonitoredArea.id)
                .limit(1)
            )
            if area_id:
                from_file.append("area_id")
    try:
        a = store_image(
            db,
            org_id=user.org_id,
            data=data,
            title=title,
            filename=file.filename or "upload",
            captured_at=captured_at,
            data_source_id=data_source_id,
            area_id=area_id,
            geo=geo,
            position=position,
            capture_meta={**meta, "used_from_file": from_file} if meta else None,
            tags=["uploaded"],
            is_synthetic=False,
            uploaded_by=user.id,
        )
    except UploadRejected as exc:
        raise ApiError(422, "upload_rejected", str(exc)) from exc
    if geo and a.width:
        from app.services.geo import haversine_m

        a.geo["gsd_m"] = round(haversine_m(north, west, north, east) / a.width, 4)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="asset.upload",
        entity_type="asset",
        entity_id=a.id,
        summary=f"Uploaded {a.filename} ({a.size_bytes} bytes, sha256 {a.sha256[:12]}…)",
        ip=client_ip(request),
    )
    db.commit()
    return serial.asset(a)


# ----------------------------------------------------------------------------- comparisons & findings


@router.get("/comparisons")
def list_comparisons(
    area_id: str | None = None, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)
):
    q = select(ImageComparison).where(ImageComparison.org_id == user.org_id)
    if area_id:
        q = q.where(ImageComparison.area_id == area_id)
    counts = dict(
        db.execute(
            select(ChangeFinding.comparison_id, func.count())
            .where(ChangeFinding.org_id == user.org_id)
            .group_by(ChangeFinding.comparison_id)
        ).all()
    )
    pending = dict(
        db.execute(
            select(ChangeFinding.comparison_id, func.count())
            .where(ChangeFinding.org_id == user.org_id, ChangeFinding.status == "pending_review")
            .group_by(ChangeFinding.comparison_id)
        ).all()
    )
    return [
        {**serial.comparison(c), "finding_count": counts.get(c.id, 0), "pending_count": pending.get(c.id, 0)}
        for c in db.scalars(q.order_by(ImageComparison.created_at.desc()))
    ]


@router.get("/comparisons/{cmp_id}")
def get_comparison(cmp_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    c = owned(db, ImageComparison, cmp_id, user, "Comparison")
    findings = db.scalars(
        select(ChangeFinding)
        .where(ChangeFinding.comparison_id == c.id)
        .order_by(ChangeFinding.origin, ChangeFinding.created_at)
    ).all()
    assets = {
        a.id: serial.asset(a)
        for a in db.scalars(
            select(EvidenceAsset).where(
                EvidenceAsset.id.in_(
                    [x for x in (c.before_asset_id, c.after_asset_id, c.heatmap_asset_id, c.overlay_asset_id) if x]
                )
            )
        )
    }
    return {
        **serial.comparison(c),
        "before": assets.get(c.before_asset_id),
        "after": assets.get(c.after_asset_id),
        "heatmap": assets.get(c.heatmap_asset_id),
        "overlay": assets.get(c.overlay_asset_id),
        "findings": [{**serial.finding(f), "reviews": _reviews(db, f.id)} for f in findings],
        "categories": CHANGE_CATEGORIES,
    }


def _reviews(db: Session, finding_id: str) -> list[dict]:
    rows = db.execute(
        select(AnalystReview, User)
        .join(User, User.id == AnalystReview.reviewer_id)
        .where(AnalystReview.target_type == "finding", AnalystReview.target_id == finding_id)
        .order_by(AnalystReview.created_at)
    ).all()
    return [
        {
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


@router.post("/comparisons", status_code=201, summary="Run OpenCV change detection between two images")
def create_comparison(
    body: ComparisonCreate,
    request: Request,
    user: User = Depends(require("analysis:run")),
    db: Session = Depends(get_db),
):
    before = owned(db, EvidenceAsset, body.before_asset_id, user, "Asset")
    after = owned(db, EvidenceAsset, body.after_asset_id, user, "Asset")
    if before.kind == "derived" or after.kind == "derived":
        raise ApiError(422, "validation_error", "Compare source imagery, not derived heatmaps/overlays")
    if before.captured_at and after.captured_at and before.captured_at > after.captured_at:
        before, after = after, before
    title = body.title or f"{before.title} → {after.title}"
    c = analysis.run_comparison(
        db,
        org_id=user.org_id,
        before=before,
        after=after,
        title=title[:200],
        settings=org_settings(db, user),
        user=user,
    )
    db.flush()
    alert_rules.evaluate(db, user.org_id, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="comparison.create",
        entity_type="comparison",
        entity_id=c.id,
        summary=f"Ran comparison {c.id} ({c.status})",
        changes={"stats": c.stats},
        ip=client_ip(request),
    )
    db.commit()
    if c.status == "failed":
        raise ApiError(422, "comparison_failed", c.error or "Comparison failed")
    return get_comparison(c.id, user, db)


@router.post("/comparisons/{cmp_id}/annotations", status_code=201, summary="Add an analyst-drawn region (not computed)")
def annotate(
    cmp_id: str,
    body: AnnotationCreate,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    c = owned(db, ImageComparison, cmp_id, user, "Comparison")
    after = db.get(EvidenceAsset, c.after_asset_id)
    bb = body.bbox.model_dump()
    if after.width and (bb["x"] + bb["w"] > after.width or bb["y"] + bb["h"] > after.height):
        raise ApiError(422, "validation_error", "Annotation box lies outside the image")
    f = ChangeFinding(
        org_id=user.org_id,
        comparison_id=c.id,
        area_id=c.area_id,
        category=body.category,
        title=body.title,
        origin="analyst_annotation",
        method="manual_annotation",
        bbox=bb,
        location=analysis.annotation_location(after, bb),
        status="pending_review",
        created_by=user.id,
        limitations=["Analyst-drawn region; not computed by the change-detection method."]
        + ([body.note] if body.note else []),
        original_result={"origin": "analyst_annotation", "bbox": bb, "category": body.category, "note": body.note},
    )
    db.add(f)
    db.flush()
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="finding.annotate",
        entity_type="finding",
        entity_id=f.id,
        summary=f"Added analyst annotation on {c.id}",
        ip=client_ip(request),
    )
    db.commit()
    return serial.finding(f)


@router.get("/findings")
def list_findings(
    status: list[str] | None = Query(None),
    area_id: str | None = None,
    comparison_id: str | None = None,
    origin: str | None = None,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    q = select(ChangeFinding).where(ChangeFinding.org_id == user.org_id)
    if status:
        q = q.where(ChangeFinding.status.in_(status))
    if area_id:
        q = q.where(ChangeFinding.area_id == area_id)
    if comparison_id:
        q = q.where(ChangeFinding.comparison_id == comparison_id)
    if origin:
        q = q.where(ChangeFinding.origin == origin)
    return [serial.finding(f) for f in db.scalars(q.order_by(ChangeFinding.created_at.desc()))]


@router.post("/findings/{finding_id}/review", summary="Accept / reject / recategorise a finding (original kept)")
def review_finding(
    finding_id: str,
    body: FindingReview,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    f = owned(db, ChangeFinding, finding_id, user, "Finding")
    for eid in body.linked_evidence:
        if not (db.get(Observation, eid) or db.get(EvidenceAsset, eid)):
            raise ApiError(422, "validation_error", f"Linked evidence '{eid}' not found")
    before_status, before_cat = f.status, f.category
    status_map = {"accept": "accepted", "reject": "rejected", "needs_more_evidence": "needs_more_evidence"}
    if body.decision in status_map:
        f.status = status_map[body.decision]
    if body.decision == "recategorize":
        f.category = body.category
    if body.linked_evidence:
        f.linked_evidence = sorted(set(f.linked_evidence) | set(body.linked_evidence))
    created_obs = None
    if body.decision == "accept" and body.create_observation and not f.observation_id and f.location is not None:
        c = db.get(ImageComparison, f.comparison_id) if f.comparison_id else None
        after = db.get(EvidenceAsset, c.after_asset_id) if c else None
        o = Observation(
            org_id=user.org_id,
            data_source_id=after.data_source_id
            if after and after.data_source_id
            else db.scalars(
                select(DataSource.id).where(
                    DataSource.org_id == user.org_id, DataSource.source_type == "aerial_imagery"
                )
            ).first(),
            area_id=f.area_id,
            category=f.category if f.category != "other" else "other",
            title=f"Analyst-accepted change: {CHANGE_CATEGORIES.get(f.category, f.category)}",
            description=f"From finding {f.id} on {f.comparison_id}. Reason: {body.reason}",
            location=f.location,
            observed_at=after.captured_at if after and after.captured_at else datetime.now(UTC),
            information_class="model_interpretation",
            status="Verified",
            is_simulated=bool(after and after.is_synthetic),
            created_by=user.id,
        )
        if after:
            o.assets = [after]
        db.add(o)
        db.flush()
        f.observation_id = o.id
        created_obs = o.id
    db.add(
        AnalystReview(
            org_id=user.org_id,
            target_type="finding",
            target_id=f.id,
            reviewer_id=user.id,
            decision=body.decision,
            from_status=before_status,
            to_status=f.status,
            from_category=before_cat if body.decision == "recategorize" else None,
            to_category=f.category if body.decision == "recategorize" else None,
            reason=body.reason,
            linked_evidence=body.linked_evidence,
        )
    )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"finding.{body.decision}",
        entity_type="finding",
        entity_id=f.id,
        summary=f"{body.decision} {f.id}: {before_status} → {f.status}"
        + (f"; category {before_cat} → {f.category}" if before_cat != f.category else ""),
        changes={"reason": body.reason, "created_observation": created_obs},
        ip=client_ip(request),
    )
    db.commit()
    return {**serial.finding(f), "reviews": _reviews(db, f.id), "created_observation_id": created_obs}


# ----------------------------------------------------------------------------- forecasts


@router.get("/forecasts/rules", summary="Documented rule sets behind every indicator")
def forecast_rules(user: User = Depends(require("dashboard:view"))):
    return {
        k: {
            "version": v["version"],
            "title": v["title"],
            "horizon_hours": v["horizon_hours"],
            "inputs": [
                {
                    "key": i.key,
                    "label": i.label,
                    "unit": i.unit,
                    "weight": i.weight,
                    "rule": i.rule,
                    "subject_to_staleness": i.dynamic,
                }
                for i in v["inputs"]
            ],
        }
        for k, v in forecasting.RULESETS.items()
    } | {"band_method": forecasting.BAND_METHOD, "limitations": forecasting.COMMON_LIMITATIONS}


@router.get("/forecasts")
def list_forecasts(
    area_id: str | None = None,
    risk_type: str | None = None,
    latest: bool = True,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    q = select(RiskForecast).where(RiskForecast.org_id == user.org_id)
    if area_id:
        q = q.where(RiskForecast.area_id == area_id)
    if risk_type:
        q = q.where(RiskForecast.risk_type == risk_type)
    rows = db.scalars(q.order_by(RiskForecast.generated_at.desc()).limit(500)).all()
    if latest:
        seen, out = set(), []
        for f in rows:
            if (f.area_id, f.risk_type) not in seen:
                seen.add((f.area_id, f.risk_type))
                out.append(f)
        rows = out
    history = {}
    for f in db.scalars(
        select(RiskForecast).where(RiskForecast.org_id == user.org_id).order_by(RiskForecast.generated_at).limit(2000)
    ):
        history.setdefault(f"{f.area_id}:{f.risk_type}", []).append(
            {"at": serial.iso(f.generated_at), "score": f.score, "band_low": f.band_low, "band_high": f.band_high}
        )
    return [{**serial.forecast(f), "history": history.get(f"{f.area_id}:{f.risk_type}", [])[-48:]} for f in rows]


@router.get("/forecasts/{forecast_id}")
def get_forecast(forecast_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    return serial.forecast(owned(db, RiskForecast, forecast_id, user, "Forecast"))


@router.post("/forecasts/run", status_code=201)
def run_forecast(
    body: ForecastRun, request: Request, user: User = Depends(require("analysis:run")), db: Session = Depends(get_db)
):
    area = owned(db, MonitoredArea, body.area_id, user, "Area")
    settings = org_settings(db, user)
    fc = forecasting.run_forecast(db, user.org_id, area, body.risk_type, settings)
    db.flush()
    alert_rules.evaluate(db, user.org_id, settings)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="forecast.run",
        entity_type="forecast",
        entity_id=fc.id,
        summary=f"Ran {body.risk_type} indicator for {area.name}: {fc.score:.0f} ({fc.category})",
        ip=client_ip(request),
    )
    db.commit()
    return serial.forecast(fc)


@router.post("/forecasts/{forecast_id}/review")
def review_forecast(
    forecast_id: str,
    body: ForecastReview,
    request: Request,
    user: User = Depends(require("observation:review")),
    db: Session = Depends(get_db),
):
    fc = owned(db, RiskForecast, forecast_id, user, "Forecast")
    before = fc.review_status
    fc.review_status = "reviewed"
    db.add(
        AnalystReview(
            org_id=user.org_id,
            target_type="forecast",
            target_id=fc.id,
            reviewer_id=user.id,
            decision="reviewed",
            from_status=before,
            to_status="reviewed",
            reason=body.note,
        )
    )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="forecast.review",
        entity_type="forecast",
        entity_id=fc.id,
        summary=f"Reviewed forecast {fc.id}",
        changes={"note": body.note},
        ip=client_ip(request),
    )
    db.commit()
    return serial.forecast(fc)


_ = UTC
