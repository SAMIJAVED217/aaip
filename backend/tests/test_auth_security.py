"""Authentication, RBAC, organisation isolation, rate limiting, error shape, uploads."""

import io

from PIL import Image


def test_health_is_public(anon):
    r = anon.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] is True


def test_protected_routes_require_session(anon):
    for path in ["/api/dashboard/overview", "/api/observations", "/api/missions", "/api/reports", "/api/audit"]:
        r = anon.get(path)
        assert r.status_code == 401, path
        assert r.json()["error"]["code"] == "not_authenticated"


def test_login_sets_httponly_cookie_and_me(app):
    from fastapi.testclient import TestClient

    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": "supervisor@harborline.demo", "password": "demo-password"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = c.get("/api/auth/me").json()
    assert me["user"]["role_id"] == "supervisor"
    assert "mission:approve" in me["permissions"]
    # bearer token works for API clients too
    token = r.json()["access_token"]
    assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    c.post("/api/auth/logout")


def test_bad_password_and_rate_limit(app):
    from fastapi.testclient import TestClient

    from app.services.ratelimit import limiter

    c = TestClient(app)
    codes = [
        c.post("/api/auth/login", json={"email": "viewer@harborline.demo", "password": "wrong"}).status_code
        for _ in range(11)
    ]
    assert codes[0] == 401
    assert codes[-1] == 429
    limiter.reset()


def test_invalid_token_rejected(app):
    from fastapi.testclient import TestClient

    r = TestClient(app).get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_session"


def test_viewer_is_read_only(viewer):
    assert viewer.get("/api/observations").status_code == 200
    r = viewer.post(
        "/api/observations",
        json={
            "data_source_id": "SRC-FIELD",
            "category": "other",
            "title": "Viewer attempt",
            "lat": 30,
            "lon": -140,
            "observed_at": "2026-01-01T00:00:00Z",
        },
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert viewer.post("/api/forecasts/run", json={"area_id": "AREA-COAST", "risk_type": "flood"}).status_code == 403
    assert viewer.put("/api/settings", json={}).status_code == 403
    assert viewer.get("/api/audit").status_code == 403


def test_analyst_cannot_manage_users_or_settings(analyst):
    assert analyst.get("/api/org/users").status_code == 403
    assert analyst.put("/api/settings", json={"ai": {"allow_external_llm": True}}).status_code == 403


def test_org_isolation(other_org, analyst):
    # Northwind admin cannot read Harborline records by ID (404, not 403 — existence is not revealed)
    for path in [
        "/api/observations/OBS-1031",
        "/api/events/EVT-201",
        "/api/missions/MSN-001",
        "/api/reports/RPT-001",
        "/api/sources/SRC-WX-1",
        "/api/assets/IMG-COAST-T20",
        "/api/comparisons/CMP-COAST-01",
        "/api/assets/IMG-COAST-T20/file",
    ]:
        assert other_org.get(path).status_code == 404, path
    ids = [o["id"] for o in other_org.get("/api/observations").json()["items"]]
    assert ids == ["OBS-NW-1"]
    # and Harborline cannot see Northwind's
    assert analyst.get("/api/observations/OBS-NW-1").status_code == 404
    assert all(o["id"] != "OBS-NW-1" for o in analyst.get("/api/observations", params={"limit": 200}).json()["items"])
    # cross-org write attempts are rejected
    r = other_org.post("/api/alerts/evaluate")
    assert r.status_code == 200
    assert (
        other_org.post(
            "/api/observations",
            json={
                "data_source_id": "SRC-FIELD",
                "category": "other",
                "title": "cross-org write",
                "lat": 30,
                "lon": -140,
                "observed_at": "2026-01-01T00:00:00Z",
            },
        ).status_code
        == 404
    )


def test_error_shapes(analyst):
    r = analyst.get("/api/observations/OBS-DOES-NOT-EXIST")
    assert r.status_code == 404 and set(r.json()["error"]) == {"code", "message", "details"}
    r = analyst.post("/api/observations", json={"title": "x"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "validation_error" and any(d["field"] == "data_source_id" for d in body["details"])


def test_security_headers(analyst):
    r = analyst.get("/api/org")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def _png(w=64, h=48, color=(10, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def test_upload_validation(analyst):
    ok = analyst.post(
        "/api/assets",
        files={"file": ("ok.png", _png(), "image/png")},
        data={"title": "Uploaded test image", "area_id": "AREA-COAST"},
    )
    assert ok.status_code == 201, ok.text
    a = ok.json()
    assert len(a["sha256"]) == 64 and a["is_synthetic"] is False
    assert analyst.get(a["url"]).status_code == 200
    bad = analyst.post(
        "/api/assets",
        files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")},
        data={"title": "Not really an image"},
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "upload_rejected"
    partial_geo = analyst.post(
        "/api/assets", files={"file": ("g.png", _png(), "image/png")}, data={"title": "Bad bounds", "north": "30.1"}
    )
    assert partial_geo.status_code == 422


def test_upload_size_limit(analyst):
    from app.config import get_settings

    s = get_settings()
    old = s.max_upload_mb
    s.max_upload_mb = 0  # anything non-empty is too large
    try:
        r = analyst.post("/api/assets", files={"file": ("big.png", _png(), "image/png")}, data={"title": "Too big"})
        assert r.status_code == 422 and "limit" in r.json()["error"]["message"]
    finally:
        s.max_upload_mb = old


def test_audit_redacts_secrets():
    from app.services.audit import _safe

    assert _safe({"password": "x", "nested": {"api_key": "y", "ok": 1}}) == {
        "password": "[redacted]",
        "nested": {"api_key": "[redacted]", "ok": 1},
    }


def test_production_config_guards():
    import pytest
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="short", cookie_secure=True, simulator_enabled=False)
    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="x" * 40, cookie_secure=True, simulator_enabled=True)
    Settings(environment="production", secret_key="x" * 40, cookie_secure=True, simulator_enabled=False)


def test_cors_origins_parsing(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("AAIP_CORS_ORIGINS", "https://a.example.com, https://b.example.com")
    assert Settings().cors_origins == ["https://a.example.com", "https://b.example.com"]
    monkeypatch.setenv("AAIP_CORS_ORIGINS", '["https://c.example.com"]')
    assert Settings().cors_origins == ["https://c.example.com"]
