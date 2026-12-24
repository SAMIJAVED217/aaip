# Build log: phase-by-phase summary

The brief's seven phases, each with what was built, the main files, how to run it, how it was tested and what was left
open. Problems found along the way are listed with their fixes. They were real, and several of them changed the
design.

---

## Phase 1: Project foundation

**Built.** Repository layout (`backend/`, `frontend/`, `deploy/`, `docs/`), FastAPI app skeleton and settings, the
SQLAlchemy 2 + GeoAlchemy2 data model (27 tables, SRID 4326, GiST indexes, prefixed IDs), Alembic migrations, a
procedural renderer for the fictional facility (basemap plus before/after aerial imagery with injected changes), and
the demo scenario seed (two fictional organisations, 6 users, 13 sources, 6 aircraft, 3 monitored areas plus a
restricted zone, observations, events, missions, comparisons, forecasts, a final report).

**Files.** `backend/app/{config,db,models}.py`, `backend/alembic/versions/0001_initial_schema.py`,
`backend/app/seed/{geography,world,scenario}.py`, `.env.example`, `deploy/env/*.env.example`, `Makefile`.

**Run.** `alembic upgrade head && python -m app.seed.scenario [--reset]`

**Tested.** Migrations up/down on a populated schema (every test session); seed idempotence and `--reset`.

**Issues → fixes.** The seed read the wrong key for sector names (`sector` → `name`). The fictional site is placed at
30°N 140°W (open ocean) so real map tiles can't show a real place.

## Phase 2: Core dashboard

**Built.** Auth (bcrypt, JWT in an httpOnly cookie via the same-origin `/api` proxy), RBAC, app shell with navigation,
overview metrics from SQL, Leaflet operational map with layers and filters, side-panel record viewer, synchronised
timeline.

**Files.** `backend/app/api/{deps,routes_auth,routes_ops,serial}.py`, `backend/app/services/{security,freshness}.py`,
`frontend/src/components/shell/AppShell.tsx`, `frontend/src/components/map/*`, `frontend/src/app/(app)/page.tsx`,
`frontend/src/app/(app)/operational-picture/page.tsx`, `frontend/src/app/login/page.tsx`.

**Run.** `uvicorn app.main:app --port 8000` and `npm run dev`.

**Tested.** `test_dashboard_metrics_derive_from_data`, `test_map_filters_change_records`, auth tests; E2E steps 1–2.

**Issues → fixes.**
* "Latest drone position" used `GROUP BY` on parameterised JSON keys, which PostgreSQL rejects. Replaced with
  `DISTINCT ON`.
* The map didn't fill its container after layout changes. Fixed with `invalidateSize` plus a `ResizeObserver`.
* Before hydration, the login form could submit as a native GET and leak the password into the URL. Fixed with
  `method="post"` and a submit button disabled until hydrated.
* Marker `className` had to be a react-leaflet prop, not part of `pathOptions`, for markers to be clickable in tests.

## Phase 3: Unified intelligence

**Built.** Data-source registry with mock adapters and a background simulator (demo orgs only), freshness and health
statuses, observation create/review with information classes, duplicate flagging (PostGIS distance + time + text
similarity, never deletion), conflict detection preserving both accounts, events, timeline with gap detection and
export, 8 alert rules, sector coverage, fleet page.

**Files.** `backend/app/services/{adapters,simulator,correlation,alerts,coverage}.py`,
`backend/app/api/routes_intel.py`, `frontend/src/app/(app)/{fleet,events,observations}/…`,
`frontend/src/components/domain/{Timeline,NewObservation,panels}.tsx`.

**Tested.** 16 tests in `test_intelligence.py`, including `test_no_unlabelled_synthetic_data`; E2E steps 3, 4 and 7.

**Issues → fixes.**
* Killing the API with `pkill -f` also killed the controlling shell. Moved to PID-file start/stop scripts.
* A human-report form left the previous source selected after async reload. Defaults are now reset.
* An empty confidence field was coerced to 0, which falsely claimed "0 % confidence". Fixed with `z.preprocess` so
  empty stays empty.

## Phase 4: Mission support

**Built.** Five-step mission wizard; planner (local AEQD projection, swath and lane spacing, lawnmower 0°/90°/aligned,
perimeter, two-aircraft split, restricted-zone clipping with visibility-graph detours, wind triangle,
battery/duration bands, hard checks, a recommendation with its reason); editable safety/contingency checklists;
lifecycle with separation of duties; simulated execution; post-mission summary; evidence-citing assistant with
optional LLM layer and citation validation.

**Files.** `backend/app/services/{planner,missions,assistant}.py`, `backend/app/api/routes_missions.py`,
`frontend/src/app/(app)/missions/…`, `frontend/src/components/domain/Assistant.tsx`.

**Tested.** `test_units.py` planner tests (coverage, restricted zone, detour, reserve/wind, missing weather, wind
band), `test_missions.py` (7), assistant tests; E2E steps 8–9.

