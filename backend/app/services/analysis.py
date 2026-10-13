"""Image comparison orchestration: run OpenCV diff, persist derived images and findings."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domain import CHANGE_CATEGORIES
from app.models import ChangeFinding, EvidenceAsset, ImageComparison, User
from app.services import imaging
from app.services.assets import store_image
from app.services.geo import pixel_to_latlon, point
from app.services.storage import get_storage


def run_comparison(
    db: Session,
    *,
    org_id: str,
    before: EvidenceAsset,
    after: EvidenceAsset,
    title: str,
    settings: dict,
    user: User | None,
    area_id: str | None = None,
    comparison_id: str | None = None,
) -> ImageComparison:
    cd = settings["change_detection"]
    cmp = ImageComparison(
        org_id=org_id,
        title=title,
        area_id=area_id or after.area_id or before.area_id,
        before_asset_id=before.id,
        after_asset_id=after.id,
        method=imaging.METHOD,
        created_by=user.id if user else None,
        status="pending",
    )
    if comparison_id:
        cmp.id = comparison_id
    db.add(cmp)
    db.flush()
    storage = get_storage()
    try:
        result = imaging.compare(
            storage.get(before.storage_key),
            storage.get(after.storage_key),
            diff_threshold=cd["diff_threshold"],
            min_region_px=cd["min_region_px"],
        )
    except Exception as exc:
        cmp.status, cmp.error = "failed", str(exc)[:500]
        return cmp

    synthetic = before.is_synthetic or after.is_synthetic
    heat = store_image(
        db,
        org_id=org_id,
        data=result["heatmap_png"],
        title=f"Difference heatmap — {title}",
        filename=f"{cmp.id}_heatmap.png",
        kind="derived",
        area_id=cmp.area_id,
        geo=after.geo,
        tags=["derived", "heatmap"],
        is_synthetic=synthetic,
        captured_at=after.captured_at,
    )
    over = store_image(
        db,
        org_id=org_id,
        data=result["overlay_png"],
        title=f"Detected regions — {title}",
        filename=f"{cmp.id}_overlay.png",
        kind="derived",
        area_id=cmp.area_id,
        geo=after.geo,
        tags=["derived", "overlay"],
        is_synthetic=synthetic,
        captured_at=after.captured_at,
    )
    cmp.heatmap_asset_id, cmp.overlay_asset_id = heat.id, over.id
    cmp.params, cmp.stats, cmp.limitations, cmp.status = (
        result["params"],
        result["stats"],
        result["limitations"],
        "completed",
    )
    cmp.stats["before_captured_at"] = before.captured_at.isoformat() if before.captured_at else None
    cmp.stats["after_captured_at"] = after.captured_at.isoformat() if after.captured_at else None

    gsd = (after.geo or {}).get("gsd_m")
    for i, r in enumerate(result["regions"], 1):
        loc = None
        if after.geo:
            cx, cy = r["centroid"]
            lat, lon = pixel_to_latlon(after.geo, result["width"], result["height"], cx, cy)
            loc = point(lat, lon)
        original = {**r, "region_index": i, "method": imaging.METHOD, "params": result["params"]}
        db.add(
            ChangeFinding(
                org_id=org_id,
                comparison_id=cmp.id,
                area_id=cmp.area_id,
                category=r["category"],
                title=f"Region {i}: possible {CHANGE_CATEGORIES.get(r['category'], r['category']).lower()}",
                origin="computed",
                method=imaging.METHOD,
                bbox={"x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]},
                location=loc,
                area_m2=round(r["area_px"] * gsd * gsd, 1) if gsd else None,
                change_magnitude=r["magnitude"],
                confidence=None,
                limitations=["Category is a colour/texture heuristic suggestion.", r["rationale"]],
                status="pending_review",
                original_result=original,
                created_by=user.id if user else None,
            )
        )
    return cmp


def annotation_location(after: EvidenceAsset, bbox: dict):
    if not after.geo or not after.width:
        return None
    lat, lon = pixel_to_latlon(
        after.geo, after.width, after.height, bbox["x"] + bbox["w"] / 2, bbox["y"] + bbox["h"] / 2
    )
    return point(lat, lon)
