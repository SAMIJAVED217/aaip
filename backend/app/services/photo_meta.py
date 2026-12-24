"""Read capture metadata (GPS position, time, camera, drone attitude) from a photo.

Values come from the file itself: they are useful but editable, so callers record
that they were read from the file rather than measured by the platform. A capture
time without a UTC offset is reported as local time and never guessed.
"""

from __future__ import annotations

import io
import math
import re
from datetime import UTC, datetime

from PIL import Image

_GPS_IFD, _EXIF_IFD = 0x8825, 0x8769
_XMP_FIELDS = {
    "RelativeAltitude": "relative_altitude_m",
    "GimbalYawDegree": "gimbal_yaw_deg",
    "GimbalPitchDegree": "gimbal_pitch_deg",
    "FlightYawDegree": "flight_yaw_deg",
}


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return f if math.isfinite(f) else None


def _dms(v, ref, negative: str) -> float | None:
    try:
        parts = [_num(x) for x in v]
    except TypeError:
        return None
    if len(parts) != 3 or any(p is None for p in parts):
        return None
    deg = parts[0] + parts[1] / 60 + parts[2] / 3600
    return -deg if _text(ref).upper().startswith(negative) else deg


def _text(v) -> str:
    if isinstance(v, bytes):
        v = v.decode("ascii", "ignore")
    return str(v or "").replace("\x00", "").strip()[:120]


def _gps_time(gps) -> datetime | None:
    try:
        h, m, s = (float(x) for x in gps[7])
        d = datetime.strptime(_text(gps[29]), "%Y:%m:%d")
        return d.replace(hour=int(h), minute=int(m), second=int(s), tzinfo=UTC)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


def read(data: bytes) -> dict:
    """Return only the fields that are present and plausible; never raises for bad metadata."""
    out: dict = {}
    try:
        with Image.open(io.BytesIO(data)) as im:
            exif = im.getexif()
            gps, sub = exif.get_ifd(_GPS_IFD), exif.get_ifd(_EXIF_IFD)
            xmp = im.info.get("xmp") or b""
    except Exception:  # corrupt metadata must not block a valid image
        return out

    lat, lon = _dms(gps.get(2), gps.get(1), "S"), _dms(gps.get(4), gps.get(3), "W")
    # 0,0 is what many devices write when they have no GPS fix
    if lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180 and (lat, lon) != (0.0, 0.0):
        out["lat"], out["lon"] = round(lat, 7), round(lon, 7)
        alt = _num(gps.get(6))
        if alt is not None:
            below = gps.get(5) in (1, b"\x01")
            out["altitude_m"] = round(-alt if below else alt, 2)

    local = _text(sub.get(0x9003))
    offset = _text(sub.get(0x9011))
    captured = _gps_time(gps)
    if local:
        out["local_time"] = local
        if re.fullmatch(r"[+-]\d\d:\d\d", offset):
            try:
                captured = datetime.strptime(local + offset, "%Y:%m:%d %H:%M:%S%z")
            except ValueError:
                pass
    if captured:
        out["captured_at"] = captured.astimezone(UTC).isoformat()

    for tag, key in ((271, "camera_make"), (272, "camera_model")):
        if _text(exif.get(tag)):
            out[key] = _text(exif.get(tag))

    text = xmp.decode("utf-8", "ignore") if isinstance(xmp, bytes) else str(xmp)
    for name, key in _XMP_FIELDS.items():
        m = re.search(rf'drone-dji:{name}(?:="|>)([+-]?\d+(?:\.\d+)?)', text)
        if m:
            out[key] = float(m.group(1))
    return out
