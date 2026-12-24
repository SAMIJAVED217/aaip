"""Real data intake: photo metadata, device keys, readings, CSV import, camera frames.

Uses the second (non-demo) organisation so real and synthetic records stay apart.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image


def jpeg(color=(90, 120, 60), exif=None, **kw) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, "JPEG", **({"exif": exif} if exif else {}), **kw)
    return buf.getvalue()


def gps_exif(
    lat=(30, 0, 18.0), lon=(139, 59, 6.0), lat_ref="N", lon_ref="W", local="2026:12:01 09:30:00", offset="+09:00"
):
    ex = Image.Exif()
    ex[271], ex[272] = "TestMaker", "TestDrone 1"
    ex[0x8825] = {1: lat_ref, 2: lat, 3: lon_ref, 4: lon, 5: b"\x00", 6: 120.5}
    sub = {0x9003: local}
    if offset:
        sub[0x9011] = offset
    ex[0x8769] = sub
    return ex


def upload(client, data, **form):
    return client.post(
        "/api/assets", files={"file": ("DJI_0001.jpg", data, "image/jpeg")}, data={"title": "Drone photo", **form}
    )


def make(client, source_type, **kw):
    r = client.post("/api/sources", json={"name": f"Test {source_type}", "source_type": source_type, **kw})
    assert r.status_code == 201, r.text
    return r.json()["source"]["id"], {"X-Device-Key": r.json()["device_key"]}


def push(client, sid, key, *readings):
    return client.post(f"/api/ingest/{sid}/readings", json={"readings": list(readings)}, headers=key)


def iso(minutes_ago=0.0):
    return (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()


# --------------------------------------------------------------------------- photos


def test_photo_gps_time_and_area_are_read(other_org):
    r = upload(other_org, jpeg(exif=gps_exif()))
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["location"] == {"lat": 30.005, "lon": -139.985}
    assert a["captured_at"].startswith("2026-12-01T00:30:00")  # 09:30 at +09:00
    assert a["area_id"] == "AREA-NW-1"
    assert a["capture_meta"]["camera_model"] == "TestDrone 1" and a["capture_meta"]["altitude_m"] == 120.5
    assert set(a["capture_meta"]["used_from_file"]) == {"captured_at", "location", "area_id"}
    start = "2026-11-30T00:00:00Z"
    photos = other_org.get("/api/map/features", params={"start": start, "end": "2026-12-02T00:00:00Z"}).json()["photos"]
    assert a["id"] in [p["id"] for p in photos]


def test_photo_time_without_offset_is_not_guessed(other_org):
    a = upload(other_org, jpeg(exif=gps_exif(offset=None))).json()
    assert a["captured_at"] is None and a["capture_meta"]["local_time"] == "2026:12:01 09:30:00"


def test_user_values_win_over_photo_values(other_org):
    a = upload(other_org, jpeg(exif=gps_exif()), captured_at="2026-12-05T00:00:00Z").json()
    assert a["captured_at"].startswith("2026-12-05") and "captured_at" not in a["capture_meta"]["used_from_file"]


@pytest.mark.parametrize(
    "exif",
    [
        gps_exif(lat=(0, 0, 0), lon=(0, 0, 0)),  # no GPS fix
        gps_exif(lat=(120, 0, 0)),  # impossible latitude
    ],
)
def test_implausible_gps_is_ignored(other_org, exif):
    r = upload(other_org, jpeg(exif=exif))
    assert r.status_code == 201 and r.json()["location"] is None


def test_photo_metadata_units():
    from app.services import photo_meta

    south = photo_meta.read(jpeg(exif=gps_exif(lat_ref="S", lon_ref="E")))
    assert south["lat"] == -30.005 and south["lon"] == 139.985
    xmp = b'<x:xmpmeta><rdf:Description drone-dji:RelativeAltitude="+59.90" drone-dji:GimbalPitchDegree="-90.00"/></x:xmpmeta>'
    dji = photo_meta.read(jpeg(xmp=xmp))
    assert dji == {"relative_altitude_m": 59.9, "gimbal_pitch_deg": -90.0}
    assert photo_meta.read(b"not an image") == {}


def test_multi_picture_jpeg_is_accepted():
    from app.services.assets import validate_image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30)).save(buf, "MPO", save_all=True, append_images=[Image.new("RGB", (40, 30), "red")])
    assert validate_image(buf.getvalue()) == ("image/jpeg", 40, 30)


# --------------------------------------------------------------------------- devices and keys


def test_only_admins_register_devices(analyst, operator, viewer):
    for c in (analyst, operator, viewer):
        assert c.post("/api/sources", json={"name": "Nope", "source_type": "weather"}).status_code == 403


def test_device_key_lifecycle(other_org, admin, anon):
    sid, key = make(other_org, "weather")
    detail = other_org.get(f"/api/sources/{sid}")
    assert key["X-Device-Key"] not in detail.text and "sha256" not in detail.text
    assert detail.json()["is_simulated"] is False and detail.json()["health"]["status"] == "offline"
    ok = {"recorded_at": iso(), "values": {"temp_c": 20}}
    assert push(anon, sid, {}, ok).status_code == 401
    assert push(anon, sid, {"X-Device-Key": "wrong"}, ok).status_code == 401
    assert push(anon, "SRC-UNKNOWN", key, ok).status_code == 401
    other, _ = make(other_org, "weather")
    assert push(anon, other, key, ok).status_code == 401  # a key works for one source only
    assert push(anon, sid, key, ok).status_code == 202
    new = {"X-Device-Key": other_org.post(f"/api/sources/{sid}/device-key").json()["device_key"]}
    assert push(anon, sid, key, ok).status_code == 401 and push(anon, sid, new, ok).status_code == 202
    other_org.patch(f"/api/sources/{sid}", json={"config_status": "disabled"})
    assert push(anon, sid, new, ok).status_code == 403
    # another organisation can neither see nor control it
    assert admin.get(f"/api/sources/{sid}").status_code == 404
    assert admin.post(f"/api/sources/{sid}/device-key").status_code == 404
    # built-in simulated sources never accept device data
    assert admin.post("/api/sources/SRC-WX-1/device-key").status_code == 400
    assert push(anon, "SRC-WX-1", {}, ok).status_code == 401


def test_polling_a_push_source_does_not_fake_health(other_org):
    sid, _ = make(other_org, "weather")
    r = other_org.post(f"/api/sources/{sid}/poll").json()
    assert r["result"]["ok"] is False and r["source"]["last_success_at"] is None and r["source"]["last_error"] is None


# --------------------------------------------------------------------------- readings


def test_readings_are_stored_as_real_and_retries_are_safe(other_org, anon):
    sid, key = make(other_org, "weather", lat=30.005, lon=-139.985)
    a, b = {"recorded_at": iso(1), "values": {"wind_mps": 6.5}}, {"recorded_at": iso(), "values": {"wind_mps": 7}}
    assert push(anon, sid, key, a).json()["accepted"] == 1
    again = push(anon, sid, key, a, b, b).json()
    assert (again["accepted"], again["duplicates"]) == (1, 2)
    d = other_org.get(f"/api/sources/{sid}").json()
    assert len(d["recent_readings"]) == 2 and not any(r["simulated"] for r in d["recent_readings"])
    assert d["health"]["status"] == "online"


@pytest.mark.parametrize(
    ("reading", "why"),
    [
        ({"values": {"temp_c": 400}}, "outside"),
        ({"values": {"tempp": 20}}, "unknown field"),
        ({"values": {"temp_c": "hot"}}, "finite number"),
        ({"values": {}}, "no values"),
        ({"kind": "tide", "values": {"level_m": 1}}, "not accepted"),
        ({"values": {"temp_c": 20}, "lat": 30}, "both lat and lon"),
        ({"recorded_at": "2026-01-01T00:00:00", "values": {"temp_c": 20}}, "UTC offset"),
        ({"recorded_at": "2099-01-01T00:00:00Z", "values": {"temp_c": 20}}, "future"),
    ],
)
def test_bad_readings_are_rejected_with_a_reason(weather, anon, reading, why):
    r = push(anon, *weather, {"recorded_at": iso(), **reading})
    assert r.status_code == 422 and why in r.json()["error"]["details"][0]["message"]


@pytest.fixture(scope="module")
def weather(other_org):
    return make(other_org, "weather")


def test_partial_batch_keeps_good_rows_and_reports_bad(other_org, anon):
    sid, key = make(other_org, "environmental_sensor")
    r = push(
        anon,
        sid,
        key,
        {"recorded_at": iso(), "values": {"vibration_mm_s": 2.4}},
        {"kind": "tide", "recorded_at": iso(), "values": {"level_m": 900}},
    ).json()
    assert r["accepted"] == 1 and r["rejected"] == 1 and r["errors"][0]["index"] == 1


def test_malformed_and_oversized_bodies(weather, anon):
    sid, key = weather
    url = f"/api/ingest/{sid}/readings"
    assert anon.post(url, content=b"{nope", headers=key).status_code == 422
    assert anon.post(url, content=b"x" * (1024 * 1024 + 1), headers=key).status_code == 413
    many = [{"recorded_at": iso(i), "values": {"temp_c": 1}} for i in range(501)]
    assert push(anon, sid, key, *many).status_code == 422


def test_real_drone_position_reaches_the_map(other_org, anon):
    sid, key = make(other_org, "drone_telemetry")
    v = {"callsign": "NW-REAL-1", "battery_pct": 81, "alt_m": 60}
    assert push(anon, sid, key, {"recorded_at": iso(), "values": v}).status_code == 422  # no position
    assert push(anon, sid, key, {"recorded_at": iso(), "values": v, "lat": 30.004, "lon": -139.984}).status_code == 202
    bad = {**v, "callsign": "<img src=x>"}
    assert push(anon, sid, key, {"recorded_at": iso(), "values": bad, "lat": 30, "lon": -139}).status_code == 422
    d = [x for x in other_org.get("/api/map/features").json()["drones"] if x["callsign"] == "NW-REAL-1"]
    assert d and d[0]["simulated"] is False and d[0]["position"]["lat"] == 30.004


# --------------------------------------------------------------------------- CSV import


def imp(client, sid, text, **form):
    data = text if isinstance(text, bytes) else text.encode()
    return client.post(f"/api/sources/{sid}/import", files={"file": ("log.csv", data, "text/csv")}, data=form)


def test_csv_preview_then_import(other_org):
    sid, _ = make(other_org, "drone_telemetry")
    text = "Timestamp;Latitude;Longitude;Battery\n2026-03-01 09:00:00;30.001;-139.981;90\n2026-03-01 09:00:05;30.002;-139.982;\n"
    form = {"kind": "drone_position", "timezone": "Asia/Seoul", "callsign": "LOG-1"}
    p = imp(other_org, sid, text, **form).json()
    assert p["dry_run"] and p["valid_rows"] == 2 and p["first_recorded_at"].startswith("2026-03-01T00:00:00")
    assert "battery_pct" in p["sample"][0]["values"] and "battery_pct" not in p["sample"][1]["values"]  # blank != 0
    assert other_org.get(f"/api/sources/{sid}").json()["recent_readings"] == []
    assert imp(other_org, sid, text, dry_run="false", **form).json()["accepted"] == 2
    assert imp(other_org, sid, text, dry_run="false", **form).json()["duplicates"] == 2
    # an old file must not make the source look live
    assert other_org.get(f"/api/sources/{sid}").json()["health"]["status"] == "stale"


def test_csv_errors_block_import_unless_skipped(other_org):
    sid, _ = make(other_org, "weather")
    text = "time,temp_c\n2026-03-01T00:00:00Z,12\nyesterday,13\n2026-03-01T00:10:00Z,999\n"
    r = imp(other_org, sid, text, kind="weather", dry_run="false")
    assert r.status_code == 422 and [e["row"] for e in r.json()["error"]["details"]] == [3, 4]
    assert other_org.get(f"/api/sources/{sid}").json()["recent_readings"] == []
    assert imp(other_org, sid, text, kind="weather", dry_run="false", skip_invalid="true").json()["accepted"] == 1
    assert imp(other_org, sid, "a,b\n1,2\n", kind="weather").status_code == 422
    assert imp(other_org, sid, b"\xff\xfe\x00", kind="weather").status_code == 422
    assert imp(other_org, sid, text, kind="weather", timezone="Mars/Base").status_code == 422


# --------------------------------------------------------------------------- camera frames


def frame(client, sid, key, data, at=None):
    return client.post(
        f"/api/ingest/{sid}/frame", content=data, headers={**key, **({"X-Captured-At": at} if at else {})}
    )


def test_camera_frames_live_view_and_evidence(other_org, admin, anon):
    sid, key = make(other_org, "fixed_camera", lat=30.005, lon=-139.985, area_id="AREA-NW-1")
    assert other_org.get(f"/api/sources/{sid}/frame").status_code == 404
    first, second = jpeg((200, 0, 0)), jpeg((0, 0, 200))
    assert frame(anon, sid, key, second, iso(1)).json()["stored"] is True
    assert frame(anon, sid, key, first, iso(5)).json()["stored"] is False  # late frame never replaces a newer one
    live = other_org.get(f"/api/sources/{sid}/frame")
    assert live.content == second and live.headers["cache-control"] == "no-store"
    assert other_org.get(f"/api/sources/{sid}").json()["latest_frame"]["width"] == 80
    assert anon.get(f"/api/sources/{sid}/frame").status_code == 401
    assert admin.get(f"/api/sources/{sid}/frame").status_code == 404
    saved = other_org.post(f"/api/sources/{sid}/frame/save").json()
    assert saved["is_synthetic"] is False and saved["area_id"] == "AREA-NW-1" and saved["location"]
    assert frame(anon, sid, key, first).json()["stored"] is True
    assert other_org.get(saved["url"]).content == second  # evidence is unaffected by later frames


def test_camera_rejects_other_content(other_org, weather, anon):
    sid, key = make(other_org, "fixed_camera")
    assert frame(anon, sid, key, b"<html>").status_code == 422
    assert frame(anon, sid, key, jpeg(), "2099-01-01T00:00:00Z").status_code == 422
    assert frame(anon, *weather, jpeg()).status_code == 422
    assert push(anon, sid, key, {"recorded_at": iso(), "values": {"x": 1}}).status_code == 422


def test_intake_is_audited(other_org):
    actions = {a["action"] for a in other_org.get("/api/audit", params={"limit": 200}).json()["items"]}
    assert {"source.create", "source.rotate_key", "source.import", "asset.save_frame"} <= actions
