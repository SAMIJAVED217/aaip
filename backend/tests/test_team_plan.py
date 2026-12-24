"""Missions planned for several drones: solver job, storage, approval, simulation and the 3D MAPF Solver."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

from tests.test_missions import _payload


def _wait(client, url: str) -> tuple[dict, list]:
    events, after, end = [], 0, time.monotonic() + 60
    while time.monotonic() < end:
        r = client.get(url, params={"after": after})
        assert r.status_code == 200, r.text
        body = r.json()
        events += body["events"]
        after = body["next"]
        if body["status"] != "running":
            return body, events
        time.sleep(0.1)
    raise AssertionError("the solver did not finish in time")


def _plan(client, mission: str, ids: list[str]) -> tuple[dict, list]:
    r = client.post(f"/api/missions/{mission}/team-plan", json={"aircraft_ids": ids})
    assert r.status_code == 202, r.text
    return _wait(client, f"/api/missions/{mission}/team-plan/{r.json()['id']}")


@pytest.fixture(scope="module")
def fleet(operator):
    return [a["id"] for a in operator.get("/api/aircraft").json() if a["airframe"] == "multirotor"][:3]


@pytest.fixture(scope="module")
def planned(operator, fleet):
    m = operator.post("/api/missions", json=_payload(name="Team mission", aircraft_id=fleet[0])).json()
    body, events = _plan(operator, m["id"], fleet)
    assert body["status"] == "done", body
    return operator.get(f"/api/missions/{m['id']}").json(), body, events


def test_team_plan_is_stored_as_a_checked_route(planned, fleet):
    m, body, events = planned
    route = next(r for r in m["routes"] if r["pattern"] == "team")
    assert route["id"] == body["result"]["route_id"] and not route["recommended"]
    assert m["selected_route_id"] != route["id"]  # a person has to choose it
    team = route["metrics"]["team"]
    assert [d["aircraft_id"] for d in team["drones"]] == fleet
    assert team["min_separation_m"] is None or team["min_separation_m"] >= team["sep_h_m"] - 0.1
    assert route["metrics"]["checks"]["separation"] and route["metrics"]["coverage_pct"] > 80
    singles = [
        r["metrics"]["duration_min"] for r in m["routes"] if r["pattern"].startswith("lawnmower") and r["feasible"]
    ]
    assert not singles or route["metrics"]["duration_min"] < min(singles)
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "grid" and {"assigned", "searched", "checked"} <= set(kinds)
    a = m["area"]["boundary"]["coordinates"][0]
    lats = [c[1] for c in a]
    for d in team["drones"]:
        assert all(min(lats) - 0.02 < w[1] < max(lats) + 0.02 for w in d["path"])


def test_team_plan_goes_through_review_and_simulates_every_drone(planned, operator, supervisor, fleet):
    from app.db import SessionLocal
    from app.models import Mission

    m, body, _ = planned
    route = next(r for r in m["routes"] if r["pattern"] == "team")
    if not route["feasible"]:
        pytest.skip("sample weather forbids flying")
    mid = m["id"]
    assert operator.post(f"/api/missions/{mid}/routes/{route['id']}/select").status_code == 200
    assert operator.post(f"/api/missions/{mid}/transition", json={"action": "submit"}).status_code == 200
    late = operator.post(f"/api/missions/{mid}/team-plan", json={"aircraft_ids": fleet})
    assert late.status_code == 409  # no replanning behind the reviewer's back
    assert supervisor.post(f"/api/missions/{mid}/transition", json={"action": "approve"}).status_code == 200
    assert operator.post(f"/api/missions/{mid}/transition", json={"action": "start_simulation"}).status_code == 200
    st = operator.get(f"/api/missions/{mid}/simulation").json()
    assert {d["aircraft_id"] for d in st["drones"]} == set(fleet)
    with SessionLocal() as db:
        x = db.get(Mission, mid)
        x.simulation = {**x.simulation, "started_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat()}
        db.commit()
    done = operator.get(f"/api/missions/{mid}/simulation").json()
    assert done["finished"] and all(d["finished"] and d["alt_m"] == 0 for d in done["drones"])
    out = operator.post(f"/api/missions/{mid}/transition", json={"action": "complete"})
    assert out.status_code == 200, out.text
    assert out.json()["summary"]["aircraft"].count(",") == 2
    for q in ("Explain the battery estimate", "Compare the candidate routes"):
        assert operator.post("/api/assistant/query", json={"message": q, "mission_id": mid}).status_code == 200


def test_recomputing_routes_drops_an_outdated_team_plan(operator, fleet):
    m = operator.post("/api/missions", json=_payload(name="Outdated team", aircraft_id=fleet[0])).json()
    assert _plan(operator, m["id"], fleet[:2])[0]["status"] == "done"
    again = operator.post(f"/api/missions/{m['id']}/routes/compute").json()
    assert all(r["pattern"] != "team" for r in again["routes"])


def test_team_requests_are_checked(operator, viewer, other_org, fleet):
    everyone = operator.get("/api/aircraft").json()
    fixed = next(a["id"] for a in everyone if a["airframe"] == "fixed_wing")
    m = operator.post("/api/missions", json=_payload(name="Checks", aircraft_id=fleet[0])).json()
    url = f"/api/missions/{m['id']}/team-plan"
    assert operator.post(url, json={"aircraft_ids": [fleet[0]]}).status_code == 422
    assert operator.post(url, json={"aircraft_ids": [fleet[0], fleet[0]]}).status_code == 422
    assert operator.post(url, json={"aircraft_ids": fleet[1:3]}).status_code == 422
    assert operator.post(url, json={"aircraft_ids": [fleet[0], "PATROL-1"]}).status_code == 404
    assert viewer.post(url, json={"aircraft_ids": fleet}).status_code == 403
    assert other_org.post(url, json={"aircraft_ids": fleet}).status_code in (403, 404)
    body, _ = _plan(operator, m["id"], [fleet[0], fixed])
    assert body["status"] == "failed" and "fixed-wing" in body["error"]


@pytest.mark.parametrize(
    "scenario,n", [("town", 6), ("busy", 6), ("site", 2), ("crossing", 6), ("busy", 80), ("site", 80)]
)
def test_solver_lab(operator, viewer, other_org, scenario, n):
    assert viewer.post("/api/solver-lab", json={"scenario": scenario}).status_code == 403
    r = operator.post("/api/solver-lab", json={"scenario": scenario, "drones": n, "seed": 1})
    assert r.status_code == 202, r.text
    url = f"/api/solver-lab/{r.json()['id']}"
    body, events = _wait(operator, url)
    assert body["status"] == "done" and body["result"]["check"]["ok"]
    assert events[0]["kind"] == "scene" and len(body["result"]["drones"]) == n
    assert other_org.get(url).status_code in (403, 404)


def test_lab_limits(operator):
    for lab in ({"scenario": "busy", "drones": 81}, {"scenario": "busy", "drones": 9, "method": "ilp"}):
        assert operator.post("/api/solver-lab", json=lab).status_code == 422


def test_lab_shows_conflicts_when_drones_ignore_each_other(operator):
    r = operator.post("/api/solver-lab", json={"scenario": "town", "drones": 8, "method": "independent"})
    body, _ = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
    assert body["result"]["check"]["conflicts"] > 0


def test_lab_plans_all_at_once_and_observes(operator):
    for lab in ({"scenario": "town", "drones": 3}, {"scenario": "busy", "drones": 4, "seed": 1}):
        r = operator.post("/api/solver-lab", json={**lab, "method": "ilp"})
        body, events = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
        assert body["result"]["check"]["ok"] and body["result"]["proven_optimal"]
        assert any(e["kind"] == "ilp" and e["variables"] > 0 for e in events)
    r = operator.post("/api/solver-lab", json={"scenario": "observe", "drones": 6, "rounds": 2})
    body, events = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
    out = body["result"]
    assert out["check"]["ok"] and out["observe"]["coverage_pct"] > 90 and len(out["observe"]["posts"]) == 12
    assert sum(e["kind"] == "trip" for e in events) == 3
    for bad in (
        {"scenario": "site", "method": "ilp"},
        {**lab, "method": "ilp", "drones": 9},
        {**lab, "scenario": "observe", "rounds": 9},
    ):
        assert operator.post("/api/solver-lab", json={**lab, **bad}).status_code == 422


def test_lab_plans_city_deliveries(operator):
    city = {"scenario": "city", "drones": 30, "seed": 2, "zones": 3}
    r = operator.post("/api/solver-lab", json={**city, "method": "dtapp"})
    body, events = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
    assert body["status"] == "done", body
    res, scene = body["result"], events[0]["scene"]
    assert res["check"]["ok"] and res["check"]["min_separation_m"] >= scene["gap_m"] - 0.01
    assert len(scene["zones"]) == len(scene["hubs"]) == 3 and len(res["drones"]) == 30
    assert res["city"]["total_time_s"] > res["duration_s"] and [e for e in events if e["kind"] == "repair"]
    r = operator.post("/api/solver-lab", json={**city, "drones": 60, "method": "independent"})
    body, _ = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
    assert body["result"]["check"]["conflicts"] > 0
    for bad in ({"method": "sipp"}, {"method": "dtapp", "drones": 101}, {"method": "pp", "scenario": "town"}):
        assert operator.post("/api/solver-lab", json={**city, **bad}).status_code == 422


@pytest.mark.parametrize("scenario,n", [("busy", 6), ("town", 30), ("site", 6), ("observe", 6), ("observe", 20)])
def test_lab_repairs_conflicts_in_the_other_missions(operator, scenario, n):
    lab = {"scenario": scenario, "drones": n, "seed": 1, "method": "dtapp"}
    r = operator.post("/api/solver-lab", json=lab)
    assert r.status_code == 202, r.text
    body, events = _wait(operator, f"/api/solver-lab/{r.json()['id']}")
    assert body["status"] == "done", body
    res, steps = body["result"], [e for e in events if e["kind"] == "repair"]
    assert res["check"]["ok"] and len(res["drones"]) == n
    assert steps[0]["conflicts"] == res["repair"]["first_conflicts"] > 0 and steps[-1]["conflicts"] == 0
    assert operator.post("/api/solver-lab", json={**lab, "scenario": "crossing"}).status_code == 422
