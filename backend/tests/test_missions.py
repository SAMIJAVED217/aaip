"""Mission wizard validation, planning simulator via API, lifecycle and separation of duties."""

from datetime import UTC, datetime, timedelta


def _payload(**over):
    p = {
        "name": "Test inspection",
        "objective_type": "infrastructure_inspection",
        "objective": "Inspect the seawall service road for standing water",
        "area_id": "AREA-COAST",
        "planned_start": (datetime.now(UTC) + timedelta(hours=3)).isoformat(),
        "aircraft_id": "UAV-001",
        "constraints": {
            "max_flight_minutes": 30,
            "battery_reserve_pct": 25,
            "max_wind_mps": 10,
            "altitude_m": 60,
            "sidelap_pct": 30,
            "no_precipitation": True,
        },
        "required_coverage_pct": 90,
        "reviewer_id": "USR-SUPER",
    }
    p.update(over)
    return p


def test_wizard_validation(operator):
    bad_reserve = _payload(constraints={**_payload()["constraints"], "battery_reserve_pct": 5})
    r = operator.post("/api/missions", json=bad_reserve)
    assert r.status_code == 422 and any("battery_reserve_pct" in d["field"] for d in r.json()["error"]["details"])
    assert (
        operator.post("/api/missions", json=_payload(objective="Engage and strike the target vehicle")).status_code
        == 422
    )
    assert operator.post("/api/missions", json=_payload(area_id="AREA-RZ-SWY")).status_code == 422
    assert (
        operator.post(
            "/api/missions", json=_payload(constraints={**_payload()["constraints"], "max_flight_minutes": 90})
        ).status_code
        == 422
    )
    assert operator.post("/api/missions", json=_payload(reviewer_id="USR-OPS")).status_code == 422
    assert operator.post("/api/missions", json=_payload(objective_type="surveillance")).status_code == 422


def test_create_compares_routes_with_assumptions(operator):
    r = operator.post("/api/missions", json=_payload(name="Route comparison mission"))
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "Draft" and len(m["routes"]) >= 4
    patterns = {x["pattern"] for x in m["routes"]}
    assert {"lawnmower_ew", "lawnmower_ns", "perimeter", "split_2"} <= patterns
    for route in m["routes"]:
        mt = route["metrics"]
        for k in ("distance_m", "duration_min", "battery_used_pct", "coverage_pct", "gap_count", "reserve_ok"):
            assert k in mt
        assert mt["battery_range_pct"][0] <= mt["battery_used_pct"] <= mt["battery_range_pct"][1]
        assert any("Swath width" in a for a in route["assumptions"])
        assert any("synthetic" in a for a in route["assumptions"])
    rec = [x for x in m["routes"] if x["recommended"]]
    assert len(rec) == 1 and rec[0]["id"] == m["selected_route_id"] and "recommendation_reason" in rec[0]["metrics"]
    assert m["checklist"]["banner"].startswith("TEMPLATE")
    assert len(m["checklist"]["sections"]) == 8
    assert "SIMULATION ONLY" in m["disclaimer"]


