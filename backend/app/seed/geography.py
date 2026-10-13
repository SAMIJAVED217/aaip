"""Fictional geography for the demo scenario.

"Calder Point Coastal Power & Utilities Station" does not exist. It is placed
at 30.0°N 140.0°W — open ocean in the North Pacific, far from any coastline —
so that no real place, operator or facility is depicted. All features are
defined in pixel space of a synthetic 2400 x 1800 raster and converted to
WGS84 with a linear north-up mapping.
"""

from __future__ import annotations

import math

WORLD_W, WORLD_H = 2400, 1800
GSD_M = 0.6667  # metres per pixel
CENTER_LAT, CENTER_LON = 30.0, -140.0

_LAT_SPAN = WORLD_H * GSD_M / 110_852.0
_LON_SPAN = WORLD_W * GSD_M / (111_320.0 * math.cos(math.radians(CENTER_LAT)))

BOUNDS = {
    "north": CENTER_LAT + _LAT_SPAN / 2,
    "south": CENTER_LAT - _LAT_SPAN / 2,
    "west": CENTER_LON - _LON_SPAN / 2,
    "east": CENTER_LON + _LON_SPAN / 2,
}


def px_to_latlon(x: float, y: float) -> tuple[float, float]:
    lat = BOUNDS["north"] - (y / WORLD_H) * (BOUNDS["north"] - BOUNDS["south"])
    lon = BOUNDS["west"] + (x / WORLD_W) * (BOUNDS["east"] - BOUNDS["west"])
    return lat, lon


def px_poly_to_lonlat(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for x, y in points:
        lat, lon = px_to_latlon(x, y)
        out.append((lon, lat))
    if out[0] != out[-1]:
        out.append(out[0])
    return out


def crop_geo(x0: int, y0: int, x1: int, y1: int) -> dict:
    north, west = px_to_latlon(x0, y0)
    south, east = px_to_latlon(x1, y1)
    return {"north": north, "south": south, "west": west, "east": east, "gsd_m": GSD_M}


def coast_x(y: float) -> float:
    return 430 + 60 * math.sin(y / 260.0) + 25 * math.sin(y / 90.0)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def circle_poly(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


# ---------------------------------------------------------------- areas (pixel space)

AREAS = {
    "AREA-GEN": {
        "name": "Area 1 — Generation Block & Switchyard",
        "description": "Turbine hall, boiler house, fuel tanks, transformers and the HV switchyard.",
        "polygon": rect(1040, 340, 1600, 980),
        "crop": (1040, 340, 1600, 980),
        "schedule_h": 24,
        "launch": (1620, 1040),
        "sectors": [
            ("S1", "Turbine hall & boiler", rect(1040, 340, 1320, 660)),
            ("S2", "Fuel tanks", rect(1320, 340, 1600, 660)),
            ("S3", "Admin & transformers", rect(1040, 660, 1320, 980)),
            ("S4", "Switchyard perimeter", rect(1320, 660, 1600, 980)),
        ],
        "assets": [
            ("AST-TH", "Turbine hall", "building", 1230, 450),
            ("AST-FT1", "Fuel tank FT-1", "tank", 1480, 420),
            ("AST-FT2", "Fuel tank FT-2", "tank", 1480, 545),
            ("AST-T1", "Transformer T-1", "transformer", 1290, 720),
            ("AST-T2", "Transformer T-2", "transformer", 1290, 770),
            ("AST-T3", "Transformer T-3", "transformer", 1290, 820),
            ("AST-SWY", "HV switchyard", "switchyard", 1460, 840),
        ],
    },
    "AREA-COAST": {
        "name": "Area 2 — Coastal Intake & Seawall",
        "description": "Seawall segments S-1 to S-4, cooling-water intake channel, pump house and service road.",
        "polygon": rect(380, 300, 960, 1500),
        "crop": (380, 700, 960, 1500),
        "schedule_h": 12,
        "launch": (1000, 1180),
        "sectors": [
            ("S1", "North seawall (S-1/S-2)", rect(380, 300, 960, 700)),
            ("S2", "Intake channel & pump house", rect(380, 700, 960, 1180)),
            ("S3", "South seawall (S-3/S-4)", rect(380, 1180, 960, 1500)),
        ],
        "assets": [
            ("AST-S1", "Seawall segment S-1", "seawall", None, 380),
            ("AST-S2", "Seawall segment S-2", "seawall", None, 620),
            ("AST-S3", "Seawall segment S-3", "seawall", None, 1260),
            ("AST-S4", "Seawall segment S-4", "seawall", None, 1440),
            ("AST-PH", "Intake pump house", "building", 860, 1110),
            ("AST-D2", "Drainage culvert D-2", "drainage", None, 1320),
        ],
    },
    "AREA-SOLAR": {
        "name": "Area 3 — Solar Field & Access Road",
        "description": "12-row PV field with inverter stations, perimeter fence, vegetation buffer and access road B.",
        "polygon": rect(1660, 890, 2320, 1640),
        "crop": (1660, 890, 2320, 1640),
        "schedule_h": 24,
        "launch": (1620, 1040),
        "sectors": [
            ("S1", "Rows A–F west", rect(1660, 890, 1990, 1280)),
            ("S2", "Rows A–F east", rect(1990, 890, 2320, 1280)),
            ("S3", "Rows G–L west", rect(1660, 1280, 1990, 1640)),
            ("S4", "Rows G–L east", rect(1990, 1280, 2320, 1640)),
        ],
        "assets": [
            ("AST-INVC", "Inverter station row C", "inverter", 2010, 1060),
            ("AST-INVH", "Inverter station row H", "inverter", 2010, 1380),
            ("AST-GATEB", "Access road B gate", "gate", 2240, 1690),
            ("AST-FENCE", "North fence line", "fence", 1990, 935),
        ],
    },
}

RESTRICTED = {
    "AREA-RZ-SWY": {
        "name": "Restricted — HV switchyard exclusion zone",
        "description": "No overflight below 120 m within the energised switchyard (fictional operator rule).",
        "polygon": rect(1350, 730, 1570, 950),
    },
    "AREA-RZ-HELI": {
        "name": "Restricted — Helipad approach",
        "description": "Keep clear of the helipad approach surface (fictional operator rule).",
        "polygon": circle_poly(1720, 420, 95),
    },
}

DOCK_PX = (1620, 1040)

SOURCE_LOCATIONS_PX = {
    "SRC-CAM-N": (900, 280),
    "SRC-CAM-SW": (560, 1210),
    "SRC-WX-1": (1640, 800),
    "SRC-TIDE-2": None,  # computed from coastline
    "SRC-ENV-A3": (1690, 1590),
}


def asset_px(asset: tuple) -> tuple[float, float]:
    _, _, _, x, y = asset
    if x is None:
        x = coast_x(y) + 40
    return x, y
