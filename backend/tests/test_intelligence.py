"""Dashboard metrics, map filters, sources/freshness, observations, duplicates, conflicts, timeline, alerts."""

from datetime import UTC, datetime, timedelta


def test_dashboard_metrics_derive_from_data(analyst, db):
    from sqlalchemy import func, select

    from app.models import AircraftProfile, DataSource, Observation

    m = analyst.get("/api/dashboard/overview").json()["metrics"]
    assert m["sources_total"] == db.scalar(
        select(func.count()).select_from(DataSource).where(DataSource.org_id == "ORG-HARBORLINE")
    )
    assert m["aircraft_registered"] == db.scalar(
        select(func.count()).select_from(AircraftProfile).where(AircraftProfile.org_id == "ORG-HARBORLINE")
    )
    awaiting = db.scalar(
        select(func.count())
        .select_from(Observation)
        .where(Observation.org_id == "ORG-HARBORLINE", Observation.status.in_(["New", "Under Review"]))
    )
    assert m["observations_awaiting_review"] == awaiting
    # creating an observation moves the metric
    analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-FIELD",
            "category": "other",
            "title": "Metric probe observation",
            "lat": 29.996,
            "lon": -139.992,
            "observed_at": datetime.now(UTC).isoformat(),
            "link_to_event": False,
        },
    )
    assert analyst.get("/api/dashboard/overview").json()["metrics"]["observations_awaiting_review"] == awaiting + 1


def test_map_filters_change_records(analyst):
    all_ = analyst.get("/api/map/features").json()
    flood = analyst.get("/api/map/features", params={"categories": ["flooding"]}).json()
    assert 0 < len(flood["observations"]) < len(all_["observations"])
    assert all(o["category"] == "flooding" for o in flood["observations"])
    conflicting = analyst.get("/api/map/features", params={"statuses": ["Conflicting"]}).json()
    assert {e["id"] for e in conflicting["events"]} >= {"EVT-202", "EVT-203"}
    search = analyst.get("/api/map/features", params={"q": "OBS-1047"}).json()
    assert [o["id"] for o in search["observations"]] == ["OBS-1047"]
    area = analyst.get("/api/map/features", params={"area_id": "AREA-GEN"}).json()
    assert area["observations"] and all(o["area_id"] == "AREA-GEN" for o in area["observations"])
    assert len(all_["drones"]) == 6 and all_["areas"] and all_["restricted"]


def test_source_health_and_stale_warning(analyst, supervisor):
    srcs = {s["id"]: s for s in analyst.get("/api/sources").json()}
    assert srcs["SRC-CAM-N"]["health"]["status"] == "stale"
    assert srcs["SRC-FIRE"]["health"]["status"] == "unavailable"
    assert srcs["SRC-GIS"]["health"]["status"] == "static"
    assert srcs["SRC-FIELD"]["health"]["status"] == "on_demand"
    assert srcs["SRC-WX-1"]["health"]["status"] == "online"
    alerts = analyst.get("/api/alerts", params={"alert_type": ["stale_source"]}).json()["items"]
    assert any(a["entity_id"] == "SRC-CAM-N" for a in alerts)


def test_freshness_classification_unit():
    from app.domain import merged_settings
    from app.models import DataSource
    from app.services.freshness import source_health

    now = datetime.now(UTC)
    s = merged_settings({})
    src = DataSource(
        name="x",
        source_type="weather",
        adapter="sim_weather",
        config_status="configured",
        expected_interval_s=300,
        last_success_at=now - timedelta(seconds=200),
    )
    assert source_health(src, s, now)["status"] == "online"
    src.last_success_at = now - timedelta(seconds=1200)
    assert source_health(src, s, now)["status"] == "delayed"
    src.last_success_at = now - timedelta(hours=2)
    assert source_health(src, s, now)["status"] == "stale"