**Issues → fixes.**
* Planned routes crossed the restricted switchyard on transit legs. Added detours plus a 12 m margin-inflated lane
  region; any remaining crossing is now a hard failure.
* The two-aircraft split checked battery reserve on the combined path, which made it look infeasible. It now
  checks per sortie.
* Missing-wind wording implied a measurement. It now states "calm assumed".
* The refusal filter missed phrasing like "track that person". The pattern was broadened and tested.

## Phase 5: Predictive insights

**Built.** OpenCV change detection (ECC alignment, Lab normalisation, weighted difference, connected components) with
magnitude instead of confidence; heuristic categories; slider, side-by-side and heatmap viewer with boxes; finding
review (accept / reject / needs evidence / recategorise / annotate) with the machine result preserved; three
rule-based risk indicators with input-completeness bands and historical/current/projected separation.

**Files.** `backend/app/services/{imaging,analysis,forecasting,assets,storage}.py`,
`backend/app/api/routes_analysis.py`, `frontend/src/app/(app)/{insights,analysis,data-center}/…`,
`frontend/src/components/domain/reviews.tsx`.

**Tested.** Imaging unit tests (flood detected, identical images = no change, misregistration corrected), forecast
tests, finding review tests; E2E steps 5, 6, 10 and 11.

**Issues → fixes.**
* The slider overlay hid the finding boxes and tall images overflowed the viewport. Fixed with a layered viewer and
  a height-constrained width.
* The demo deliberately keeps one wrong heuristic label (orange cabin roof → "fire/smoke") so analyst correction is
  shown honestly.

## Phase 6: Reports and security

**Built.** 13-section report builder with `report_evidence` provenance; PDF (ReportLab, with map snapshot and imagery),
CSV and JSON exports; finalise → immutable. Also: audit log with export and secret redaction; settings and retention;
user management; feedback workflow; uniform error model; security headers; rate limiting; upload validation;
production config guards.

**Files.** `backend/app/services/{reports,audit,ratelimit}.py`, `backend/app/api/routes_admin.py`,
`backend/app/{errors,schemas,main}.py`, `frontend/src/app/(app)/{reports,audit,settings,organization}/…`.

**Tested.** `test_auth_security.py` (15), report/audit/settings tests.

**Issues → fixes.**
* Next.js 15.5 bundled a vulnerable `postcss`, and 16.0–16.3.x had critical advisories. Moved to Next 16.4.0, which
  has 0 production vulnerabilities.
* Next 16.4 auto-generated an `AGENTS.md`. Disabled with `agentRules: false`.
* Ruff's bandit rules flagged the dev secret constant (`noqa` with justification) and `zip` without `strict`.
* `AAIP_CORS_ORIGINS` from the environment crashed settings parsing. Fixed with a `NoDecode` field plus a JSON/CSV
  validator and a regression test.

## Phase 7: Testing and deployment

**Built.** Playwright journey (14 tests, three roles, screenshots), CI workflow (backend, frontend, docker, e2e jobs),
Dockerfiles with non-root users and health check, `.dockerignore` files, compose file, and the documentation set.

**Run.** See README → Tests.

**Tested.** Clean-copy install following the README; 65 backend tests; lint, types and build; 14/14 browser tests;
API smoke script. Full results: [FEATURE_STATUS.md](FEATURE_STATUS.md).

**Issues → fixes.**
* Several E2E failures were real accessibility bugs: form labels not associated with inputs. Fixed with a `Field`
  component that wraps label and control.
* An audit test depended on test order. It now asserts only the actions it produced itself.
* A lifecycle test held a vacuous assertion (`== 403 or True`). Replaced with the real 409 `invalid_transition`
  check.
* Analyst-side finding rejection had no test. Added `test_finding_reject_and_needs_more_evidence`.
* `next start` refuses to serve `output: "standalone"` builds. Standalone is now enabled only in the Docker build
  (`NEXT_STANDALONE=1`), so `npm start` works locally and in CI.
* Without a `.dockerignore`, a host `node_modules` (glibc) would have overwritten the Alpine (musl) dependencies
  inside the image and broken native binaries. Added `.dockerignore` files.

**Open issues.**
* Docker images not built: Docker Hub was blocked by the sandbox network policy and was not circumvented.
* CI not yet run.
* LLM path tested only with fake providers.
* S3, SSO/MFA and video not implemented.
* Change detection unevaluated on real imagery.

See [LIMITATIONS_AND_SECURITY.md](LIMITATIONS_AND_SECURITY.md).

## Realistic demo pictures and visual refresh (2026-12-23)

**Built.** AI-generated (Google Gemini) site pictures replace the procedural drawing; flood, smoke, clearing and new
structures are blended in locally so only those areas change. New sign-in page, site cards on the Overview that open
the map on that area, and refined cards and navigation.

**Issues → fixes.** Cleared soil and white cabins were labelled as smoke; the smoke rule now needs a grey, soft-edged
region, and bright plain objects with a sharp outline are suggested as construction change. The orange container is
still mislabelled on purpose, for the review demo.
