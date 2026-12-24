"""Real data intake: device keys, reading validation, CSV import and camera frames.

Everything that arrives from outside goes through ``store_readings`` so pushed
readings and imported files share the same validation, duplicate handling and
freshness rules. Nothing here can send anything to a device or an aircraft.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import math
import secrets
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DataSource, TelemetryReading
from app.services.assets import EXT, UploadRejected, validate_image
from app.services.geo import point
from app.services.storage import get_storage, sha256

ADAPTER = "device_push"
KEY_FIELD = "device_key_sha256"  # "key" in the name keeps it out of API diagnostics
MAX_FUTURE = timedelta(minutes=5)
MAX_CSV_ROWS = 50_000
MAX_BATCH = 500
FRAME_LOG_EVERY_S = 30

# kind -> {field: (min, max)}; fields outside these ranges are sensor or unit errors
FIELDS: dict[str, dict[str, tuple[float, float]]] = {
    "weather": {
        "temp_c": (-90, 65),
        "rh_pct": (0, 100),
        "wind_mps": (0, 120),
        "wind_from_deg": (0, 360),
        "rain_mm": (0, 500),
        "rain_mm_h": (0, 500),
        "pressure_hpa": (300, 1100),
    },
    "tide": {"level_m": (-20, 30)},
    "soil": {"moisture_pct": (0, 100), "surface_temp_c": (-90, 100)},
    "drone_position": {
        "battery_pct": (0, 100),
        "alt_m": (-500, 20000),
        "speed_mps": (0, 350),
        "heading_deg": (0, 360),
    },
    "sensor": {},  # any numeric fields
}
REQUIRED = {"tide": "level_m", "soil": "moisture_pct"}
SOURCE_KINDS = {
    "weather": ["weather"],
    "environmental_sensor": ["sensor", "tide", "soil"],
    "drone_telemetry": ["drone_position"],
    "fixed_camera": [],
    "aerial_imagery": [],
}
CAMERA_TYPES = ("fixed_camera", "aerial_imagery", "drone_telemetry")

_TIME = ("recorded_at", "timestamp", "datetime", "date_time", "time")
_ALIASES = {
    "latitude": "lat",
    "lng": "lon",
    "long": "lon",
    "longitude": "lon",
    "altitude_m": "alt_m",
    "battery": "battery_pct",
    "heading": "heading_deg",
    "drone": "callsign",
    "temperature_c": "temp_c",
    "humidity_pct": "rh_pct",
    "water_level_m": "level_m",
    "soil_moisture_pct": "moisture_pct",
}


class InvalidReading(ValueError):
    pass


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ----------------------------------------------------------------------------- device keys


def issue_key(src: DataSource) -> str:
    """Create a key, replacing any earlier one. Only its hash is stored."""
    key = f"aaip_{secrets.token_urlsafe(32)}"
    src.config = {**(src.config or {}), KEY_FIELD: hashlib.sha256(key.encode()).hexdigest()}
    return key


def key_matches(src: DataSource | None, key: str) -> bool:
    stored = (src.config or {}).get(KEY_FIELD, "") if src and src.adapter == ADAPTER else ""
    given = hashlib.sha256(key.encode()).hexdigest()
    return hmac.compare_digest(stored or "-" * 64, given)


# ----------------------------------------------------------------------------- readings


def clean(source_type: str, item: dict, now: datetime) -> dict:
    """Validate one reading. Returns {kind, recorded_at, values, lat, lon} or raises InvalidReading."""
    allowed = SOURCE_KINDS.get(source_type, [])
    kind = item.get("kind") or (allowed[0] if allowed else None)
    if kind not in allowed:
        raise InvalidReading(
            f"kind '{str(kind)[:40]}' is not accepted for this source (use: {', '.join(allowed) or 'none'})"
        )
    at: datetime = item["recorded_at"]
    if at.tzinfo is None:
        raise InvalidReading("recorded_at needs a UTC offset, e.g. 2026-01-31T09:30:00Z")
    try:
        at = at.astimezone(UTC)
    except OverflowError as exc:
        raise InvalidReading("recorded_at is out of range") from exc
    if at > now + MAX_FUTURE:
        raise InvalidReading("recorded_at is in the future; check the device clock")
    if at.year < 2000:
        raise InvalidReading("recorded_at is before 2000; check the device clock")

    lat, lon = item.get("lat"), item.get("lon")
    if (lat is None) != (lon is None):
        raise InvalidReading("provide both lat and lon, or neither")
    if lat is not None and not (abs(lat) <= 90 and abs(lon) <= 180):
        raise InvalidReading("lat/lon is out of range")

    spec, values = FIELDS[kind], {}
    raw = item.get("values") or {}
    if len(raw) > 20:
        raise InvalidReading("at most 20 values per reading")
    for name, v in raw.items():
        if kind == "drone_position" and name in ("callsign", "state"):
            text = str(v).strip()
            # shown on the map, so restrict it to plain identifier characters
            if not text or len(text) > 40 or not all(c.isalnum() or c in " _-." for c in text):
                raise InvalidReading(f"{name} must be 1-40 letters, digits, spaces or _ - .")
            values[name] = text
            continue
        if spec and name not in spec:
            raise InvalidReading(f"unknown field '{name[:40]}' for {kind} (use: {', '.join(spec)})")
        if not name or len(name) > 40 or not all(c.isalnum() or c in "_-." for c in name):
            raise InvalidReading("field names must be 1-40 letters, digits or _ - .")
        if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
            raise InvalidReading(f"{name} must be a finite number")
        lo, hi = spec.get(name, (-1e12, 1e12))
        if not lo <= v <= hi:
            raise InvalidReading(f"{name}={v:g} is outside {lo:g} to {hi:g}")
        values[name] = v

    if kind == "drone_position":
        if lat is None or "callsign" not in values:
            raise InvalidReading("drone_position needs callsign, lat and lon")
        values.setdefault("state", "reported")
    elif not values:
        raise InvalidReading("no values supplied")
    need = REQUIRED.get(kind)
    if need and need not in values:
        raise InvalidReading(f"{kind} needs {need}")
    return {"kind": kind, "recorded_at": at, "values": values, "lat": lat, "lon": lon}


def store_readings(db: Session, src: DataSource, rows: list[dict], now: datetime) -> dict:
    """Insert cleaned rows, skipping ones already stored, and update source freshness."""
    if not rows:
        return {"accepted": 0, "duplicates": 0}
    # serialise writers per source so a retried batch cannot race its original
    db.execute(select(DataSource.id).where(DataSource.id == src.id).with_for_update())
    db.refresh(src)
    times = [r["recorded_at"] for r in rows]
    seen = {
        (kind, _aware(at), (values or {}).get("callsign"))
        for kind, at, values in db.execute(
            select(TelemetryReading.kind, TelemetryReading.recorded_at, TelemetryReading.values).where(
                TelemetryReading.data_source_id == src.id,
                TelemetryReading.recorded_at.between(min(times), max(times)),
            )
        )
    }
    fresh = []
    for r in rows:
        k = (r["kind"], r["recorded_at"], r["values"].get("callsign"))
        if k in seen:
            continue
        seen.add(k)
        fresh.append(
            TelemetryReading(
                org_id=src.org_id,
                data_source_id=src.id,
                kind=r["kind"],
                values=r["values"],
                recorded_at=r["recorded_at"],
                ingested_at=now,
                location=point(r["lat"], r["lon"]) if r["lat"] is not None else src.location,
                is_simulated=False,
            )
        )
    db.add_all(fresh)
    # Freshness follows when data was *recorded*, so importing an old file never looks live.
    mark_received(src, max(times), now)
    return {"accepted": len(fresh), "duplicates": len(rows) - len(fresh)}


def mark_received(src: DataSource, recorded_at: datetime, now: datetime) -> None:
    newest = min(recorded_at, now)
    if src.last_success_at is None or _aware(src.last_success_at) < newest:
        src.last_success_at = newest
    src.last_attempt_at, src.last_error = now, None


# ----------------------------------------------------------------------------- CSV files


def parse_csv(
    data: bytes, source_type: str, kind: str, tz: ZoneInfo, now: datetime, callsign: str | None = None
) -> tuple[list[dict], list[dict]]:
    """Return (valid rows, errors [{row, message}]). Row numbers match a spreadsheet (header = 1)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidReading("File is not UTF-8 text; export it as 'CSV UTF-8'") from exc
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows: list[dict] = []
    errors: list[dict] = []
    try:
        header = [h.strip().lower().replace(" ", "_") for h in next(reader, [])]
        header = [_ALIASES.get(h, h) for h in header]
        tcol = next((h for h in _TIME if h in header), None)
        if tcol is None:
            raise InvalidReading(f"No time column found. Name one of: {', '.join(_TIME)}")
        if len(set(header)) != len(header):
            raise InvalidReading("Two columns have the same name")
        for n, cells in enumerate(reader, 2):
            if not any(c.strip() for c in cells):
                continue
            if n > MAX_CSV_ROWS + 1:
                raise InvalidReading(f"File has more than {MAX_CSV_ROWS} rows; split it")
            try:
                rows.append(
                    _csv_row(dict(zip(header, cells, strict=False)), tcol, source_type, kind, tz, now, callsign)
                )
            except InvalidReading as exc:
                errors.append({"row": n, "message": str(exc)})
    except csv.Error as exc:
        raise InvalidReading(f"Could not read the CSV: {exc}") from exc
    return rows, errors


