"""Procedural renderer for the fictional facility's synthetic aerial imagery.

The output is plainly synthetic (flat shapes + noise textures). It exists so the
image-comparison pipeline runs on real pixels with known, injected changes.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from app.seed.geography import AREAS, DOCK_PX, WORLD_H, WORLD_W, coast_x


@dataclass
class Variant:
    flood: bool = False
    smoke: bool = False
    vegetation_cleared: bool = False
    new_structure: bool = False
    debris_on_road: bool = False
    brightness: float = 1.0
    warmth: float = 0.0  # +ve = warmer (more red), -ve = cooler
    shift: tuple[int, int] = (0, 0)
    noise_seed: int = 0
    extra: dict = field(default_factory=dict)


def _smooth_noise(rng: np.random.Generator, h: int, w: int, scale: float) -> np.ndarray:
    small = rng.standard_normal((max(2, int(h / scale)), max(2, int(w / scale)))).astype(np.float32)
    big = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return big / (big.std() + 1e-6)


def _c(rgb):  # 0-1 floats -> 0-255 tuple for cv2 drawing
    return tuple(int(255 * v) for v in rgb)


def render(variant: Variant | None = None) -> np.ndarray:
    """Render the full world as an RGB uint8 array (H, W, 3)."""
    v = variant or Variant()
    rng = np.random.default_rng(1234)  # fixed: geography identical across variants
    h, w = WORLD_H, WORLD_W
    img = np.zeros((h, w, 3), np.float32)

    ys, xs = np.mgrid[0:h, 0:w]
    coast = np.array([coast_x(y) for y in range(h)], np.float32)[:, None]
    dist = xs - coast  # >0 land, <0 sea

    # land: scrub texture with vegetation patches
    n1, n2 = _smooth_noise(rng, h, w, 60), _smooth_noise(rng, h, w, 12)
    scrub = np.array([0.53, 0.51, 0.37], np.float32)
    green = np.array([0.27, 0.39, 0.21], np.float32)
    veg = np.clip((n1 - 0.2) * 0.9, 0, 1)[..., None]
    land = scrub * (1 - veg) + green * veg
    land = land * (1 + 0.05 * n2[..., None])
    img[:] = land

    # sea with depth gradient + wave texture
    depth = np.clip(-dist / 350.0, 0, 1)[..., None]
    sea = np.array([0.15, 0.38, 0.44], np.float32) * (1 - depth) + np.array([0.05, 0.17, 0.28], np.float32) * depth
    sea = sea * (1 + 0.04 * _smooth_noise(rng, h, w, 6)[..., None])
    img = np.where((dist < 0)[..., None], sea, img)
    beach = ((dist >= 0) & (dist < 34))[..., None]
    img = np.where(beach, np.array([0.77, 0.71, 0.56], np.float32) * (1 + 0.03 * n2[..., None]), img)

    canvas = (np.clip(img, 0, 1) * 255).astype(np.uint8)

    def poly(points, color, thickness=-1):
        pts = np.array(points, np.int32).reshape(-1, 1, 2)
        if thickness < 0:
            cv2.fillPoly(canvas, [pts], _c(color))
        else:
            cv2.polylines(canvas, [pts], False, _c(color), thickness, cv2.LINE_AA)

    def box(x0, y0, x1, y1, color, shadow=True):
        if shadow:
            cv2.rectangle(canvas, (x0 + 7, y0 + 7), (x1 + 7, y1 + 7), _c((0.22, 0.22, 0.2)), -1)
        cv2.rectangle(canvas, (x0, y0), (x1, y1), _c(color), -1)

    # seawall + service road along the coast
    wall = [(int(coast_x(y) + 38), y) for y in range(250, 1560, 10)]
    road = [(int(coast_x(y) + 72), y) for y in range(250, 1560, 10)]
    poly(road, (0.24, 0.24, 0.25), 18)
    poly(wall, (0.64, 0.64, 0.62), 11)

    # intake channel and pump house
    cx = int(coast_x(1110))
    cv2.rectangle(canvas, (cx - 10, 1080), (820, 1140), _c((0.66, 0.66, 0.63)), -1)
    cv2.rectangle(canvas, (cx - 10, 1088), (820, 1132), _c((0.12, 0.33, 0.40)), -1)
    box(820, 1050, 905, 1170, (0.58, 0.60, 0.63))

    # internal & access roads
    poly(
        [
            (2400, 1720),
            (2000, 1690),
            (1700, 1560),
            (1630, 1300),
            (1610, 1080),
            (1500, 1010),
            (1000, 1010),
            (int(coast_x(1010)) + 72, 1010),
        ],
        (0.23, 0.23, 0.24),
        20,
    )
    poly([(1000, 1010), (1000, 330), (1610, 330), (1610, 1080)], (0.25, 0.25, 0.26), 14)
    poly([(1610, 700), (2300, 700), (2300, 900)], (0.26, 0.26, 0.27), 12)

    # generation block
    box(1080, 380, 1380, 520, (0.47, 0.49, 0.53))
    for i in range(1090, 1380, 30):
        cv2.line(canvas, (i, 382), (i, 518), _c((0.42, 0.44, 0.48)), 2)
    box(1080, 545, 1235, 660, (0.55, 0.53, 0.50))
    for cxx in (1300, 1365):
        cv2.circle(canvas, (cxx + 8, 608), 28, _c((0.2, 0.2, 0.2)), -1)
        cv2.circle(canvas, (cxx, 600), 28, _c((0.72, 0.70, 0.68)), -1)
        cv2.circle(canvas, (cxx, 600), 14, _c((0.15, 0.15, 0.15)), -1)
    for cy in (420, 545):
        cv2.circle(canvas, (1488, cy + 8), 52, _c((0.22, 0.22, 0.2)), -1)
        cv2.circle(canvas, (1480, cy), 52, _c((0.86, 0.86, 0.84)), -1)
        cv2.circle(canvas, (1480, cy), 52, _c((0.6, 0.6, 0.6)), 2)
    box(1110, 720, 1240, 810, (0.80, 0.80, 0.78))
    cv2.rectangle(canvas, (1110, 830), (1240, 930), _c((0.30, 0.30, 0.31)), -1)  # parking
    for i in range(1115, 1240, 14):
        cv2.line(canvas, (i, 832), (i, 860), _c((0.85, 0.85, 0.8)), 1)
    for ty in (705, 755, 805):
        box(1275, ty, 1310, ty + 32, (0.40, 0.45, 0.40))
    # switchyard: gravel + gantry grid
    cv2.rectangle(canvas, (1360, 740), (1560, 940), _c((0.50, 0.48, 0.44)), -1)
    for gx in range(1370, 1560, 25):
        cv2.line(canvas, (gx, 745), (gx, 935), _c((0.68, 0.68, 0.66)), 2)
    for gy in range(750, 940, 38):
        cv2.line(canvas, (1365, gy), (1555, gy), _c((0.68, 0.68, 0.66)), 2)
    cv2.rectangle(canvas, (1355, 735), (1565, 945), _c((0.75, 0.75, 0.72)), 2)

    # helipad and drone dock
    cv2.circle(canvas, (1720, 420), 42, _c((0.62, 0.62, 0.60)), -1)
    cv2.circle(canvas, (1720, 420), 42, _c((0.95, 0.95, 0.92)), 3)
    cv2.putText(canvas, "H", (1705, 438), cv2.FONT_HERSHEY_SIMPLEX, 1.4, _c((0.95, 0.95, 0.92)), 4, cv2.LINE_AA)
    dx, dy = DOCK_PX
    cv2.rectangle(canvas, (dx - 18, dy - 18), (dx + 18, dy + 18), _c((0.70, 0.70, 0.68)), -1)
    cv2.circle(canvas, (dx, dy), 10, _c((0.95, 0.75, 0.2)), 2)

    # solar field: 12 rows (A-L) in two blocks, inverter stations between
    sx0, sx1 = 1700, 2280
    for r in range(12):
        y0 = 965 + r * 52
        for bx0, bx1 in ((sx0, 1980), (2040, sx1)):
            cv2.rectangle(canvas, (bx0 + 3, y0 + 4), (bx1 + 3, y0 + 34), _c((0.2, 0.2, 0.18)), -1)
            cv2.rectangle(canvas, (bx0, y0), (bx1, y0 + 30), _c((0.10, 0.15, 0.27)), -1)
            for px in range(bx0, bx1, 22):
                cv2.line(canvas, (px, y0), (px, y0 + 30), _c((0.22, 0.28, 0.40)), 1)
    for iy in (1060, 1380):
        box(1990, iy - 14, 2030, iy + 14, (0.78, 0.78, 0.76))
    cv2.rectangle(canvas, (1680, 940), (2300, 1630), _c((0.70, 0.70, 0.68)), 2)  # fence
    # vegetation buffer north of fence
    veg_strip = np.zeros(canvas.shape[:2], np.uint8)
    cv2.rectangle(veg_strip, (1680, 905), (2300, 936), 255, -1)
    vtex = (1 + 0.15 * _smooth_noise(rng, h, w, 4))[..., None]
    veg_col = (np.array([0.20, 0.36, 0.17], np.float32) * 255 * vtex).clip(0, 255).astype(np.uint8)
    canvas = np.where(veg_strip[..., None] > 0, veg_col, canvas)

    # --- injected changes -------------------------------------------------
    if v.vegetation_cleared:
        mask = np.zeros(canvas.shape[:2], np.uint8)
        cv2.rectangle(mask, (1840, 905), (2300, 936), 255, -1)
        soil = (np.array([0.60, 0.49, 0.36], np.float32) * 255 * vtex).clip(0, 255).astype(np.uint8)
        canvas = np.where(mask[..., None] > 0, soil, canvas)

    if v.new_structure:
        for i, (x0, y0) in enumerate([(1080, 862), (1080, 905), (1255, 862)]):
            cv2.rectangle(canvas, (x0 + 6, y0 + 6), (x0 + 66, y0 + 34), _c((0.2, 0.2, 0.2)), -1)
            cv2.rectangle(
                canvas, (x0, y0), (x0 + 60, y0 + 28), _c((0.93, 0.93, 0.90) if i < 2 else (0.85, 0.55, 0.15)), -1
            )
        cv2.line(canvas, (1270, 900), (1330, 850), _c((0.9, 0.75, 0.1)), 4)

    if v.debris_on_road:
        for x, y, r in [(2120, 1702, 9), (2135, 1696, 7), (2150, 1706, 8)]:
            cv2.circle(canvas, (x, y), r, _c((0.45, 0.35, 0.22)), -1)

    if v.flood:
        f = canvas.astype(np.float32)
        mask = np.zeros(canvas.shape[:2], np.float32)
        fx = int(coast_x(1260) + 80)
        cv2.ellipse(mask, (fx, 1260), (70, 140), 8, 0, 360, 1.0, -1)
        cv2.ellipse(mask, (fx + 40, 1330), (55, 40), 0, 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (31, 31), 0)
        ripple = 1 + 0.06 * _smooth_noise(rng, h, w, 5)
        water = np.stack([0.30 * ripple, 0.36 * ripple, 0.40 * ripple], -1) * 255  # muddy standing water
        f = f * (1 - mask[..., None]) + water * mask[..., None]
        canvas = f.clip(0, 255).astype(np.uint8)

    if v.smoke:
        f = canvas.astype(np.float32)
        plume = np.zeros(canvas.shape[:2], np.float32)
        for k in range(9):
            px, py = 2015 + k * 30, 1060 + k * 7
            cv2.circle(plume, (px, py), 22 + k * 6, 0.95 - k * 0.06, -1)
        plume = cv2.GaussianBlur(plume, (0, 0), 12)
        plume *= (1 + 0.2 * _smooth_noise(rng, h, w, 14)).clip(0.6, 1.4)
        plume = plume.clip(0, 0.88)
        smoke_col = np.array([0.72, 0.71, 0.70], np.float32) * 255
        f = f * (1 - plume[..., None]) + smoke_col * plume[..., None]
        canvas = f.clip(0, 255).astype(np.uint8)

    # --- acquisition effects (lighting, misregistration, sensor noise) ------
    f = canvas.astype(np.float32) * v.brightness
    if v.warmth:
        f[..., 0] *= 1 + v.warmth
        f[..., 2] *= 1 - v.warmth
    if v.noise_seed:
        nrng = np.random.default_rng(v.noise_seed)
        f += nrng.normal(0, 3.0, f.shape)
    canvas = f.clip(0, 255).astype(np.uint8)
    if v.shift != (0, 0):
        m = np.float32([[1, 0, v.shift[0]], [0, 1, v.shift[1]]])
        canvas = cv2.warpAffine(canvas, m, (w, h), borderMode=cv2.BORDER_REFLECT)
    return canvas


def crop(world: np.ndarray, area_id: str) -> np.ndarray:
    x0, y0, x1, y1 = AREAS[area_id]["crop"]
    return world[y0:y1, x0:x1].copy()


def encode(arr: np.ndarray, fmt: str = "PNG", quality: int = 88) -> bytes:
    buf = io.BytesIO()
    im = Image.fromarray(arr)
    if fmt == "JPEG":
        im.save(buf, "JPEG", quality=quality, optimize=True)
    else:
        im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def basemap(world: np.ndarray, width: int = 1600) -> bytes:
    h = int(world.shape[0] * width / world.shape[1])
    small = cv2.resize(world, (width, h), interpolation=cv2.INTER_AREA)
    return encode(small, "JPEG", 86)


_ = math  # keep import for clarity of geometry functions above
