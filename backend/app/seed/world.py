"""Aerial imagery for the fictional demo facility.

``images/site.jpg`` is an AI-generated (Google Gemini) picture made from the site plan in
``geography.py``, so map areas and assets line up with it. ``images/site_changes.jpg`` is a
second generated picture that supplies the material for injected changes (water, smoke, soil,
site cabins). Only those patches are blended in, so the image-comparison pipeline runs on
realistic pixels with known changes and nothing else differs between two dates.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.seed.geography import AREAS, WORLD_H, WORLD_W, coast_x

IMAGES = Path(__file__).parent / "images"


@dataclass
class Variant:
    flood: bool = False
    smoke: bool = False
    vegetation_cleared: bool = False
    new_structure: bool = False
    brightness: float = 1.0
    warmth: float = 0.0  # +ve = warmer (more red), -ve = cooler
    shift: tuple[int, int] = (0, 0)
    noise_seed: int = 0
    extra: dict = field(default_factory=dict)


def _smooth_noise(rng: np.random.Generator, h: int, w: int, scale: float) -> np.ndarray:
    small = rng.standard_normal((max(2, int(h / scale)), max(2, int(w / scale)))).astype(np.float32)
    big = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return big / (big.std() + 1e-6)


@lru_cache(maxsize=2)
def _picture(name: str) -> np.ndarray:
    img = np.asarray(Image.open(IMAGES / name).convert("RGB"))
    if img.shape[:2] != (WORLD_H, WORLD_W):
        raise ValueError(f"{name} must be {WORLD_W}x{WORLD_H}")
    img.setflags(write=False)
    return img


def _blend(canvas: np.ndarray, patch: np.ndarray, mask: np.ndarray) -> np.ndarray:
    m = np.clip(mask, 0, 1)[..., None]
    return (canvas * (1 - m) + patch * m).clip(0, 255).astype(np.uint8)


def render(variant: Variant | None = None) -> np.ndarray:
    """Return the full site as an RGB uint8 array (H, W, 3) with the variant's changes."""
    v = variant or Variant()
    rng = np.random.default_rng(1234)
    h, w = WORLD_H, WORLD_W
    canvas = _picture("site.jpg").copy()
    changed = _picture("site_changes.jpg")
    smoke = np.zeros((h, w), np.float32)

    if v.new_structure:  # two white cabins in the car park, one orange container beside the admin block
        cabin = cv2.resize(changed[1144:1208, 1130:1232], (62, 40), interpolation=cv2.INTER_AREA)
        for x in (1131, 1199):
            canvas[934:974, x : x + 62] = cabin
        canvas[842:932, 1262:1290] = changed[1084:1174, 1296:1324]

    if v.flood:
        fx = int(coast_x(1260) + 80)
        mask = np.zeros((h, w), np.float32)
        cv2.ellipse(mask, (fx + 5, 1262), (62, 112), 4, 0, 360, 1.0, -1)
        cv2.ellipse(mask, (fx + 60, 1320), (70, 48), 0, 0, 360, 1.0, -1)
        # irregular shoreline
        edge = cv2.GaussianBlur(mask, (0, 0), 16) + 0.09 * _smooth_noise(rng, h, w, 22)
        mask = cv2.GaussianBlur((edge > 0.5).astype(np.float32), (0, 0), 2)
        mask[:, : fx - 30] = 0  # the seawall holds the water back
        # an open-water patch from the second picture, moved under the mask
        water = np.roll(changed, (0, -60), axis=(0, 1))
        is_water = (water[..., 2].astype(np.int16) - water[..., 0] > 0).astype(np.float32)
        is_water = cv2.GaussianBlur(is_water, (0, 0), 7)
        canvas = _blend(canvas, water, mask * np.clip((is_water - 0.5) * 4, 0, 1))

    if v.smoke:
        x0, y0, x1, y1 = 1990, 880, 2400, 1085
        area = np.zeros((h, w), np.float32)
        cv2.fillPoly(
            area, [np.array([(2000, 1078), (2000, 1040), (2060, 880), (2399, 880), (2399, 985)], np.int32)], 1.0
        )
        lighter = changed.astype(np.float32).mean(2) - canvas.astype(np.float32).mean(2)
        dense = cv2.GaussianBlur(np.clip(lighter / 45, 0, 1), (0, 0), 7)
        smoke[y0:y1, x0:x1] = (cv2.GaussianBlur(area, (0, 0), 6) * np.clip(dense * 1.6, 0, 1))[y0:y1, x0:x1]
        canvas = _blend(canvas, changed, smoke)

    if v.vegetation_cleared:
        strip = np.zeros((h, w), np.float32)
        cv2.rectangle(strip, (1840, 900), (2300, 938), 1.0, -1)
        strip = cv2.GaussianBlur(strip, (0, 0), 2)
        soil = canvas.copy()
        soil[896:942, 1836:2304] = changed[760:806, 1690:2158]
        canvas = _blend(canvas, soil, strip * (1 - 0.8 * smoke))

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
    return encode(small, "JPEG", 88)