def test_source_poll_and_disable_requires_admin(admin, analyst):
    assert analyst.post("/api/sources/SRC-WX-1/poll").status_code == 403
    r = admin.post("/api/sources/SRC-WX-1/poll").json()
    assert r["result"]["ok"] is True
    r = admin.post("/api/sources/SRC-CAM-N/poll").json()
    assert r["result"]["ok"] is False and "simulated outage" in r["result"]["error"]
    assert admin.patch("/api/sources/SRC-FIRE", json={"config_status": "configured"}).status_code == 400


def test_duplicate_detection_flags_but_keeps(analyst):
    seeded = analyst.get("/api/observations/OBS-1043").json()
    assert seeded["duplicate_of_id"] == "OBS-1040" and seeded["status"] != "Dismissed"
    base = analyst.get("/api/observations/OBS-1050").json()
    r = analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-FIELD",
            "category": "vegetation_terrain",
            "title": "Vegetation cleared along north fence line of the solar field",
            "lat": base["location"]["lat"] + 0.0001,
            "lon": base["location"]["lon"],
            "observed_at": base["observed_at"],
        },
    )
    assert r.status_code == 201
    dup = r.json()["duplicate"]
    assert dup and dup["duplicate_of"] == "OBS-1050" and dup["distance_m"] < 50
    assert analyst.get(f"/api/observations/{r.json()['id']}").status_code == 200  # nothing deleted


def test_conflicting_report_detected_and_preserved(analyst):
    ev = analyst.get("/api/events/EVT-203").json()
    assert ev["status"] == "Conflicting"
    assert {o["id"] for o in ev["supporting"]} >= {"OBS-1046", "OBS-1048"}
    assert [o["id"] for o in ev["contradicting"]] == ["OBS-1047"]
    assert ev["system_note"]
    # a new "present" report at the access-road event (whose supporting report is "present")
    road = analyst.get("/api/events/EVT-202").json()
    r = analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-UAV-1",
            "category": "blocked_access",
            "title": "Road B appears clear on second pass",
            "lat": road["location"]["lat"],
            "lon": road["location"]["lon"],
            "observed_at": (datetime.fromisoformat(road["last_observed_at"]) + timedelta(minutes=20)).isoformat(),
            "information_class": "observed_fact",
            "assertion": "absent",
        },
    ).json()
    assert r["event_link"]["event_id"] == "EVT-202" and r["event_link"]["conflict"] is True


def test_human_reports_cannot_claim_observed_fact(analyst):
    r = analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-FIELD",
            "category": "other",
            "title": "Field claim marked as fact",
            "lat": 29.997,
            "lon": -139.995,
            "observed_at": datetime.now(UTC).isoformat(),
            "information_class": "observed_fact",
            "link_to_event": False,
        },
    ).json()
    assert r["information_class"] == "unverified_report" and r["notes"]


def test_confidence_requires_method_and_future_rejected(analyst):
    r = analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-UAV-1",
            "category": "other",
            "title": "Confidence without method",
            "lat": 29.997,
            "lon": -139.995,
            "observed_at": datetime.now(UTC).isoformat(),
            "confidence": 0.8,
        },
    )
    assert r.status_code == 422
    r = analyst.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-UAV-1",
            "category": "other",
            "title": "Observation in the future",
            "lat": 29.997,
            "lon": -139.995,
            "observed_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert r.status_code == 422


def test_observation_review_workflow(analyst):
    assert analyst.post("/api/observations/OBS-1036/review", json={"decision": "verify"}).status_code == 422
    r = analyst.post(
        "/api/observations/OBS-1036/review", json={"decision": "verify", "reason": "Handheld reading confirmed 70 °C"}
    )
    assert r.status_code == 200 and r.json()["status"] == "Verified"
    assert r.json()["reviews"][-1]["reason"] == "Handheld reading confirmed 70 °C"
    r = analyst.post(
        "/api/observations/OBS-1036/review", json={"decision": "annotate", "reason": "Ticket raised"}
    ).json()
    assert "Ticket raised" in r["analyst_notes"] and r["status"] == "Verified"


