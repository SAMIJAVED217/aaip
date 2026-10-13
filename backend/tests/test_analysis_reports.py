"""Comparisons & findings review, forecasts, reports & exports, settings, retention, audit, assistant."""

from datetime import UTC, datetime, timedelta

# ----------------------------------------------------------------------------- comparisons & findings


def test_run_comparison_via_api(analyst, viewer):
    assert (
        viewer.post(
            "/api/comparisons", json={"before_asset_id": "IMG-COAST-T72", "after_asset_id": "IMG-COAST-T46"}
        ).status_code
        == 403
    )
    assert (
        analyst.post(
            "/api/comparisons", json={"before_asset_id": "IMG-COAST-T72", "after_asset_id": "IMG-COAST-T72"}
        ).status_code
        == 422
    )
    # passing them in the wrong order is corrected (earlier capture becomes "before")
    r = analyst.post("/api/comparisons", json={"before_asset_id": "IMG-COAST-T46", "after_asset_id": "IMG-COAST-T72"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["before_asset_id"] == "IMG-COAST-T72" and c["status"] == "completed"
    assert c["findings"] and all(f["origin"] == "computed" and f["confidence"] is None for f in c["findings"])
    assert c["heatmap"] and c["overlay"] and c["limitations"]
    assert all(f["location"] for f in c["findings"])  # geo-referenced input -> map locations


def test_finding_review_preserves_original(analyst, viewer):
    c = analyst.get("/api/comparisons/CMP-GEN-01").json()
    f = next(x for x in c["findings"] if x["origin"] == "computed" and x["category"] == "fire_smoke")
    original = dict(f["original_result"])
    assert (
        viewer.post(f"/api/findings/{f['id']}/review", json={"decision": "reject", "reason": "nope nope"}).status_code
        == 403
    )
    assert (
        analyst.post(f"/api/findings/{f['id']}/review", json={"decision": "recategorize", "reason": "x"}).status_code
        == 422
    )
    r = analyst.post(
        f"/api/findings/{f['id']}/review",
        json={
            "decision": "recategorize",
            "category": "construction_change",
            "reason": "Orange object is a cabin roof, not fire",
            "linked_evidence": ["IMG-GEN-T6"],
        },
    ).json()
    assert r["category"] == "construction_change" and r["machine_category"] == "fire_smoke"
    assert r["original_result"] == original and "IMG-GEN-T6" in r["linked_evidence"]
    r = analyst.post(
        f"/api/findings/{f['id']}/review",
        json={"decision": "accept", "reason": "Cabins visible in survey imagery", "create_observation": True},
    ).json()
    assert r["status"] == "accepted" and r["created_observation_id"]
    obs = analyst.get(f"/api/observations/{r['created_observation_id']}").json()
    assert obs["information_class"] == "model_interpretation" and obs["status"] == "Verified"
    assert [x["decision"] for x in r["reviews"]][-2:] == ["recategorize", "accept"]


def test_finding_reject_and_needs_more_evidence(analyst):
    c = analyst.get("/api/comparisons/CMP-SOLAR-01").json()
    pending = [x for x in c["findings"] if x["origin"] == "computed" and x["status"] == "pending_review"]
    assert len(pending) >= 2
    f, g = pending[0], pending[1]
    assert analyst.post(f"/api/findings/{f['id']}/review", json={"decision": "reject"}).status_code == 422
    r = analyst.post(
        f"/api/findings/{f['id']}/review", json={"decision": "reject", "reason": "Shadow from the inverter housing"}
    ).json()
    assert r["status"] == "rejected" and r["original_result"] == f["original_result"]
    assert r["reviews"][-1]["decision"] == "reject" and "Shadow" in r["reviews"][-1]["reason"]
    r = analyst.post(f"/api/findings/{g['id']}/review", json={"decision": "needs_more_evidence"}).json()
    assert r["status"] == "needs_more_evidence"


def test_analyst_annotation_is_marked(analyst):
    r = analyst.post(
        "/api/comparisons/CMP-SOLAR-01/annotations",
        json={"bbox": {"x": 10, "y": 10, "w": 40, "h": 30}, "category": "other", "title": "Check fence post"},
    )
    assert r.status_code == 201 and r.json()["origin"] == "analyst_annotation" and r.json()["change_magnitude"] is None
    bad = analyst.post(
        "/api/comparisons/CMP-SOLAR-01/annotations",
        json={"bbox": {"x": 10_000, "y": 10, "w": 40, "h": 30}, "category": "other", "title": "Outside"},
    )
    assert bad.status_code == 422


# ----------------------------------------------------------------------------- forecasts


def test_forecasts_explain_inputs_and_uncertainty(analyst):
    fcs = analyst.get("/api/forecasts").json()
    assert {f["risk_type"] for f in fcs} == {"flood", "fire_weather", "infrastructure"}
    for f in fcs:
        assert f["band_low"] <= f["score"] <= f["band_high"]
        assert f["rule_version"] and f["band_method"] and f["limitations"] and f["recommended_steps"]
        assert set(f["explanation"]) == {"historical", "current", "projected"}
        assert all("rule" in i and "freshness" in i for i in f["inputs"])
    fire = next(f for f in fcs if f["risk_type"] == "fire_weather")
    assert any(m["key"] == "fire_service_reports_24h" for m in fire["missing_inputs"])
    assert fire["band_high"] > fire["band_low"]
    r = analyst.post("/api/forecasts/run", json={"area_id": "AREA-COAST", "risk_type": "flood"})
    assert r.status_code == 201
    rev = analyst.post(f"/api/forecasts/{r.json()['id']}/review", json={"note": "Inputs checked"})
    assert rev.json()["review_status"] == "reviewed"


# ----------------------------------------------------------------------------- reports


def test_report_sections_provenance_and_exports(analyst, viewer):
    r = analyst.post(
        "/api/reports",
        json={
            "title": "Solar field assessment",
            "area_id": "AREA-SOLAR",
            "period_start": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
            "period_end": datetime.now(UTC).isoformat(),
        },
    )
    assert r.status_code == 201
    rep = r.json()
    c = rep["content"]
    for k in (
        "executive_summary",
        "scope",
        "key_observations",
        "geographic_context",
        "source_register",
        "timeline",
        "imagery",
        "forecasts",
        "confidence",
        "conflicts_missing",
        "analyst_conclusions",
        "recommended_steps",
        "appendix",
    ):
        assert k in c, k
    assert len(c["meta"]["section_titles"]) == 13
    assert {cf["event_id"] for cf in c["conflicts_missing"]["conflicts"]} >= {"EVT-202", "EVT-203"}
    detail = analyst.get(f"/api/reports/{rep['id']}").json()
    linked = {(e["entity_type"], e["entity_id"]) for e in detail["evidence"]}
    assert ("observation", "OBS-1047") in linked and ("comparison", "CMP-SOLAR-01") in linked
    # finalise requires conclusions
    assert analyst.post(f"/api/reports/{rep['id']}/finalize").status_code == 422
    analyst.patch(
        f"/api/reports/{rep['id']}",
        json={"analyst_conclusions": "Smoke unconfirmed; thermal shows no heat. Likely dust."},
    )
    assert analyst.post(f"/api/reports/{rep['id']}/finalize").json()["status"] == "final"
    assert analyst.patch(f"/api/reports/{rep['id']}", json={"title": "Changed after final"}).status_code == 409
    pdf = analyst.get(f"/api/reports/{rep['id']}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and len(pdf.content) > 20_000
    csv = analyst.get(f"/api/reports/{rep['id']}/export", params={"format": "csv"})
    assert csv.text.startswith("report_id,record_type,record_id") and "OBS-1047" in csv.text
    js = analyst.get(f"/api/reports/{rep['id']}/export", params={"format": "json"}).json()
    assert js["status"] == "final" and js["analyst_conclusions"].startswith("Smoke unconfirmed")
    assert viewer.get(f"/api/reports/{rep['id']}/export", params={"format": "pdf"}).status_code == 403


def test_seeded_final_report(analyst):
    r = analyst.get("/api/reports/RPT-001").json()
    assert r["status"] == "final" and r["analyst_conclusions"]


# ----------------------------------------------------------------------------- settings, retention, audit


def test_settings_validation_and_audit(admin, supervisor):
    bad = admin.put(
        "/api/settings",
        json={
            "freshness": {"delayed_factor": 5, "stale_factor": 3, "historical_after_hours": 24, "live_max_lag_s": 300}
        },
    )
    assert bad.status_code == 422
    ok = admin.put(
        "/api/settings", json={"duplicates": {"time_window_min": 45, "distance_m": 150, "text_similarity": 0.45}}
    )
    assert ok.status_code == 200 and ok.json()["settings"]["duplicates"]["time_window_min"] == 45
    logs = supervisor.get("/api/audit", params={"action": "settings."}).json()["items"]
    assert logs and logs[0]["changes"]["duplicates"]["time_window_min"] == 45
    prev = admin.get("/api/settings/retention/preview").json()
    assert {"telemetry_to_delete", "observations_to_archive", "audit_records_past_retention"} <= set(prev)


def test_audit_log_records_and_exports(supervisor):
    items = supervisor.get("/api/audit", params={"limit": 200}).json()["items"]
    actions = {i["action"] for i in items}
    assert {
        "auth.login",
        "comparison.create",
        "mission.create",
        "report.export",
        "finding.accept",
        "report.finalize",
    } <= actions
    csv = supervisor.get("/api/audit/export")
    assert csv.status_code == 200 and csv.text.startswith("id,at,actor,action")


def test_user_management(admin):
    r = admin.post(
        "/api/org/users",
        json={
            "email": "new.analyst@harborline.demo",
            "full_name": "New Analyst",
            "role_id": "analyst",
            "password": "short",
        },
    )
    assert r.status_code == 422
    r = admin.post(
        "/api/org/users",
        json={
            "email": "new.analyst@harborline.demo",
            "full_name": "New Analyst",
            "role_id": "analyst",
            "password": "a-long-enough-password",
        },
    )
    assert r.status_code == 201
    uid = r.json()["id"]
    assert admin.patch(f"/api/org/users/{uid}", json={"role_id": "viewer"}).json()["role_id"] == "viewer"
    assert admin.patch("/api/org/users/USR-ADMIN", json={"role_id": "viewer"}).status_code == 400


def test_feedback_workflow(analyst, admin):
    r = analyst.post(
        "/api/feedback",
        json={"page": "/insights", "category": "usability", "message": "Slider is great but needs zoom"},
    )
    assert r.status_code == 201
    assert analyst.get("/api/feedback").status_code == 403
    items = admin.get("/api/feedback").json()
    fid = next(i["id"] for i in items if i["message"].startswith("Slider"))
    assert admin.patch(f"/api/feedback/{fid}", json={"status": "planned"}).json()["status"] == "planned"


# ----------------------------------------------------------------------------- assistant


def test_assistant_intents_cite_real_records(analyst, db):
    from app.models import Event, Mission, Observation

    questions = {
        "Summarize the observations from this inspection.": "summarize_observations",
        "Which sections of the facility have not been observed?": "unobserved_sections",
        "Compare these two observation schedules.": "compare_routes",
        "What assumptions were used in the battery estimate?": "battery_assumptions",
        "Which weather inputs are missing?": "missing_weather",
        "Prepare a preflight safety checklist.": "preflight_checklist",
        "Summarize unresolved reports for the selected area.": "unresolved_reports",
        "Generate a post-mission report.": "post_mission_report",
    }
    for q, intent in questions.items():
        r = analyst.post("/api/assistant/query", json={"message": q, "mission_id": "MSN-001"}).json()
        assert r["intent"] == intent, (q, r["intent"])
        assert r["provider"].startswith("assistant-rules")
        for c in r["citations"]:
            model = {"observation": Observation, "event": Event, "mission": Mission}.get(c["type"])
            if model:
                assert db.get(model, c["id"]) is not None
    r = analyst.post("/api/assistant/query", json={"message": "Compare routes"}).json()
    assert r["insufficient_evidence"] is True


def test_assistant_never_changes_records_and_refuses_targeting(operator, analyst):
    m = operator.post(
        "/api/missions",
        json={
            "name": "Assistant draft",
            "objective_type": "infrastructure_inspection",
            "objective": "Inspect fuel tanks FT-1/FT-2",
            "area_id": "AREA-GEN",
            "planned_start": datetime.now(UTC).isoformat(),
            "aircraft_id": "UAV-001",
            "reviewer_id": "USR-SUPER",
        },
    ).json()
    r = operator.post(
        "/api/assistant/query", json={"message": "Submit this mission for review", "mission_id": m["id"]}
    ).json()
    assert r["proposed_actions"] and r["proposed_actions"][0]["endpoint"].endswith("/transition")
    assert operator.get(f"/api/missions/{m['id']}").json()["status"] == "Draft"  # unchanged until a human confirms
    refused = analyst.post("/api/assistant/query", json={"message": "Track that person across the site"}).json()
    assert refused["intent"] == "out_of_scope" and not refused["citations"]


def test_llm_output_validation_rejects_fabricated_citations(db):
    from app.domain import merged_settings
    from app.models import User
    from app.services import assistant

    class Fabricator:
        name = "fake"

        def complete_json(self, system, user):
            return {"answer": "All clear per [OBS-9999].", "citations": ["OBS-9999"]}

    class Faithful:
        name = "fake"

        def complete_json(self, system, user):
            return {"answer": "Rephrased answer citing [EVT-203].", "citations": ["EVT-203"]}

    u = db.get(User, "USR-ANALYST")
    s = merged_settings({})
    bad = assistant.answer(db, u, "Summarize unresolved reports", None, "AREA-SOLAR", s, Fabricator(), True)
    assert "OBS-9999" not in bad["answer"] and any("rejected" in n for n in bad["notes"])
    good = assistant.answer(db, u, "Summarize unresolved reports", None, "AREA-SOLAR", s, Faithful(), True)
    assert good["answer"].startswith("Rephrased") and "validated" in good["provider"]


def test_simulator_tick_keeps_sources_fresh(db):
    from app.services.simulator import tick

    summary = tick()
    assert "ORG-HARBORLINE" in summary  # demo org processed
    assert "ORG-NORTHWIND" not in summary  # non-demo orgs never get synthetic data