def _csv_row(cells, tcol, source_type, kind, tz, now, callsign) -> dict:
    raw = cells.pop(tcol, "").strip()
    try:
        at = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise InvalidReading(f"time '{raw[:40]}' is not ISO format, e.g. 2026-01-31 09:30:00") from exc
    if at.tzinfo is None:
        at = at.replace(tzinfo=tz)
    values: dict = {}
    for name, v in cells.items():
        v = (v or "").strip()
        if not name or not v:
            continue  # an empty cell means "not measured", never zero
        if name in ("callsign", "state"):
            values[name] = v
            continue
        try:
            values[name] = float(v)
        except ValueError as exc:
            raise InvalidReading(f"{name[:40]} '{v[:40]}' is not a number") from exc
    if kind == "drone_position" and callsign:
        values.setdefault("callsign", callsign)
    lat, lon = values.pop("lat", None), values.pop("lon", None)
    return clean(source_type, {"kind": kind, "recorded_at": at, "values": values, "lat": lat, "lon": lon}, now)


# ----------------------------------------------------------------------------- camera frames


def _frame_keys(src: DataSource) -> tuple[str, str]:
    base = f"{src.org_id}/live/{src.id}"
    return f"{base}.img", f"{base}.json"


def store_frame(db: Session, src: DataSource, data: bytes, captured_at: datetime, now: datetime) -> dict:
    """Keep only the newest frame, so a camera cannot fill the disk. Evidence is saved explicitly."""
    mime, w, h = validate_image(data)
    if mime == "image/tiff":
        raise UploadRejected("Send camera frames as JPEG, PNG or WebP")
    db.execute(select(DataSource.id).where(DataSource.id == src.id).with_for_update())
    db.refresh(src)
    current = frame_info(src)
    if current and datetime.fromisoformat(current["captured_at"]) >= captured_at:
        return {"stored": False, "reason": "A newer frame is already stored"}
    info = {
        "captured_at": captured_at.isoformat(),
        "received_at": now.isoformat(),
        "content_type": mime,
        "width": w,
        "height": h,
        "size_bytes": len(data),
        "sha256": sha256(data),
    }
    img, meta = _frame_keys(src)
    get_storage().put(img, data)
    get_storage().put(meta, json.dumps(info).encode())
    last = db.scalar(
        select(TelemetryReading.recorded_at)
        .where(TelemetryReading.data_source_id == src.id, TelemetryReading.kind == "camera_frame")
        .order_by(TelemetryReading.recorded_at.desc())
        .limit(1)
    )
    if last is None or (captured_at - _aware(last)).total_seconds() >= FRAME_LOG_EVERY_S:
        db.add(
            TelemetryReading(
                org_id=src.org_id,
                data_source_id=src.id,
                kind="camera_frame",
                values={"width": w, "height": h, "size_bytes": len(data), "sha256": info["sha256"]},
                recorded_at=captured_at,
                ingested_at=now,
                location=src.location,
                is_simulated=False,
            )
        )
    mark_received(src, captured_at, now)
    return {"stored": True, **info}


def frame_info(src: DataSource) -> dict | None:
    meta = _frame_keys(src)[1]
    if src.adapter != ADAPTER or not get_storage().exists(meta):
        return None
    return json.loads(get_storage().get(meta))


def frame_bytes(src: DataSource) -> tuple[bytes, dict] | None:
    info = frame_info(src)
    if info is None:
        return None
    return get_storage().get(_frame_keys(src)[0]), info


def frame_filename(src: DataSource, info: dict) -> str:
    return f"{src.id.lower()}-frame.{EXT[info['content_type']]}"
