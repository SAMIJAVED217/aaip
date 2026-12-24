"""Connecting real data: device sources, pushed readings and frames, CSV import."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, require
from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import DataSource, MonitoredArea, User
from app.schemas import ReadingBatch, SourceCreate
from app.services import audit, ingest
from app.services.assets import UploadRejected, store_image
from app.services.geo import latlon, point
from app.services.ratelimit import limiter

router = APIRouter(prefix="/api", tags=["real data intake"])
MAX_JSON_BYTES = 1024 * 1024
MAX_CSV_BYTES = 10 * 1024 * 1024


def device_source(
    source_id: str,
    request: Request,
    x_device_key: str = Header("", max_length=200),
    db: Session = Depends(get_db),
) -> DataSource:
    src = db.get(DataSource, source_id)
    if not ingest.key_matches(src, x_device_key):
        ok, retry = limiter.check(f"device-auth:{client_ip(request)}:{source_id}", 30, 60)
        if not ok:
            raise ApiError(429, "rate_limited", f"Too many failed attempts; retry in {retry:.0f} s")
        # same answer for an unknown source and a wrong key
        raise ApiError(401, "invalid_device_key", "Unknown source or invalid X-Device-Key")
    if src.config_status != "configured":
        raise ApiError(403, "source_disabled", "This source is disabled in AAIP")
    ok, retry = limiter.check(f"device:{src.id}", 120, 60)
    if not ok:
        raise ApiError(
            429,
            "rate_limited",
            "Limit is 120 requests per minute per source",
            headers={"Retry-After": str(int(retry) + 1)},
        )
    return src


def capped_body(limit: Callable[[], int]):
    """Read the raw body but stop at the limit, whatever Content-Length claims."""

    async def read(request: Request) -> bytes:
        cap, buf = limit(), bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) > cap:
                raise ApiError(413, "too_large", f"Body exceeds {cap // 1024} KB")
        return bytes(buf)

    return read


# ----------------------------------------------------------------------------- managing sources


@router.post("/sources", status_code=201, summary="Register a real device or feed; returns its key once")
def create_source(
    body: SourceCreate,
    request: Request,
    user: User = Depends(require("source:manage")),
    db: Session = Depends(get_db),
):
    if body.area_id:
        owned(db, MonitoredArea, body.area_id, user, "Area")
    src = DataSource(
        org_id=user.org_id,
        name=body.name,
        source_type=body.source_type,
        adapter=ingest.ADAPTER,
        config_status="configured",
        config={},
        expected_interval_s=body.expected_interval_s,
        reliability={"score": None, "basis": "Not yet assessed"},
        is_simulated=False,
        location=point(body.lat, body.lon) if body.lat is not None else None,
        area_id=body.area_id,
    )
    key = ingest.issue_key(src)
    db.add(src)
    db.flush()
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="source.create",
        entity_type="data_source",
        entity_id=src.id,
        summary=f"Registered real data source {src.name}",
        ip=client_ip(request),
    )
    db.commit()
    return {"source": serial.source(src, org_settings(db, user)), "device_key": key}


def _device(db: Session, source_id: str, user: User) -> DataSource:
    src = owned(db, DataSource, source_id, user, "Data source")
    if src.adapter != ingest.ADAPTER:
        raise ApiError(400, "not_a_device", "This source does not accept real device data")
    return src


@router.post("/sources/{source_id}/device-key", summary="Replace the device key; the old one stops working")
def rotate_key(
    source_id: str, request: Request, user: User = Depends(require("source:manage")), db: Session = Depends(get_db)
):
    src = _device(db, source_id, user)
    key = ingest.issue_key(src)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="source.rotate_key",
        entity_type="data_source",
        entity_id=src.id,
        summary=f"Replaced the device key for {src.name}",
        ip=client_ip(request),
    )
    db.commit()
    return {"device_key": key}


@router.post("/sources/{source_id}/import", summary="Import readings or a flight log from a CSV file")
def import_csv(
    source_id: str,
    request: Request,
    file: UploadFile = File(...),
    kind: str = Form(...),
    timezone: str = Form("UTC", max_length=60),
    callsign: str | None = Form(None, max_length=40),
    dry_run: bool = Form(True),
    skip_invalid: bool = Form(False),
    user: User = Depends(require("source:manage")),
    db: Session = Depends(get_db),
):
    src = _device(db, source_id, user)
    if src.config_status != "configured":
        raise ApiError(403, "source_disabled", "Enable this source before importing data")
    if kind not in ingest.SOURCE_KINDS.get(src.source_type, []):
        raise ApiError(422, "validation_error", f"'{kind[:40]}' data does not match this source's type")
    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ApiError(422, "validation_error", "Unknown time zone") from exc
    data = file.file.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        raise ApiError(413, "too_large", f"CSV exceeds {MAX_CSV_BYTES // 1024 // 1024} MB")
    now = datetime.now(UTC)
    try:
        rows, errors = ingest.parse_csv(data, src.source_type, kind, tz, now, callsign)
    except ingest.InvalidReading as exc:
        raise ApiError(422, "import_rejected", str(exc)) from exc
    times = [r["recorded_at"] for r in rows]
    result = {
        "dry_run": dry_run,
        "valid_rows": len(rows),
        "invalid_rows": len(errors),
        "errors": errors[:20],
        "first_recorded_at": serial.iso(min(times)) if times else None,
        "last_recorded_at": serial.iso(max(times)) if times else None,
        "sample": [{"recorded_at": serial.iso(r["recorded_at"]), "values": r["values"]} for r in rows[:3]],
    }
    if dry_run:
        return result
    if errors and not skip_invalid:
        raise ApiError(422, "import_rejected", f"{len(errors)} row(s) are invalid; nothing was imported", errors[:20])
    if not rows:
        raise ApiError(422, "import_rejected", "The file has no usable rows")
    result.update(ingest.store_readings(db, src, rows, now))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="source.import",
        entity_type="data_source",
        entity_id=src.id,
        summary=f"Imported {result['accepted']} reading(s) from {(file.filename or 'file')[:120]}",
        changes={"duplicates": result["duplicates"], "invalid_rows": len(errors)},
        ip=client_ip(request),
    )
    db.commit()
    return result


# ----------------------------------------------------------------------------- live camera view


@router.get("/sources/{source_id}/frame", response_class=Response, summary="Newest camera frame")
def latest_frame(source_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    frame = ingest.frame_bytes(owned(db, DataSource, source_id, user, "Data source"))
    if frame is None:
        raise ApiError(404, "no_frame", "No frame has been received from this source")
    data, info = frame
    return Response(data, media_type=info["content_type"], headers={"Cache-Control": "no-store"})


@router.post("/sources/{source_id}/frame/save", status_code=201, summary="Save the newest frame as evidence")
def save_frame(
    source_id: str, request: Request, user: User = Depends(require("imagery:upload")), db: Session = Depends(get_db)
):
    src = owned(db, DataSource, source_id, user, "Data source")
    frame = ingest.frame_bytes(src)
    if frame is None:
        raise ApiError(404, "no_frame", "No frame has been received from this source")
    data, info = frame
    a = store_image(
        db,
        org_id=user.org_id,
        data=data,
        title=f"{src.name} — camera frame",
        filename=ingest.frame_filename(src, info),
        captured_at=datetime.fromisoformat(info["captured_at"]),
        data_source_id=src.id,
        area_id=src.area_id,
        position=latlon(src.location),
        tags=["camera-frame"],
        uploaded_by=user.id,
    )
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="asset.save_frame",
        entity_type="asset",
        entity_id=a.id,
        summary=f"Saved a frame from {src.name} (sha256 {a.sha256[:12]}…)",
        ip=client_ip(request),
    )
    db.commit()
    return serial.asset(a)


# ----------------------------------------------------------------------------- device endpoints


@router.post("/ingest/{source_id}/readings", status_code=202, summary="Device: push up to 500 readings (X-Device-Key)")
def push_readings(
    src: DataSource = Depends(device_source),
    raw: bytes = Depends(capped_body(lambda: MAX_JSON_BYTES)),
    db: Session = Depends(get_db),
):
    try:
        batch = ReadingBatch.model_validate_json(raw)
    except ValidationError as exc:
        details = [
            {"field": ".".join(str(p) for p in e["loc"]) or "body", "message": e["msg"], "type": e["type"]}
            for e in exc.errors(include_url=False, include_input=False, include_context=False)[:20]
        ]
        raise ApiError(422, "validation_error", "Some fields are invalid", details) from exc
    now = datetime.now(UTC)
    rows, errors = [], []
    for i, r in enumerate(batch.readings):
        try:
            rows.append(ingest.clean(src.source_type, r.model_dump(), now))
        except ingest.InvalidReading as exc:
            errors.append({"index": i, "message": str(exc)})
    result = ingest.store_readings(db, src, rows, now)
    if errors:
        src.last_attempt_at, src.last_error = now, f"{len(errors)} reading(s) rejected: {errors[0]['message']}"[:500]
    db.commit()
    if not rows:
        raise ApiError(422, "readings_rejected", "No reading was accepted", errors[:20])
    return {**result, "rejected": len(errors), "errors": errors[:20]}


@router.post("/ingest/{source_id}/frame", status_code=202, summary="Device: push one camera frame as the raw body")
def push_frame(
    src: DataSource = Depends(device_source),
    data: bytes = Depends(capped_body(lambda: get_settings().max_upload_mb * 1024 * 1024)),
    x_captured_at: datetime | None = Header(None),
    db: Session = Depends(get_db),
):
    if src.source_type not in ingest.CAMERA_TYPES:
        raise ApiError(422, "validation_error", "This source is not a camera or drone")
    now = datetime.now(UTC)
    at = x_captured_at or now
    if at.tzinfo is None or at > now + ingest.MAX_FUTURE or at.year < 2000:
        raise ApiError(422, "validation_error", "X-Captured-At needs a UTC offset and a plausible time")
    try:
        result = ingest.store_frame(db, src, data, min(at.astimezone(UTC), now), now)
    except UploadRejected as exc:
        raise ApiError(422, "upload_rejected", str(exc)) from exc
    db.commit()
    return result
