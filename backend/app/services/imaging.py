"""Before/after image comparison (OpenCV).

Method ``opencv_lab_absdiff_v1``:
 1. Resize "after" to "before" dimensions if they differ.
 2. Estimate translation misregistration with ECC on downsampled grayscale and
    warp "after" onto "before" (records correlation; skipped if it fails).
 3. Radiometric normalisation: match per-channel mean/std of "after" to
    "before" in CIELAB (reduces global lighting differences).
 4. Per-pixel difference in Lab with lightness down-weighted (0.5) so shading
    changes count less than colour changes; Gaussian smoothing.
 5. Threshold (configurable), morphological open/close, connected components,
    drop regions below a minimum area.
 6. For each region compute a *change magnitude* (mean normalised Lab
    difference, 0-1). This is NOT a probability and NOT a confidence score —
    the method does not produce calibrated confidence, so ``confidence`` is
    left empty.
 7. Suggest a category with transparent colour/texture heuristics. Suggestions
    are hypotheses for analyst review, never conclusions.

Known false-positive sources (lighting, viewing angle, resolution, weather,
shadows, residual misalignment) are returned with every result.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

METHOD = "opencv_lab_absdiff_v1"

BASE_LIMITATIONS = [
    "Pixel differencing detects appearance change, not cause. Every region requires analyst review.",
    "Lighting, sun angle, shadows and haze produce false detections even after normalisation.",
    "Different viewing angles or altitudes cause parallax; tall structures will show spurious change.",
    "Resolution or compression differences between the two images create edge artefacts.",
    "Weather (rain on lens, fog, glare on water or PV panels) can hide or mimic change.",
    "Category labels come from simple colour/texture rules and are suggestions only.",
    "Change magnitude is a normalised pixel-difference measure, not a probability or confidence.",
]


@dataclass
class Region:
    x: int
    y: int
    w: int
    h: int
    area_px: int
    magnitude: float
    category: str
    rationale: str
    centroid: tuple[float, float]


def _decode(data: bytes) -> np.ndarray:
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ValueError("Unable to decode image")
    return arr  # BGR


def _align(before: np.ndarray, after: np.ndarray) -> tuple[np.ndarray, dict]:
    scale = 0.5
    g0 = cv2.cvtColor(cv2.resize(before, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g1 = cv2.cvtColor(cv2.resize(after, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g0 = cv2.GaussianBlur(g0, (5, 5), 0)
    g1 = cv2.GaussianBlur(g1, (5, 5), 0)
    warp = np.eye(2, 3, dtype=np.float32)
    try:
        cc, warp = cv2.findTransformECC(
            g0,
            g1,
            warp,
            cv2.MOTION_TRANSLATION,
            (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5),
            None,
            5,
        )
    except cv2.error as exc:
        return after, {"applied": False, "reason": f"ECC did not converge: {exc.msg if hasattr(exc, 'msg') else exc}"}
    warp[:, 2] /= scale
    dx, dy = float(warp[0, 2]), float(warp[1, 2])
    if abs(dx) > before.shape[1] * 0.1 or abs(dy) > before.shape[0] * 0.1:
        return after, {"applied": False, "reason": "Estimated shift implausibly large; images left unaligned"}
    aligned = cv2.warpAffine(
        after,
        warp,
        (before.shape[1], before.shape[0]),
        flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REFLECT,
    )
    return aligned, {
        "applied": True,
        "dx_px": round(dx, 2),
        "dy_px": round(dy, 2),
        "ecc_correlation": round(float(cc), 4),
    }


def _normalise(before_lab: np.ndarray, after_lab: np.ndarray) -> tuple[np.ndarray, dict]:
    out = after_lab.copy()
    info = {}
    for c, name in enumerate("Lab"):
        m0, s0 = before_lab[..., c].mean(), before_lab[..., c].std() + 1e-6
        m1, s1 = after_lab[..., c].mean(), after_lab[..., c].std() + 1e-6
        out[..., c] = (after_lab[..., c] - m1) * (s0 / s1) + m0
        info[name] = {"mean_shift": round(float(m0 - m1), 2), "std_ratio": round(float(s0 / s1), 3)}
    return out, info


def _classify(before_bgr: np.ndarray, after_bgr: np.ndarray, mask: np.ndarray) -> tuple[str, str]:
    hsv0 = cv2.cvtColor(before_bgr, cv2.COLOR_BGR2HSV)[mask]
    hsv1 = cv2.cvtColor(after_bgr, cv2.COLOR_BGR2HSV)[mask]
    b0, b1 = before_bgr[mask].astype(np.float32), after_bgr[mask].astype(np.float32)
    sat0, sat1 = hsv0[:, 1].mean(), hsv1[:, 1].mean()
    val0, val1 = hsv0[:, 2].mean(), hsv1[:, 2].mean()
    green = lambda h: ((h[:, 0] >= 35) & (h[:, 0] <= 85) & (h[:, 1] > 60)).mean()  # noqa: E731
    g0, g1 = green(hsv0), green(hsv1)
    blue_dom1 = (b1[:, 0] > b1[:, 2] + 8).mean()
    blue_dom0 = (b0[:, 0] > b0[:, 2] + 8).mean()
    fire1 = ((hsv1[:, 0] <= 18) & (hsv1[:, 1] > 150) & (hsv1[:, 2] > 170)).mean()
    gray0 = cv2.cvtColor(before_bgr, cv2.COLOR_BGR2GRAY)
    gray1 = cv2.cvtColor(after_bgr, cv2.COLOR_BGR2GRAY)
    e0 = (cv2.Canny(gray0, 60, 150) > 0)[mask].mean()
    e1 = (cv2.Canny(gray1, 60, 150) > 0)[mask].mean()

    if fire1 > 0.15:
        return "fire_smoke", f"{fire1:.0%} of region shows saturated orange/red high-brightness pixels"
    # share of the region outline that is a crisp edge: high for objects, low for smoke or haze
    m8 = mask.astype(np.uint8)
    outline = cv2.dilate(m8, np.ones((3, 3), np.uint8)) - cv2.erode(m8, np.ones((3, 3), np.uint8)) > 0
    crisp = (cv2.dilate(cv2.Canny(gray1, 60, 150), np.ones((9, 9), np.uint8)) > 0)[outline].mean()
    brighter_greyer = sat1 < sat0 * 0.75 and val1 > val0 + 10 and e1 < e0 + 0.01
    if brighter_greyer and sat1 < 70 and crisp > 0.8:
        return "construction_change", (
            f"Bright, plain surface with a sharp outline ({crisp:.0%} crisp edge) — consistent with a new object or roof"
        )
    if brighter_greyer and sat1 < 70:
        return "fire_smoke", (
            f"Region became brighter (+{val1 - val0:.0f}) and desaturated ({sat0:.0f}→{sat1:.0f}) with softened "
            "edges — consistent with smoke or haze (also consistent with cloud, dust or glare)"
        )
    if g0 - g1 > 0.25:
        return "vegetation_terrain", f"Green-vegetation pixel share fell from {g0:.0%} to {g1:.0%}"
    if blue_dom1 - blue_dom0 > 0.30 and e1 < e0 + 0.02:
        return "flooding", (
            f"Blue-dominant smooth surface increased from {blue_dom0:.0%} to {blue_dom1:.0%} of the region — "
            "consistent with standing water (also consistent with wet surfaces or shadow)"
        )
    if e1 - e0 > 0.04:
        return "construction_change", f"Edge density increased {e0:.1%}→{e1:.1%} — new rectilinear structure or objects"
    return "other", "Change does not match any rule; requires visual review"


def compare(
    before_bytes: bytes, after_bytes: bytes, *, diff_threshold: float = 28, min_region_px: int = 180, align: bool = True
) -> dict:
    before, after = _decode(before_bytes), _decode(after_bytes)
    notes: list[str] = []
    if before.shape[:2] != after.shape[:2]:
        notes.append(
            f"After image resized from {after.shape[1]}x{after.shape[0]} to {before.shape[1]}x{before.shape[0]}"
        )
        after = cv2.resize(after, (before.shape[1], before.shape[0]), interpolation=cv2.INTER_AREA)

    alignment = {"applied": False, "reason": "disabled"}
    if align:
        after, alignment = _align(before, after)

    lab0 = cv2.cvtColor(before, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab1 = cv2.cvtColor(after, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab1n, norm = _normalise(lab0, lab1)

    d = lab1n - lab0
    diff = np.sqrt((0.5 * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)
    diff = cv2.GaussianBlur(diff, (7, 7), 0)

    mask = (diff > diff_threshold).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    # ignore a thin border where alignment warps reflect pixels
    border = 6
    mask[:border, :] = 0
    mask[-border:, :] = 0
    mask[:, :border] = 0
    mask[:, -border:] = 0

    n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    after_norm_bgr = cv2.cvtColor(np.clip(lab1n, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    regions: list[Region] = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area < min_region_px:
            continue
        m = labels == i
        mag = float(np.clip(diff[m].mean() / 100.0, 0, 1))
        cat, why = _classify(before, after_norm_bgr, m)
        regions.append(Region(x, y, w, h, area, round(mag, 3), cat, why, (float(cents[i][0]), float(cents[i][1]))))
    regions.sort(key=lambda r: r.area_px, reverse=True)

    # visual outputs
    heat = cv2.applyColorMap(np.clip(diff * 2.2, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    overlay = after.copy()
    for idx, r in enumerate(regions, 1):
        cv2.rectangle(overlay, (r.x, r.y), (r.x + r.w, r.y + r.h), (255, 220, 0), 2)
        cv2.putText(overlay, str(idx), (r.x + 3, max(14, r.y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 220, 0), 2)

    changed_pct = float(mask.mean() * 100)
    limitations = list(BASE_LIMITATIONS)
    if not alignment.get("applied"):
        limitations.append(f"Images were not co-registered ({alignment.get('reason')}); misalignment inflates change.")
    elif abs(alignment.get("dx_px", 0)) + abs(alignment.get("dy_px", 0)) > 1:
        limitations.append(
            f"A {alignment['dx_px']:+.1f}/{alignment['dy_px']:+.1f} px shift was corrected; residual sub-pixel "
            "misalignment can still create thin edge detections."
        )
    if abs(norm["L"]["mean_shift"]) > 8:
        limitations.append(
            f"Large global brightness difference (ΔL mean {norm['L']['mean_shift']:+.1f}) was normalised; "
            "local lighting differences may remain."
        )

    ok, heat_png = cv2.imencode(".png", heat)
    ok2, overlay_png = cv2.imencode(".png", overlay)
    return {
        "method": METHOD,
        "params": {
            "diff_threshold": diff_threshold,
            "min_region_px": min_region_px,
            "align": align,
            "lightness_weight": 0.5,
            "blur_kernel": 7,
        },
        "width": before.shape[1],
        "height": before.shape[0],
        "stats": {
            "changed_pixel_pct": round(changed_pct, 3),
            "region_count": len(regions),
            "alignment": alignment,
            "normalisation": norm,
            "mean_difference": round(float(diff.mean()), 3),
            "notes": notes,
        },
        "limitations": limitations,
        "regions": [r.__dict__ for r in regions],
        "heatmap_png": heat_png.tobytes() if ok else None,
        "overlay_png": overlay_png.tobytes() if ok2 else None,
    }
