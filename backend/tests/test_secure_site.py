"""The secure-site demo: separate from the main demo, and its story is backed by computed results."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import _login


@pytest.fixture(scope="module")
def depot(app) -> TestClient:
    return _login(app, "analyst@ridgeline.demo")


def test_comparisons_support_the_story(depot):
    found = {c["id"]: c for c in depot.get("/api/comparisons").json()}
    assert set(found) == {"CMP-RL-PERIM", "CMP-RL-YARD", "CMP-RL-CORE"}
    assert found["CMP-RL-CORE"]["finding_count"] == 0
    assert found["CMP-RL-YARD"]["finding_count"] >= 1
    # two vehicles and the fence gap
    assert found["CMP-RL-PERIM"]["finding_count"] >= 3


def test_conflicting_fence_reports_raise_an_alert(depot):
    body = depot.get("/api/alerts").json()
    titles = [a["title"] for a in body["items"]]
    assert any("Conflicting reports" in t and "south fence" in t for t in titles)


def test_mission_waits_for_approval_with_usable_routes(depot):
    m = depot.get("/api/missions/MSN-RL-1").json()
    assert m["status"] == "Awaiting Review"
    assert m["routes"]


def test_depot_is_isolated_from_the_main_demo(depot, analyst):
    assert analyst.get("/api/missions/MSN-RL-1").status_code == 404
    assert depot.get("/api/missions/MSN-001").status_code == 404
    assert depot.get("/api/map/basemap").content != analyst.get("/api/map/basemap").content


def test_replaced_pictures_are_not_served_from_the_browser_cache(depot, analyst):
    for url in ("/api/map/basemap", "/api/assets/IMG-RL-PERIM-B/file", "/api/assets/IMG-RL-PERIM-B/thumb"):
        first = depot.get(url)
        assert first.headers["cache-control"] == "private, no-cache"
        assert depot.get(url, headers={"If-None-Match": first.headers["etag"]}).status_code == 304
    # another organisation's saved copy must not be accepted as current
    other = analyst.get("/api/map/basemap", headers={"If-None-Match": depot.get("/api/map/basemap").headers["etag"]})
    assert other.status_code == 200