def test_lifecycle_with_separation_of_duties(operator, supervisor, analyst):
    m = operator.post("/api/missions", json=_payload(name="Lifecycle mission")).json()
    mid = m["id"]
    # cannot start a simulation from Draft (state machine) or approve at all (permission)
    r = operator.post(f"/api/missions/{mid}/transition", json={"action": "start_simulation"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    r = operator.post(f"/api/missions/{mid}/transition", json={"action": "approve"})
    assert r.status_code == 403  # operator lacks mission:approve
    assert (
        operator.post(f"/api/missions/{mid}/transition", json={"action": "submit"}).json()["status"]
        == "Awaiting Review"
    )
    assert operator.patch(f"/api/missions/{mid}", json={"name": "edit after submit"}).status_code == 409
    # supervisor rejects with reason, operator resubmits
    assert supervisor.post(f"/api/missions/{mid}/transition", json={"action": "reject"}).status_code == 422
    r = supervisor.post(f"/api/missions/{mid}/transition", json={"action": "reject", "note": "Raise altitude"}).json()
    assert r["status"] == "Draft" and r["review_note"] == "Raise altitude"
    r = operator.patch(
        f"/api/missions/{mid}", json={"constraints": {**_payload()["constraints"], "altitude_m": 80}}
    ).json()
    assert r["constraints"]["altitude_m"] == 80 and r["routes"]
    operator.post(f"/api/missions/{mid}/transition", json={"action": "submit"})
    r = supervisor.post(f"/api/missions/{mid}/transition", json={"action": "approve", "note": "ok"}).json()
    assert r["status"] == "Approved" and r["approved_by"] == "USR-SUPER"
    r = operator.post(f"/api/missions/{mid}/transition", json={"action": "start_simulation"}).json()
    assert r["status"] == "Simulated In Progress" and r["simulation"]["active"]
    assert operator.post(f"/api/missions/{mid}/transition", json={"action": "complete"}).status_code == 409
    # fast-forward the simulated clock
    from app.db import SessionLocal
    from app.models import Mission

    with SessionLocal() as db:
        mm = db.get(Mission, mid)
        mm.simulation = {**mm.simulation, "started_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat()}
        db.commit()
    sim = operator.get(f"/api/missions/{mid}/simulation").json()
    assert sim["finished"] and sim["progress"] == 1.0 and "SIMULATED" in sim["label"]
    r = operator.post(f"/api/missions/{mid}/transition", json={"action": "complete"}).json()
    assert r["status"] == "Completed" and r["summary"]["label"].endswith("SIMULATION")
    # report generation moves mission to Report Generated
    rep = analyst.post(
        "/api/reports",
        json={
            "title": "Lifecycle mission report",
            "area_id": "AREA-COAST",
            "period_start": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
            "period_end": datetime.now(UTC).isoformat(),
            "mission_ids": [mid],
        },
    )
    assert rep.status_code == 201
    final = operator.get(f"/api/missions/{mid}").json()
    assert final["status"] == "Report Generated" and final["report_id"] == rep.json()["id"]
    actions = [h["action"] for h in final["history"]]
    for a in (
        "mission.create",
        "mission.submit",
        "mission.reject",
        "mission.approve",
        "mission.start_simulation",
        "mission.complete",
        "mission.report_generated",
    ):
        assert a in actions


def test_author_cannot_approve_own_plan(supervisor):
    m = supervisor.post("/api/missions", json=_payload(name="Supervisor-authored", reviewer_id=None))
    # supervisors lack mission:edit, so they cannot author at all
    assert m.status_code == 403


def test_infeasible_route_cannot_be_selected(operator):
    m = operator.post(
        "/api/missions",
        json=_payload(
            name="Tight reserve",
            aircraft_id="UAV-002",
            area_id="AREA-SOLAR",
            constraints={**_payload()["constraints"], "battery_reserve_pct": 60},
        ),
    ).json()
    infeasible = [r for r in m["routes"] if not r["feasible"]]
    assert infeasible
    r = operator.post(f"/api/missions/{m['id']}/routes/{infeasible[0]['id']}/select")
    assert r.status_code == 422 and r.json()["error"]["code"] == "infeasible_route"


def test_checklist_edit_and_cancel(operator, viewer):
    m = operator.post("/api/missions", json=_payload(name="Checklist mission")).json()
    cl = m["checklist"]
    cl["sections"][0]["items"][0]["checked"] = True
    cl["sections"][0]["items"].append({"text": "Custom site-specific check", "checked": False})
    r = operator.put(f"/api/missions/{m['id']}/checklist", json={"sections": cl["sections"]})
    assert r.status_code == 200 and r.json()["sections"][0]["items"][-1]["text"] == "Custom site-specific check"
    assert viewer.put(f"/api/missions/{m['id']}/checklist", json={"sections": cl["sections"]}).status_code == 403
    assert operator.post(f"/api/missions/{m['id']}/transition", json={"action": "cancel"}).status_code == 422
    r = operator.post(f"/api/missions/{m['id']}/transition", json={"action": "cancel", "note": "Weather window closed"})
    assert r.json()["status"] == "Cancelled"


def test_seeded_mission_states(analyst):
    ms = {m["id"]: m for m in analyst.get("/api/missions").json()}
    assert ms["MSN-001"]["status"] == "Report Generated"
    assert ms["MSN-002"]["status"] == "Simulated In Progress"
    assert ms["MSN-003"]["status"] == "Awaiting Review"