def test_duplicate_resolution(analyst):
    r = analyst.post(
        "/api/observations/OBS-1043/duplicate-resolution",
        json={"action": "confirm_duplicate", "reason": "Same technician, second handset"},
    )
    assert r.status_code == 200 and r.json()["status"] == "Dismissed" and r.json()["duplicate_of_id"] == "OBS-1040"
    assert (
        analyst.post(
            "/api/observations/OBS-1031/duplicate-resolution", json={"action": "not_duplicate", "reason": "not flagged"}
        ).status_code
        == 400
    )


def test_timeline_and_gaps_and_export(analyst):
    tl = analyst.get("/api/timeline").json()
    assert tl["items"] and tl["items"] == sorted(tl["items"], key=lambda o: o["observed_at"])
    cam_gaps = [g for g in tl["gaps"] if g["source_id"] == "SRC-CAM-N"]
    assert any(g["ongoing"] for g in cam_gaps) and any(not g["ongoing"] for g in cam_gaps)
    csv = analyst.get("/api/timeline/export", params={"format": "csv", "categories": ["fire_smoke"]})
    assert csv.status_code == 200 and csv.text.startswith("id,observed_at")
    rows = csv.text.strip().splitlines()[1:]
    assert rows and all(",fire_smoke," in r for r in rows)


def test_alert_actions(analyst, viewer):
    items = analyst.get("/api/alerts", params={"status": ["open"]}).json()["items"]
    a = items[0]
    assert viewer.post(f"/api/alerts/{a['id']}/action", json={"action": "acknowledge"}).status_code == 403
    assert analyst.post(f"/api/alerts/{a['id']}/action", json={"action": "dismiss"}).status_code == 422
    r = analyst.post(f"/api/alerts/{a['id']}/action", json={"action": "acknowledge"}).json()
    assert r["status"] == "acknowledged"
    r = analyst.post(f"/api/alerts/{a['id']}/action", json={"action": "escalate", "note": "needs supervisor"}).json()
    assert r["status"] == "escalated" and r["notes"][-1]["text"] == "needs supervisor"


def test_alert_rules_cover_required_types(analyst):
    types = {a["alert_type"] for a in analyst.get("/api/alerts", params={"limit": 200}).json()["items"]}
    assert {
        "stale_source",
        "conflicting_reports",
        "significant_change",
        "sensor_anomaly",
        "possible_duplicate",
        "missing_scheduled_observation",
        "forecast_incomplete_data",
    } <= types


def test_sector_coverage(analyst):
    cov = analyst.get("/api/areas/AREA-COAST/coverage").json()["sectors"]
    assert len(cov) == 3 and any(not s["observed_recently"] for s in cov)


def test_no_unlabelled_synthetic_data(analyst, other_org, db):
    """Acceptance: no simulated record may be presented as live/real data."""
    from sqlalchemy import select

    from app.models import DataSource, Observation, TelemetryReading
    from app.services.adapters import REGISTRY

    for s in db.scalars(select(DataSource)):
        adapter = REGISTRY.get(s.adapter)
        if adapter and adapter.info.simulated:
            assert s.is_simulated, f"{s.id} uses a simulated adapter but is not flagged"
    # system-generated observations (no human author) in the demo org are all flagged simulated
    assert not db.scalars(
        select(Observation.id).where(
            Observation.org_id == "ORG-HARBORLINE",
            Observation.created_by.is_(None),
            Observation.is_simulated.is_(False),
        )
    ).all()
    sim_sources = select(DataSource.id).where(DataSource.is_simulated.is_(True))
    assert not db.scalars(
        select(TelemetryReading.id).where(
            TelemetryReading.data_source_id.in_(sim_sources), TelemetryReading.is_simulated.is_(False)
        )
    ).all()
    # the flags reach the client, which renders SIMULATED badges from them
    assert analyst.get("/api/auth/me").json()["organization"]["is_demo"] is True
    assert other_org.get("/api/auth/me").json()["organization"]["is_demo"] is False
    feats = analyst.get("/api/map/features").json()
    assert feats["observations"] and all(isinstance(o["is_simulated"], bool) for o in feats["observations"])
    srcs = analyst.get("/api/sources").json()
    srcs = srcs["items"] if isinstance(srcs, dict) else srcs
    assert all(isinstance(s["is_simulated"], bool) for s in srcs)
