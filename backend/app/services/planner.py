"""Deterministic route & coverage planning simulator.

Produces candidate observation routes for a polygonal area and evaluates each
for distance, duration, battery use, coverage, gaps, restricted-zone conflicts
and weather limits. Every number is accompanied by the assumption that
produced it. Output is a SIMULATION for planning discussion — never a
certified or flight-ready plan, and nothing here commands an aircraft.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely import affinity
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.ops import unary_union

from app.services.geo import LocalProjection

PLANNER_VERSION = "coverage-sim-v0.3"
USABLE_TURN_DEG = 30.0
MIN_GAP_M2 = 150.0
DETOUR_MARGIN_M = 12.0


@dataclass
class Aircraft:
    callsign: str
    airframe: str
    cruise_speed_mps: float
    max_flight_time_min: float
    battery_capacity_wh: float
    cruise_power_w: float
    hover_power_w: float
    climb_rate_mps: float
    max_wind_mps: float
    camera_hfov_deg: float


@dataclass
class Weather:
    wind_speed_mps: float | None = None
    wind_from_deg: float | None = None
    precip_mm_h: float | None = None
    observed_at: str | None = None
    age_s: float | None = None
    source_id: str | None = None
    source_name: str | None = None


@dataclass
class PlanRequest:
    aoi: Polygon  # WGS84
    launch_lat: float
    launch_lon: float
    aircraft: Aircraft
    altitude_m: float = 60.0
    sidelap_pct: float = 30.0
    max_flight_min: float | None = None
    reserve_pct: float = 25.0
    max_wind_mps: float | None = None
    no_precipitation: bool = True
    required_coverage_pct: float = 90.0
    weather: Weather = field(default_factory=Weather)
    restricted: list[tuple[str, str, Polygon]] = field(default_factory=list)  # (id, name, polygon WGS84)
    weather_stale_after_s: float = 3600.0


@dataclass
class RouteResult:
    name: str
    pattern: str
    path_wgs84: MultiLineString
    metrics: dict
    assumptions: list[str]
    warnings: list[str]
    feasible: bool
    recommended: bool = False


# ----------------------------------------------------------------------------- geometry


def _lawnmower(allowed: Polygon | MultiPolygon, angle_deg: float, spacing: float) -> list[LineString]:
    origin = allowed.centroid
    rot = affinity.rotate(allowed, -angle_deg, origin=origin)
    minx, miny, maxx, maxy = rot.bounds
    segments: list[LineString] = []
    y, lane = miny + spacing / 2, 0
    while y < maxy:
        inter = LineString([(minx - 5, y), (maxx + 5, y)]).intersection(rot)
        parts = [g for g in getattr(inter, "geoms", [inter]) if isinstance(g, LineString) and g.length > 5]
        parts.sort(key=lambda g: g.coords[0][0])
        if lane % 2 == 1:
            parts = [LineString(list(p.coords)[::-1]) for p in reversed(parts)]
        segments.extend(parts)
        y += spacing
        lane += 1
    return [affinity.rotate(s, angle_deg, origin=origin) for s in segments]


def _perimeter(allowed: Polygon | MultiPolygon, inset: float) -> list[LineString]:
    shrunk = allowed.buffer(-inset)
    polys = list(getattr(shrunk, "geoms", [shrunk]))
    return [LineString(p.exterior.coords) for p in polys if not p.is_empty and p.exterior.length > 10]


def _dominant_angle(poly: Polygon | MultiPolygon) -> float:
    mrr = poly.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)
    edges = [(coords[i], coords[i + 1]) for i in range(4)]
    (x0, y0), (x1, y1) = max(edges, key=lambda e: math.dist(e[0], e[1]))
    return math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180


def _detour(a: Point, b: Point, obstacles: list[Polygon], margin: float = DETOUR_MARGIN_M) -> LineString:
    """Shortest path from a to b avoiding obstacle interiors (visibility graph + Dijkstra)."""
    direct = LineString([a, b])
    if not obstacles:
        return direct
    inflated = [o.buffer(margin, join_style="mitre") for o in obstacles]
    test = [o.buffer(-0.5) for o in inflated]
    if not any(direct.intersects(t) for t in test):
        return direct
    nodes = [a, b]
    for o in inflated:
        for g in getattr(o, "geoms", [o]):
            nodes.extend(Point(c) for c in list(g.exterior.coords)[:-1])

    def clear(p: Point, q: Point) -> bool:
        seg = LineString([p, q])
        return not any(seg.crosses(t) or seg.within(t) for t in test if seg.intersects(t))

    import heapq

    n = len(nodes)
    dist = [math.inf] * n
    prev = [-1] * n
    dist[0] = 0.0
    pq = [(0.0, 0)]
    while pq:
        d, i = heapq.heappop(pq)
        if i == 1:
            break
        if d > dist[i]:
            continue
        for j in range(n):
            if j == i:
                continue
            nd = d + nodes[i].distance(nodes[j])
            if nd < dist[j] and clear(nodes[i], nodes[j]):
                dist[j], prev[j] = nd, i
                heapq.heappush(pq, (nd, j))
    if dist[1] == math.inf:
        return direct  # no clear path; caller will report the intrusion
    path, k = [], 1
    while k != -1:
        path.append(nodes[k])
        k = prev[k]
    return LineString([(p.x, p.y) for p in reversed(path)])


def _assemble(
    segments: list[LineString], home: Point, obstacles: list[Polygon] | None = None
) -> tuple[list[tuple[str, LineString]], list[LineString]]:
    """Return ordered legs [(kind, line)] with kind 'survey' | 'transit' (transits detour around obstacles)."""
    obstacles = obstacles or []
    legs: list[tuple[str, LineString]] = []
    transits: list[LineString] = []
    cur = home
    for seg in segments:
        start = Point(seg.coords[0])
        if cur.distance(start) > 0.5:
            t = _detour(cur, start, obstacles)
            legs.append(("transit", t))
            transits.append(t)
        legs.append(("survey", seg))
        cur = Point(seg.coords[-1])
    if cur.distance(home) > 0.5:
        t = _detour(cur, home, obstacles)
        legs.append(("transit", t))
        transits.append(t)
    return legs, transits


# ----------------------------------------------------------------------------- performance


def _wind_vector(w: Weather) -> tuple[float, float]:
    if not w.wind_speed_mps or w.wind_from_deg is None:
        return 0.0, 0.0
    to_rad = math.radians((w.wind_from_deg + 180) % 360)  # meteorological "from" -> vector "to"
    return w.wind_speed_mps * math.sin(to_rad), w.wind_speed_mps * math.cos(to_rad)  # (east, north)


def _scale_wind(wind: tuple[float, float], delta: float) -> tuple[float, float]:
    """Same direction, speed changed by ``delta`` m/s (calm input -> assume a northerly of ``delta``)."""
    spd = math.hypot(*wind)
    if spd < 0.1:
        return (0.0, 0.0) if delta <= 0 else (0.0, -delta)
    f = max(0.0, spd + delta) / spd
    return wind[0] * f, wind[1] * f


def _fly(
    legs: list[tuple[str, LineString]], ac: Aircraft, wind: tuple[float, float], altitude: float, max_wind: float
) -> dict:
    v = ac.cruise_speed_mps
    wind_speed = math.hypot(*wind)
    cruise_s = 0.0
    distance = 0.0
    min_gs, max_xw = float("inf"), 0.0
    infeasible_leg = False
    headings: list[float] = []
    for _, line in legs:
        coords = list(line.coords)
        for (x0, y0), (x1, y1) in zip(coords, coords[1:], strict=False):
            seg = math.dist((x0, y0), (x1, y1))
            if seg < 0.01:
                continue
            ux, uy = (x1 - x0) / seg, (y1 - y0) / seg
            tail = wind[0] * ux + wind[1] * uy
            cross = abs(-wind[0] * uy + wind[1] * ux)
            if cross >= v:
                infeasible_leg = True
                gs = 0.5
            else:
                gs = math.sqrt(v * v - cross * cross) + tail
            if gs < 1.0:
                infeasible_leg = True
                gs = 1.0
            min_gs, max_xw = min(min_gs, gs), max(max_xw, cross)
            cruise_s += seg / gs
            distance += seg
            headings.append(math.degrees(math.atan2(ux, uy)))
    turns = sum(
        1 for a, b in zip(headings, headings[1:], strict=False) if abs((b - a + 180) % 360 - 180) > USABLE_TURN_DEG
    )
    turn_penalty = 5.0 if ac.airframe != "fixed_wing" else 12.0
    climb_s = 2 * altitude / max(ac.climb_rate_mps, 0.5)
    turn_s = turns * turn_penalty
    wind_factor = 1 + 0.5 * (wind_speed / max(max_wind, 1)) ** 2
    hover_w = ac.hover_power_w if ac.airframe != "fixed_wing" else ac.cruise_power_w * 1.4
    energy_wh = (cruise_s * ac.cruise_power_w * wind_factor + (climb_s + turn_s) * hover_w) / 3600
    total_s = cruise_s + climb_s + turn_s
    return {
        "distance_m": distance,
        "duration_s": total_s,
        "cruise_s": cruise_s,
        "climb_s": climb_s,
        "turn_s": turn_s,
        "turns": turns,
        "energy_wh": energy_wh,
        "battery_used_pct": energy_wh / ac.battery_capacity_wh * 100,
        "min_groundspeed_mps": min_gs if min_gs != float("inf") else v,
        "max_crosswind_mps": max_xw,
        "wind_factor": wind_factor,
        "infeasible_leg": infeasible_leg,
        "turn_penalty_s": turn_penalty,
        "hover_w": hover_w,
    }


# ----------------------------------------------------------------------------- main entry


def plan(req: PlanRequest) -> list[RouteResult]:
    proj = LocalProjection(req.aoi.centroid.y, req.aoi.centroid.x)
    aoi = proj.to_local(req.aoi)
    restricted_local = [(rid, name, proj.to_local(p)) for rid, name, p in req.restricted]
    blocked = unary_union([p for _, _, p in restricted_local]) if restricted_local else None
    allowed = aoi.difference(blocked) if blocked is not None else aoi  # for coverage accounting
    # lanes are generated in a region that keeps a margin from restricted zones so transit legs can detour
    allowed_fly = (
        aoi.difference(blocked.buffer(DETOUR_MARGIN_M + 1, join_style="mitre")) if blocked is not None else aoi
    )
    home = Point(*proj.xy(req.launch_lon, req.launch_lat))
    ac = req.aircraft

    swath = 2 * req.altitude_m * math.tan(math.radians(ac.camera_hfov_deg / 2))
    spacing = swath * (1 - req.sidelap_pct / 100)
    max_wind = min(ac.max_wind_mps, req.max_wind_mps or ac.max_wind_mps)
    max_time = min(ac.max_flight_time_min, req.max_flight_min or ac.max_flight_time_min)

    w = req.weather
    wind = _wind_vector(w)
    weather_warnings: list[str] = []
    if w.wind_speed_mps is None:
        weather_warnings.append(
            "Wind input MISSING — estimates assume calm air; actual battery use may be much higher."
        )
    elif w.age_s is not None and w.age_s > req.weather_stale_after_s:
        weather_warnings.append(
            f"Wind input is STALE ({w.age_s / 3600:.1f} h old from {w.source_name}); re-check before any real operation."
        )
    if w.precip_mm_h is None:
        weather_warnings.append("Precipitation input missing — rain constraint could not be evaluated.")

    base_assumptions = [
        f"Swath width = 2 × altitude {req.altitude_m:.0f} m × tan(HFOV {ac.camera_hfov_deg:.0f}°/2) = {swath:.0f} m.",
        f"Lane spacing = swath × (1 − sidelap {req.sidelap_pct:.0f}%) = {spacing:.0f} m.",
        f"Constant airspeed {ac.cruise_speed_mps:.1f} m/s; ground speed per leg from the wind triangle.",
        (
            f"Wind {w.wind_speed_mps:.1f} m/s from {w.wind_from_deg:.0f}° ({w.source_name}, "
            f"{(w.age_s or 0) / 60:.0f} min old)."
            if w.wind_speed_mps is not None
            else "Wind assumed calm (0 m/s) because the input is missing."
        ),
        f"Climb/descent at {ac.climb_rate_mps:.1f} m/s to {req.altitude_m:.0f} m; turns >30° cost a fixed penalty.",
        f"Cruise power {ac.cruise_power_w:.0f} W × wind factor 1 + 0.5·(wind / {max_wind:.0f} m/s)²; "
        f"hover/turn power {ac.hover_power_w:.0f} W.",
        f"Battery {ac.battery_capacity_wh:.0f} Wh nominal; no temperature or ageing derating applied.",
        "Coverage counts survey lanes only (transit legs excluded); terrain flat; obstacles and real airspace NOT modelled.",
        "Restricted areas are only those configured in this application; lanes are clipped out of them and transit legs detour around them with a 12 m margin.",
        f"Aircraft profile '{ac.callsign}' is synthetic sample data.",
    ]

    candidates: list[tuple[str, str, list[LineString], int]] = []
    candidates.append(("Lawnmower — east/west lanes", "lawnmower_ew", _lawnmower(allowed_fly, 0, spacing), 1))
    candidates.append(("Lawnmower — north/south lanes", "lawnmower_ns", _lawnmower(allowed_fly, 90, spacing), 1))
    dom = _dominant_angle(allowed_fly)
    if min(abs(dom - 0), abs(dom - 90), abs(dom - 180)) > 7:
        candidates.append(
            (f"Lawnmower — aligned {dom:.0f}°", "lawnmower_aligned", _lawnmower(allowed_fly, dom, spacing), 1)
        )
    candidates.append(("Perimeter orbit (fast, partial)", "perimeter", _perimeter(allowed_fly, swath / 2), 1))

    results: list[RouteResult] = []
    for name, pattern, segments, _ in candidates:
        results.append(
            _evaluate(
                name,
                pattern,
                segments,
                req,
                proj,
                allowed,
                restricted_local,
                home,
                ac,
                wind,
                swath,
                spacing,
                max_wind,
                max_time,
                base_assumptions,
                weather_warnings,
            )
        )

    # two-aircraft split of the best single-aircraft lawnmower (illustrates multi-aircraft allocation)
    lawn = [r for r in results if r.pattern.startswith("lawnmower")]
    if lawn:
        best = min(lawn, key=lambda r: r.metrics["duration_min"])
        segs = [proj.to_local(g) for g in best.metrics.pop("_survey_segments")]
        half = (len(segs) + 1) // 2
        obstacles = [p for _, _, p in restricted_local]
        a, b = _assemble(segs[:half], home, obstacles)[0], _assemble(segs[half:], home, obstacles)[0]
        fa, fb = _fly(a, ac, wind, req.altitude_m, max_wind), _fly(b, ac, wind, req.altitude_m, max_wind)
        split = _evaluate(
            "Two-aircraft split (requires 2nd identical aircraft)",
            "split_2",
            segs,
            req,
            proj,
            allowed,
            restricted_local,
            home,
            ac,
            wind,
            swath,
            spacing,
            max_wind,
            max_time,
            base_assumptions,
            weather_warnings,
            legs_override=a + b,
        )
        makespan = max(fa["duration_s"], fb["duration_s"]) / 60
        split.metrics.update(
            {
                "duration_min": round(makespan, 1),
                "per_aircraft": [
                    {
                        "lanes": half,
                        "duration_min": round(fa["duration_s"] / 60, 1),
                        "battery_used_pct": round(fa["battery_used_pct"], 1),
                    },
                    {
                        "lanes": len(segs) - half,
                        "duration_min": round(fb["duration_s"] / 60, 1),
                        "battery_used_pct": round(fb["battery_used_pct"], 1),
                    },
                ],
                "battery_used_pct": round(max(fa["battery_used_pct"], fb["battery_used_pct"]), 1),
                "battery_remaining_pct": round(100 - max(fa["battery_used_pct"], fb["battery_used_pct"]), 1),
                "distance_m": round(fa["distance_m"] + fb["distance_m"]),
            }
        )
        rng = []
        for legs_i in (a, b):
            rng.append(
                (
                    _fly(legs_i, ac, _scale_wind(wind, -2), req.altitude_m, max_wind),
                    _fly(legs_i, ac, _scale_wind(wind, 3), req.altitude_m, max_wind),
                )
            )
        split.metrics["duration_range_min"] = [
            round(max(r[0]["duration_s"] for r in rng) / 60, 1),
            round(max(r[1]["duration_s"] for r in rng) / 60, 1),
        ]
        split.metrics["battery_range_pct"] = [
            round(max(r[0]["battery_used_pct"] for r in rng), 1),
            round(max(r[1]["battery_used_pct"] for r in rng), 1),
        ]
        # hard checks must be evaluated per aircraft, not on the combined path
        worst_used = max(fa["battery_used_pct"], fb["battery_used_pct"])
        checks = dict(split.metrics["checks"])
        checks["reserve"] = 100 - worst_used >= req.reserve_pct
        checks["duration"] = makespan <= max_time
        checks["groundspeed"] = not (fa["infeasible_leg"] or fb["infeasible_leg"])
        split.metrics["checks"] = checks
        split.metrics["reserve_ok"] = checks["reserve"]
        split.warnings = [
            w for w in split.warnings if not w.startswith(("Battery reserve", "Estimated", "With +3 m/s"))
        ]
        if not checks["reserve"]:
            split.warnings.append(
                f"Worst sortie leaves {100 - worst_used:.0f}% battery, below the required {req.reserve_pct:.0f}%."
            )
        if not checks["duration"]:
            split.warnings.append(f"Longest sortie {makespan:.1f} min exceeds the {max_time:.0f} min limit.")
        split.warnings.append(
            "Needs a second aircraft of the same profile; lanes are split in half by order, not optimised."
        )
        split.assumptions = split.assumptions + [
            "Makespan = longer of the two sorties; both launch from the same point.",
            "Reserve, duration and wind checks are applied to each sortie separately.",
        ]
        split.feasible = all(checks.values())
        results.append(split)
    for r in results:
        r.metrics.pop("_survey_segments", None)

    _recommend(results)
    return results


def _evaluate(
    name,
    pattern,
    segments,
    req,
    proj,
    allowed,
    restricted_local,
    home,
    ac,
    wind,
    swath,
    spacing,
    max_wind,
    max_time,
    base_assumptions,
    weather_warnings,
    legs_override=None,
) -> RouteResult:
    warnings = list(weather_warnings)
    if not segments:
        return RouteResult(
            name,
            pattern,
            MultiLineString([]),
            {"error": "No survey lanes fit the area"},
            base_assumptions,
            ["Area too small or fully restricted for this pattern."],
            False,
        )
    obstacles = [p for _, _, p in restricted_local]
    if legs_override is None:
        legs, transits = _assemble(segments, home, obstacles)
    else:
        legs, transits = legs_override, [ln for k, ln in legs_override if k == "transit"]
    perf = _fly(legs, ac, wind, req.altitude_m, max_wind)

    # wind-uncertainty band: recompute with wind -2 m/s and +3 m/s (gust margin)
    lo = _fly(legs, ac, _scale_wind(wind, -2), req.altitude_m, max_wind)
    hi = _fly(legs, ac, _scale_wind(wind, 3), req.altitude_m, max_wind)

    survey = [ln for k, ln in legs if k == "survey"]
    covered = unary_union([s.buffer(swath / 2, cap_style="flat") for s in survey]).intersection(allowed)
    cov_pct = covered.area / allowed.area * 100 if allowed.area else 0.0
    gaps = allowed.difference(covered)
    gap_polys = [g for g in getattr(gaps, "geoms", [gaps]) if isinstance(g, Polygon) and g.area > MIN_GAP_M2]

    intrusions = []
    for rid, rname, rpoly in restricted_local:
        for t in transits:
            if t.intersection(rpoly).length > 1.0:
                intrusions.append({"zone_id": rid, "zone": rname, "length_m": round(t.intersection(rpoly).length)})
        for s in survey:
            if s.intersection(rpoly).length > 1.0:
                intrusions.append({"zone_id": rid, "zone": rname, "length_m": round(s.intersection(rpoly).length)})

    used = perf["battery_used_pct"]
    remaining = 100 - used
    dur_min = perf["duration_s"] / 60
    checks = {
        "reserve": remaining >= req.reserve_pct,
        "duration": dur_min <= max_time,
        "wind": (req.weather.wind_speed_mps or 0) <= max_wind,
        "precipitation": not (req.no_precipitation and (req.weather.precip_mm_h or 0) > 0.1),
        "restricted": not intrusions,
        "groundspeed": not perf["infeasible_leg"],
    }
    if not checks["reserve"]:
        warnings.append(f"Battery reserve {remaining:.0f}% is below the required {req.reserve_pct:.0f}%.")
    if not checks["duration"]:
        warnings.append(f"Estimated {dur_min:.1f} min exceeds the {max_time:.0f} min limit.")
    if not checks["wind"]:
        warnings.append(f"Wind {req.weather.wind_speed_mps:.1f} m/s exceeds limit {max_wind:.0f} m/s.")
    if not checks["precipitation"]:
        warnings.append(f"Precipitation {req.weather.precip_mm_h:.1f} mm/h reported; mission constraint forbids rain.")
    for it in intrusions:
        warnings.append(f"Path crosses '{it['zone']}' for ~{it['length_m']} m — manual re-routing required.")
    if not checks["groundspeed"]:
        warnings.append("One or more legs cannot hold track against the wind at cruise speed.")
    if cov_pct < req.required_coverage_pct:
        warnings.append(f"Coverage {cov_pct:.0f}% is below the required {req.required_coverage_pct:.0f}%.")
    if hi["battery_used_pct"] > 100 - req.reserve_pct and checks["reserve"]:
        warnings.append("With +3 m/s stronger wind the reserve would be breached — little margin.")

    path = MultiLineString([list(proj.to_wgs84(ln).coords) for _, ln in legs])
    gaps_wgs = [proj.to_wgs84(g) for g in gap_polys]
    metrics = {
        "distance_m": round(perf["distance_m"]),
        "duration_min": round(dur_min, 1),
        "duration_range_min": [round(lo["duration_s"] / 60, 1), round(hi["duration_s"] / 60, 1)],
        "battery_used_pct": round(used, 1),
        "battery_range_pct": [round(lo["battery_used_pct"], 1), round(hi["battery_used_pct"], 1)],
        "battery_remaining_pct": round(remaining, 1),
        "energy_wh": round(perf["energy_wh"], 1),
        "reserve_required_pct": req.reserve_pct,
        "reserve_ok": checks["reserve"],
        "max_flight_min": round(max_time, 1),
        "coverage_pct": round(cov_pct, 1),
        "required_coverage_pct": req.required_coverage_pct,
        "coverage_ok": cov_pct >= req.required_coverage_pct,
        "gap_count": len(gap_polys),
        "gap_area_m2": round(sum(g.area for g in gap_polys)),
        "gaps_geojson": {"type": "MultiPolygon", "coordinates": [[list(g.exterior.coords)] for g in gaps_wgs]},
        "survey_lanes": len(survey),
        "lane_spacing_m": round(spacing, 1),
        "swath_m": round(swath, 1),
        "altitude_m": req.altitude_m,
        "turns": perf["turns"],
        "min_groundspeed_mps": round(perf["min_groundspeed_mps"], 1),
        "max_crosswind_mps": round(perf["max_crosswind_mps"], 1),
        "wind_factor": round(perf["wind_factor"], 3),
        "restricted_intrusions": intrusions,
        "checks": checks,
        "allowed_area_m2": round(allowed.area),
        "planner_version": PLANNER_VERSION,
        "_survey_segments": [proj.to_wgs84(s) for s in survey],
    }
    feasible = all(checks.values())
    return RouteResult(name, pattern, path, metrics, list(base_assumptions), warnings, feasible)


def _recommend(results: list[RouteResult]) -> None:
    feasible = [r for r in results if r.feasible and r.pattern != "split_2"]
    meeting = [r for r in feasible if r.metrics.get("coverage_ok")]
    pick = None
    if meeting:
        pick = min(meeting, key=lambda r: (r.metrics["duration_min"], -r.metrics["coverage_pct"]))
        reason = "meets every hard check and the coverage requirement in the shortest simulated time"
    elif feasible:
        pick = max(feasible, key=lambda r: r.metrics["coverage_pct"])
        reason = "is feasible but no single-aircraft candidate meets required coverage; it has the highest coverage"
    if pick:
        pick.recommended = True
        pick.metrics["recommendation_reason"] = (
            f"Recommended because it {reason}. A human must still review and approve."
        )
