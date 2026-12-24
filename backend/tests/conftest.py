"""Test fixtures: a dedicated PostGIS database rebuilt through Alembic and seeded once per session."""

from __future__ import annotations

import os
import tempfile

os.environ["AAIP_ENVIRONMENT"] = "test"
os.environ["AAIP_DATABASE_URL"] = os.environ.get(
    "AAIP_TEST_DATABASE_URL", "postgresql+psycopg://aaip:aaip_dev_password@localhost:5432/aaip_test"
)
os.environ["AAIP_SIMULATOR_ENABLED"] = "false"
os.environ["AAIP_STORAGE_DIR"] = tempfile.mkdtemp(prefix="aaip-test-storage-")
os.environ["AAIP_RATE_LIMIT_ENABLED"] = "true"
os.environ["AAIP_LLM_PROVIDER"] = "none"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PASSWORD = "demo-password"


@pytest.fixture(scope="session", autouse=True)
def database():
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.downgrade(cfg, "base")  # proves downgrade works on a populated schema
    command.upgrade(cfg, "head")  # proves migrations build the full schema
    from app.db import SessionLocal
    from app.seed import secure_site
    from app.seed.scenario import seed

    with SessionLocal() as db:
        seed(db)
        secure_site.seed(db)
    yield


@pytest.fixture(scope="session")
def app():
    from app.main import app as fastapi_app

    return fastapi_app


def _login(app, email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="session")
def analyst(app):
    return _login(app, "analyst@harborline.demo")


@pytest.fixture(scope="session")
def operator(app):
    return _login(app, "operator@harborline.demo")


@pytest.fixture(scope="session")
def supervisor(app):
    return _login(app, "supervisor@harborline.demo")


@pytest.fixture(scope="session")
def admin(app):
    return _login(app, "admin@harborline.demo")


@pytest.fixture(scope="session")
def viewer(app):
    return _login(app, "viewer@harborline.demo")


@pytest.fixture(scope="session")
def other_org(app):
    return _login(app, "admin@northwind.demo")


@pytest.fixture
def anon(app):
    return TestClient(app)


@pytest.fixture
def db():
    from app.db import SessionLocal

    with SessionLocal() as s:
        yield s
