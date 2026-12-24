# Aegis Aerial Intelligence Platform (AAIP) — MVP

AAIP is a working prototype for monitoring critical sites, from solar fields and sea walls to ports, borders and
defence facilities. It compares possible drone routes, finds what changed between flights and builds an evidence
report. A person approves every mission and reviews every finding.

It is for authorised operators watching over their own sites. It does not identify or track people, choose targets,
support weapons or control aircraft; see [Use boundaries](#use-boundaries).

> **Everything in the demo is fictional and synthetic.** "Calder Point Coastal Power & Utilities Station" does not
> exist; it is placed at 30°N 140°W in open ocean. No real aircraft, camera or external service is connected, and no
> code path can command an aircraft. The product name is one config value (`AAIP_APP_NAME`) — see
> [docs/LIMITATIONS_AND_SECURITY.md](docs/LIMITATIONS_AND_SECURITY.md#naming) for why you may want to change it.

![Operational picture](docs/screenshots/02-operational-picture.png)

## What works today

| Module | Highlights |
|---|---|
| **A · Unified dashboard** | DB-derived overview metrics · Leaflet map with an AI-generated basemap + optional OSM tiles, 12 layers, search/time/category/status/source filters · timeline synchronised with the map, including **data-gap detection** · 13 data sources via mock adapters with live / delayed / stale / offline / unavailable health · observations & events with provenance, **duplicate flagging (never deletion)** and **conflict detection that preserves both accounts** |
| **B · Mission support** | 11-field wizard with client + server validation · planner comparing 4–5 candidate routes (lawnmower E-W/N-S/aligned, perimeter, 2-aircraft split) with wind-triangle timing, battery bands, restricted-zone clipping and detours, coverage-gap polygons, and every assumption listed · editable safety/contingency checklists · Draft → Awaiting Review → Approved → Simulated In Progress → Completed → Report Generated with **separation of duties** · evidence-citing assistant (deterministic rules engine; optional LLM rephrasing whose citations are validated) |
| **C · Predictive awareness** | OpenCV change detection (ECC co-registration, Lab normalisation, region extraction, heuristic categories) with before/after slider, heatmap and analyst annotations · accept / reject / recategorise with the original machine result preserved · three rule-based risk indicators with **input-completeness bands**, missing/stale input handling and historical / current / projected separation · 8 configurable alert rules |
| **Shared** | 13-section report builder with per-record provenance, PDF (map snapshot + imagery) / CSV / JSON export · multi-tenant RBAC (5 roles, 17 permissions) · audit log · settings & retention · customer-feedback workflow |

Verified by **65 backend tests** (PostGIS, migrations up/down, API, permission boundaries, org isolation, planner,
imaging, forecasting, assistant) and a **14-step Playwright journey** covering the full brief. See
[docs/FEATURE_STATUS.md](docs/FEATURE_STATUS.md) for the acceptance checklist with evidence.

## Quick start (Docker)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and AAIP_SECRET_KEY (openssl rand -hex 32)
docker compose up --build
# open http://localhost:3000
```

The backend applies migrations on start and, with `AAIP_SEED_DEMO=true`, loads the fictional scenario.
*Note: the images couldn't be built in the environment this MVP was developed in (Docker Hub was blocked there), but
CI builds and smoke-tests both images on every push and currently passes. The local path below was also verified
from a clean copy of the repository.*

## Local development (verified)

Prerequisites: Python 3.13, Node 22, PostgreSQL 16 with PostGIS 3.4.

```bash
# 1. database (as a PostgreSQL superuser)
createuser --pwprompt aaip                    # e.g. password aaip_dev_password
createdb -O aaip aaip && createdb -O aaip aaip_test
psql -d aaip -c "CREATE EXTENSION IF NOT EXISTS postgis"
psql -d aaip_test -c "CREATE EXTENSION IF NOT EXISTS postgis"

# 2. backend
cd backend
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export AAIP_DATABASE_URL=postgresql+psycopg://aaip:aaip_dev_password@localhost:5432/aaip
alembic upgrade head
python -m app.seed.scenario          # fictional demo data (~15 s: prepares the demo imagery)
uvicorn app.main:app --port 8000     # API + synthetic simulator; docs at http://localhost:8000/api/docs

# 3. frontend (new terminal)
cd frontend
npm ci
npm run dev                          # http://localhost:3000 (proxies /api to :8000; override with BACKEND_URL)
```

`make setup | migrate | seed | reset | api | web | test | lint | e2e` wrap the same commands.

### Demo accounts (password `demo-password`)

| Email | Role | Can |
|---|---|---|
| analyst@harborline.demo | Intelligence Analyst | review observations/findings, run analysis, write reports |
| operator@harborline.demo | Flight Operations | plan & simulate missions (cannot approve) |
| supervisor@harborline.demo | Supervisor | approve/reject missions, review, view audit log |
| admin@harborline.demo | Administrator | everything incl. users, settings, retention |
| viewer@harborline.demo | Viewer | read-only |
| admin@northwind.demo | Admin of a *second* fictional org | used to prove tenant isolation |

## Tests

```bash
cd backend && pytest -q              # needs the aaip_test database (AAIP_TEST_DATABASE_URL to override)
cd frontend && npm run lint && npx tsc --noEmit && npm run build
# browser journey against a running stack with fresh demo data:
cd backend && python -m app.seed.scenario --reset
cd frontend && npx playwright install chromium && npx playwright test   # screenshots → docs/screenshots/
```

## Documentation

| Doc | Contents |
|---|---|
| [docs/PLATFORM_GUIDE.md](docs/PLATFORM_GUIDE.md) | **Start here:** what the platform is, key terms, modules, roles and how to run it |
| [docs/HANDS_ON.md](docs/HANDS_ON.md) | Exercises: learn to run every part yourself |
| [docs/MULTI_DRONE_PLANNING.md](docs/MULTI_DRONE_PLANNING.md) | Collision-free planning for drone teams (SIPP and ILP), the 3D MAPF Solver with up to 80 simulated flying cars or 100 delivery drones, and the study results |
| [docs/REAL_DATA.md](docs/REAL_DATA.md) | Connect real photos, sensors, flight logs and cameras |
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | 12-step product walkthrough with screenshots |
| [docs/FEATURE_STATUS.md](docs/FEATURE_STATUS.md) | Working / mocked / not-implemented table and the acceptance checklist (Passed / Failed / Not implemented / Not verified) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Modular monolith, data model, methods (planner, change detection, forecasting, assistant), key design decisions, adding a real integration |
| [docs/API.md](docs/API.md) · [docs/openapi.json](docs/openapi.json) | Endpoint map, auth, error format; full OpenAPI (also live at `/api/docs`) |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Environments, low-cost hosting, TLS, backups/restore, monitoring |
| [docs/LIMITATIONS_AND_SECURITY.md](docs/LIMITATIONS_AND_SECURITY.md) | Known limitations, security controls and gaps, naming risk, use boundaries |
| [docs/BUSINESS_PLAN.md](docs/BUSINESS_PLAN.md) | Pricing hypothesis, customer-discovery plan, assumptions to validate, budget, 30/60/90-day roadmap |
| [docs/BUILD_LOG.md](docs/BUILD_LOG.md) | Phase-by-phase summary: what was built, files, commands, tests, open issues |

## Repository layout

```
backend/   FastAPI app (app/), Alembic migrations, tests, Dockerfile
  app/api/        routers: auth/org, operations (dashboard, map, sources, areas), intelligence, missions & assistant,
                  imagery & analysis, reports/audit/settings
  app/services/   planner, imaging (OpenCV), forecasting, alerts, correlation (dedup/conflicts), adapters,
                  simulator, assistant, reports (PDF/CSV/JSON), freshness, storage, security, audit
  app/seed/       fictional geography, two fictional sites (utility, secure depot) with AI-generated pictures, demo scenario
frontend/  Next.js 16 + React 19 + Tailwind 4 app (src/app), Leaflet map, Playwright journey (e2e/)
deploy/    environment profiles (demo / staging / production)
docs/      documentation, screenshots, OpenAPI spec
```

## Use boundaries

The platform supports lawful, human-supervised inspection and monitoring of infrastructure and the environment. It
does not and must not implement person-level identification or tracking, weapon integration, attack planning or
autonomous aircraft control. The assistant refuses such requests; mission objectives are validated; change detection
never labels intent. See [docs/LIMITATIONS_AND_SECURITY.md](docs/LIMITATIONS_AND_SECURITY.md).
