"""Evidence-asset storage with upload validation."""

from __future__ import annotations

import io
from datetime import datetime

from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EvidenceAsset, new_id
from app.services.geo import point
from app.services.storage import get_storage, sha256

# MPO is a JPEG with extra embedded pictures; many drones and phones write it as .jpg
ALLOWED_FORMATS = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "MPO": "image/jpeg",
    "TIFF": "image/tiff",
    "WEBP": "image/webp",
}
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/tiff": "tif", "image/webp": "webp"}


class UploadRejected(ValueError):
    pass


def validate_image(data: bytes) -> tuple[str, int, int]:
    """Check size, magic bytes/format, decompression-bomb limits and integrity. Returns (mime, w, h)."""
    s = get_settings()
    if len(data) == 0:
        raise UploadRejected("File is empty")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise UploadRejected(f"File exceeds the {s.max_upload_mb} MB limit")
    Image.MAX_IMAGE_PIXELS = s.max_image_megapixels * 1_000_000
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            w, h = im.size
            im.verify()
    except Image.DecompressionBombError as exc:
        raise UploadRejected(f"Image exceeds {s.max_image_megapixels} megapixels") from exc
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise UploadRejected("File is not a valid PNG, JPEG, TIFF or WebP image") from exc
    if fmt not in ALLOWED_FORMATS:
        raise UploadRejected(f"Image format {fmt} is not allowed")
    return ALLOWED_FORMATS[fmt], w, h


def store_image(
    db: Session,
    *,
    org_id: str,
    data: bytes,
    title: str,
    filename: str,
    kind: str = "image",
    captured_at: datetime | None = None,
    data_source_id: str | None = None,
    area_id: str | None = None,
    geo: dict | None = None,
    position: dict | None = None,
    capture_meta: dict | None = None,
    tags: list[str] | None = None,
    is_synthetic: bool = False,
    uploaded_by: str | None = None,
    asset_id: str | None = None,
) -> EvidenceAsset:
    mime, w, h = validate_image(data)
    aid = asset_id or new_id("IMG")
    key = f"{org_id}/{aid}.{EXT[mime]}"
    get_storage().put(key, data)
    loc = None
    if geo:
        loc = point((geo["north"] + geo["south"]) / 2, (geo["east"] + geo["west"]) / 2)
    elif position:
        loc = point(position["lat"], position["lon"])
    asset = EvidenceAsset(
        id=aid,
        org_id=org_id,
        kind=kind,
        title=title[:200],
        filename=filename[:255],
        storage_key=key,
        content_type=mime,
        size_bytes=len(data),
        sha256=sha256(data),
        width=w,
        height=h,
        captured_at=captured_at,
        data_source_id=data_source_id,
        area_id=area_id,
        location=loc,
        geo=geo,
        capture_meta=capture_meta,
        tags=tags or [],
        is_synthetic=is_synthetic,
        uploaded_by=uploaded_by,
    )
    db.add(asset)
    return asset


def thumbnail(data: bytes, max_px: int = 360) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im.thumbnail((max_px, max_px))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=82)
        return out.getvalue()
