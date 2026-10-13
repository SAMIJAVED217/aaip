"""Geometry helpers: WGS84 <-> local metric projections and GeoJSON conversion."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import shapely
from geoalchemy2.elements import WKBElement
from geoalchemy2.shape import from_shape, to_shape
from pyproj import Transformer
from shapely.geometry import Point, mapping, shape
from shapely.geometry.base import BaseGeometry

EARTH_RADIUS_M = 6_371_008.8


def to_geom(geom: BaseGeometry | None):
    return from_shape(geom, srid=4326) if geom is not None else None


def from_geom(value: WKBElement | None) -> BaseGeometry | None:
    return to_shape(value) if value is not None else None


def point(lat: float, lon: float):
    return to_geom(Point(lon, lat))


def latlon(value: WKBElement | None) -> dict | None:
    g = from_geom(value)
    if g is None:
        return None
    return {"lat": round(g.y, 7), "lon": round(g.x, 7)}


def geojson(value: WKBElement | BaseGeometry | None) -> dict | None:
    if value is None:
        return None
    g = value if isinstance(value, BaseGeometry) else to_shape(value)
    return mapping(g)


def shape_from_geojson(data: dict[str, Any]) -> BaseGeometry:
    return shape(data)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


class LocalProjection:
    """Azimuthal equidistant projection centred on a point: metres east/north."""

    def __init__(self, lat0: float, lon0: float):
        crs = f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m +no_defs"
        self._fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self._inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def to_local(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, lambda xy: np.column_stack(self._fwd.transform(xy[:, 0], xy[:, 1])))

    def to_wgs84(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, lambda xy: np.column_stack(self._inv.transform(xy[:, 0], xy[:, 1])))

    def xy(self, lon: float, lat: float) -> tuple[float, float]:
        return self._fwd.transform(lon, lat)

    def lonlat(self, x: float, y: float) -> tuple[float, float]:
        return self._inv.transform(x, y)


def area_m2(geom: BaseGeometry) -> float:
    c = geom.centroid
    return LocalProjection(c.y, c.x).to_local(geom).area


def pixel_to_latlon(geo: dict, width: int, height: int, px: float, py: float) -> tuple[float, float]:
    """Map pixel coordinates of a north-up geo-referenced image to lat/lon (linear)."""
    lon = geo["west"] + (geo["east"] - geo["west"]) * (px / width)
    lat = geo["north"] - (geo["north"] - geo["south"]) * (py / height)
    return lat, lon
