"""Unit tests for the planner, image comparison and forecasting rules (no API)."""

from datetime import UTC, datetime

import pytest
from shapely.geometry import Polygon, box

from app.services import planner
from app.services.forecasting import RULESETS, category_for, score


def _ac(**over):
    a = dict(
        callsign="T-1",
        airframe="multirotor",
        cruise_speed_mps=12,
        max_flight_time_min=38,
        battery_capacity_wh=98,
        cruise_power_w=190,
        hover_power_w=230,
        climb_rate_mps=3,
        max_wind_mps=12,
        camera_hfov_deg=82,
    )
    a.update(over)
    return planner.Aircraft(**a)


AOI = box(-140.002, 29.998, -139.998, 30.002)  # ~385 m x 445 m


def _req(**over):
    r = dict(
        aoi=AOI,
        launch_lat=29.998,
        launch_lon=-140.002,
        aircraft=_ac(),
        weather=planner.Weather(5.0, 270, 0.0, None, 60, "SRC-T", "Test WX"),
    )
    r.update(over)
    return planner.PlanRequest(**r)


def test_lawnmower_full_coverage_and_recommendation():
    res = planner.plan(_req())
    lawn = [r for r in res if r.pattern.startswith("lawnmower")]
    assert all(r.metrics["coverage_pct"] > 97 for r in lawn)
    assert sum(r.recommended for r in res) == 1
    perim = next(r for r in res if r.pattern == "perimeter")
    assert perim.metrics["coverage_pct"] < lawn[0].metrics["coverage_pct"]


def test_restricted_zone_is_avoided():
    zone = box(-140.0005, 29.9995, 29.9995 - 170, 30.0005)  # placeholder replaced below
    zone = box(-140.0005, 29.9995, -139.9995, 30.0005)
    res = planner.plan(_req(restricted=[("RZ", "Test zone", zone)]))
    for r in res:
        if r.pattern == "split_2":
            continue
        assert not r.metrics["restricted_intrusions"], (r.name, r.metrics["restricted_intrusions"])
        assert r.metrics["allowed_area_m2"] < 385 * 445


def test_battery_reserve_and_wind_checks():
    res = planner.plan(_req(aircraft=_ac(battery_capacity_wh=20)))
    assert not any(r.feasible for r in res if r.pattern.startswith("lawnmower"))
    assert any("reserve" in w.lower() for r in res for w in r.warnings)
    windy = planner.plan(_req(weather=planner.Weather(15.0, 270, 0.0, None, 60, "SRC-T", "Test WX")))
    assert all(not r.metrics["checks"]["wind"] for r in windy)


def test_missing_weather_is_flagged():
    res = planner.plan(_req(weather=planner.Weather()))
    assert any("MISSING" in w for w in res[0].warnings)
    assert any("calm" in a for a in res[0].assumptions)


def test_wind_band_brackets_estimate():
    r = planner.plan(_req())[0]
    lo, hi = r.metrics["battery_range_pct"]
    assert lo <= r.metrics["battery_used_pct"] <= hi


def test_detour_avoids_obstacle():
    from shapely.geometry import LineString, Point

    obstacle = Polygon([(-10, -10), (10, -10), (10, 10), (-10, 10)])
    path = planner._detour(Point(-50, 0), Point(50, 0), [obstacle])
    assert path.length > 100 and not path.crosses(obstacle.buffer(-1))
    assert planner._detour(Point(-50, 30), Point(50, 30), [obstacle]).equals(LineString([(-50, 30), (50, 30)]))


# ----------------------------------------------------------------------------- imaging


@pytest.fixture(scope="module")
def world_pair():
    from app.seed.world import Variant, crop, encode, render

    base = render(Variant(noise_seed=1))
    flood = render(Variant(flood=True, brightness=0.88, noise_seed=5))
    return encode(crop(base, "AREA-COAST")), encode(crop(flood, "AREA-COAST"))


def test_image_comparison_detects_flood(world_pair):
    from app.services.imaging import compare

    before, after = world_pair
    r = compare(before, after)
    assert r["regions"], "expected at least one region"
    assert r["regions"][0]["category"] == "flooding"
    assert all(0 <= g["magnitude"] <= 1 for g in r["regions"])
    assert r["stats"]["alignment"]["applied"] is True
    assert any("not a probability" in lim for lim in r["limitations"])
    assert r["heatmap_png"][:4] == b"\x89PNG"


def test_change_labels_tell_smoke_soil_and_objects_apart():
    from app.seed.world import Variant, crop, encode, render
    from app.services.imaging import compare

    def labels(area, **changes):
        before = encode(crop(render(Variant(noise_seed=2)), area))
        after = encode(crop(render(Variant(noise_seed=7, **changes)), area))
        return {r["category"] for r in compare(before, after)["regions"]}

    assert labels("AREA-SOLAR", smoke=True) == {"fire_smoke"}
    assert labels("AREA-SOLAR", vegetation_cleared=True) == {"vegetation_terrain"}
    assert "construction_change" in labels("AREA-GEN", new_structure=True)


def test_identical_images_have_no_change(world_pair):
    from app.services.imaging import compare

    r = compare(world_pair[0], world_pair[0])
    assert r["regions"] == [] and r["stats"]["changed_pixel_pct"] == 0


def test_misregistration_is_corrected():
    from app.seed.world import Variant, crop, encode, render
    from app.services.imaging import compare

    base = encode(crop(render(Variant(noise_seed=3)), "AREA-GEN"))
    shifted = encode(crop(render(Variant(shift=(4, -3), noise_seed=4)), "AREA-GEN"))
    r = compare(base, shifted)
    al = r["stats"]["alignment"]
    assert al["applied"] and abs(al["dx_px"] - 4) < 1 and abs(al["dy_px"] + 3) < 1
    assert r["stats"]["changed_pixel_pct"] < 0.5


# ----------------------------------------------------------------------------- forecasting


def test_forecast_band_widens_with_missing_inputs():
    now = datetime.now(UTC).isoformat()
    full = {i.key: {"value": i.hi, "observed_at": now} for i in RULESETS["flood"]["inputs"]}
    r_full = score("flood", full, datetime.now(UTC), 6)
    assert r_full["band_low"] == r_full["band_high"] == r_full["score"] == 100.0
    partial = dict(full)
    partial.pop("forecast_rain_24h_mm")
    r_part = score("flood", partial, datetime.now(UTC), 6)
    assert r_part["band_low"] == pytest.approx(75.0)
    assert r_part["band_high"] == pytest.approx(100.0)
    assert r_part["missing"][0]["key"] == "forecast_rain_24h_mm"
    assert r_part["band_low"] <= r_part["score"] <= r_part["band_high"]


def test_stale_inputs_are_marked():
    old = "2020-01-01T00:00:00+00:00"
    inputs = {i.key: {"value": i.lo, "observed_at": old} for i in RULESETS["fire_weather"]["inputs"]}
    r = score("fire_weather", inputs, datetime.now(UTC), 6)
    fresh = {row["key"]: row["freshness"] for row in r["inputs"]}
    assert fresh["temperature_c"] == "stale" and fresh["days_since_rain"] == "fresh"  # static input not aged
    assert r["band_high"] > r["band_low"]


def test_weights_sum_to_one_and_categories():
    for rs in RULESETS.values():
        assert sum(i.weight for i in rs["inputs"]) == pytest.approx(1.0)
    assert [category_for(x) for x in (10, 30, 60, 80)] == ["low", "moderate", "elevated", "high"]
