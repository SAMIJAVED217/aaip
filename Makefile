# Convenience targets for local development without Docker.
# Prerequisites: Python 3.13, Node 22, PostgreSQL 16 + PostGIS 3.4 running locally.

PY ?= backend/.venv/bin/python
export AAIP_DATABASE_URL ?= postgresql+psycopg://aaip:aaip_dev_password@localhost:5432/aaip

.PHONY: setup migrate seed reset api web test lint e2e build openapi

setup:            ## create venv + install backend and frontend dependencies
	python3.13 -m venv backend/.venv
	$(PY) -m pip install -r backend/requirements.txt
	cd frontend && npm ci

migrate:          ## apply database migrations
	cd backend && .venv/bin/alembic upgrade head

seed:             ## load the fictional demo scenario (no-op if present)
	cd backend && .venv/bin/python -m app.seed.scenario

reset:            ## wipe and re-seed the demo scenario
	cd backend && .venv/bin/python -m app.seed.scenario --reset

api:              ## run the API on :8000 (with the synthetic simulator)
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

web:              ## run the web app on :3000 (proxies /api to :8000)
	cd frontend && npm run dev

test:             ## backend tests (needs a PostGIS database named aaip_test)
	cd backend && .venv/bin/pytest -q

lint:
	cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd frontend && npm run lint && npx tsc --noEmit

build:
	cd frontend && npm run build

e2e:              ## browser demo journey against a running stack (make api + make web, or docker compose)
	cd frontend && npx playwright test

openapi:          ## regenerate docs/openapi.json
	cd backend && AAIP_ENVIRONMENT=test AAIP_SIMULATOR_ENABLED=false .venv/bin/python -c "import json; from app.main import app; open('../docs/openapi.json','w').write(json.dumps(app.openapi(), indent=2))"
