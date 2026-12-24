"""FastAPI application entry point (modular monolith)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app import errors
from app.api import routes_admin, routes_analysis, routes_auth, routes_ingest, routes_intel, routes_missions, routes_ops
from app.config import get_settings
from app.db import engine

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    sim = None
    if settings.simulator_enabled and settings.environment != "test":
        from app.services.simulator import SimulatorThread

        sim = SimulatorThread()
        sim.start()
        logging.getLogger("aaip").info("Synthetic-data simulator started (interval %ss)", settings.simulator_interval_s)
    yield
    if sim:
        sim.stop()


app = FastAPI(
    title=f"{settings.app_name} API",
    version=settings.app_version,
    description=(
        "REST API for the aerial intelligence MVP. All demo data is synthetic and fictional. "
        "Authenticate with POST /api/auth/login (sets an httpOnly cookie, also returns a bearer token). "
        'Errors use the shape {"error": {"code", "message", "details"}}.'
    ),
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
errors.install(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if settings.cookie_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


for r in (routes_auth, routes_ops, routes_ingest, routes_intel, routes_missions, routes_analysis, routes_admin):
    app.include_router(r.router)


@app.get("/api/health", tags=["meta"], summary="Liveness/readiness (no auth)")
def health():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "version": settings.app_version,
        "environment": settings.environment,
        "app": settings.app_short_name,
    }
