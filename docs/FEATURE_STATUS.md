# Feature status & acceptance-test report

**Status legend:** **Working** = implemented and exercised by automated tests · **Mocked** = works end to end against
a simulated adapter or synthetic data, real integration not built · **Partial** = implemented but with a stated gap ·
**Not implemented** = absent (and the UI doesn't pretend otherwise) · **Not verified** = built but could not be
executed in the development environment.

## Verification run

Final run on 13 Oct 2026, Linux, Python 3.13, Node 22.22, PostgreSQL 16 + PostGIS 3.4, Chromium 1194 (Playwright
1.56.1). The install path was executed from a **clean copy of the repository** (only committed files), following the
README exactly.

| Check | Command | Result |
|---|---|---|
| Backend install | `python3.13 -m venv .venv && pip install -r requirements.txt` | Passed |
| Frontend install | `npm ci` | Passed (464 packages) |
| Migrations on an empty database | `alembic upgrade head` (0001 → 0002) | Passed |
| Migrations down/up on a populated schema | test session start (`downgrade base` → `upgrade head`) | Passed |
| Fictional seed | `python -m app.seed.scenario` (~15 s) | Passed |
| Backend tests | `pytest -q` | **198 passed**, 0 failed (24 December 2026, run in parts) |
| Backend lint (incl. bandit security rules) | `ruff check . && ruff format --check .` | Passed |
| Frontend lint / types / production build | `npm run lint && npx tsc --noEmit && npm run build` | Passed |
| Production dependency audit | `npm audit --omit=dev` | 0 vulnerabilities |
| Browser journey (12 steps + auth + audit) | `npx playwright test` against `npm start` + `uvicorn` | **20 passed**, 0 failed, with the drone-team and 3D MAPF Solver tests (24 December 2026, against the Docker build) |
| API smoke script (all routers, multi-role) | development script (not in the repo), fresh seed | 0 failures |
| Docker images | `docker compose up --build` | **Passed in CI** (not buildable in the dev sandbox itself — Docker Hub was blocked there; `docker compose config` validated locally) |
| CI workflow | `.github/workflows/ci.yml` (backend, frontend, docker, e2e jobs) | **Passed.** All 4 jobs green on `samijaved217/aaip`, main branch, 13 Oct 2026 |

## Acceptance checklist (brief §13)

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Installs using documented commands | **Passed** (local and Docker paths) | Clean-copy install above; Docker build verified via CI (see §Verification run) |
| 2 | Frontend and backend start successfully | **Passed** | `uvicorn` health `ok`, `npm start` serves `/login` and proxies `/api/health` (200) |
| 3 | Database migrations run successfully | **Passed** | Fresh DB upgrade; `conftest.py` downgrade→upgrade every test session |
| 4 | Fictional seed data loads correctly | **Passed** | Seed command; `test_seeded_mission_states`, `test_seeded_final_report` |
| 5 | Navigation and protected pages work | **Passed** | E2E `unauthenticated users are redirected to sign in`, steps 1–12 navigate all modules; `test_protected_routes_require_session` |
| 6 | Dashboard metrics derive from stored data | **Passed** | `test_dashboard_metrics_derive_from_data` (compares with SQL counts); E2E step 1 |
| 7 | Map filters change displayed records | **Passed** | `test_map_filters_change_records` (category, status, search, area); E2E step 2 (area + search) |
| 8 | Selecting a map marker opens the correct record | **Passed** | E2E step 2 clicks observation OBS-1046, event EVT-203 and drone UAV-001 markers and checks the opened record |
| 9 | Data-source health and stale-data warnings work | **Passed** | `test_source_health_and_stale_warning`, `test_freshness_classification_unit`, `test_simulator_tick_keeps_sources_fresh`; E2E step 3 (Stale / Unavailable) |
| 10 | New observations can be created and reviewed | **Passed** | E2E step 4; `test_observation_review_workflow`, `test_human_reports_cannot_claim_observed_fact`, `test_confidence_requires_method_and_future_rejected` |
| 11 | Conflicting reports are visible | **Passed** | `test_conflicting_report_detected_and_preserved`; E2E step 7 |
| 12 | A mission can be created, edited, reviewed and simulated | **Passed** | `test_lifecycle_with_separation_of_duties` (create → submit → reject → edit → resubmit → approve → simulate → complete → report), `test_author_cannot_approve_own_plan`, `test_checklist_edit_and_cancel`; E2E steps 8–9 |
| 13 | Route and battery estimates show their assumptions | **Passed** | `test_create_compares_routes_with_assumptions`, `test_wind_band_brackets_estimate`, `test_battery_reserve_and_wind_checks`, `test_missing_weather_is_flagged`; E2E step 9 (assumptions panel, assistant answer) |
| 14 | Image comparison produces a usable result | **Passed** (AI-generated demo imagery) | `test_run_comparison_via_api`, `test_image_comparison_detects_flood`, `test_identical_images_have_no_change`, `test_misregistration_is_corrected`; E2E steps 5–6. Accuracy on real imagery is **unmeasured** |
| 15 | Forecasts show inputs, limitations and uncertainty | **Passed** | `test_forecasts_explain_inputs_and_uncertainty`, `test_forecast_band_widens_with_missing_inputs`, `test_stale_inputs_are_marked`; E2E step 10 |
| 16 | Findings can be verified, rejected or annotated | **Passed** | `test_finding_review_preserves_original` (recategorise + accept), `test_finding_reject_and_needs_more_evidence`, `test_analyst_annotation_is_marked`; E2E step 11 |
| 17 | Reports generated and downloaded in implemented formats | **Passed** | `test_report_sections_provenance_and_exports` (PDF/CSV/JSON, finalise immutability); E2E step 12 downloads the PDF and checks the `%PDF` header |
| 18 | Audit logs record important changes | **Passed** | `test_audit_log_records_and_exports`, `test_audit_redacts_secrets`; E2E final step finds `mission.approve` and `report.export` |
| 19 | User permissions enforced on the backend | **Passed** | `test_viewer_is_read_only`, `test_analyst_cannot_manage_users_or_settings`, `test_org_isolation` (cross-org 404 on 8 resource types), `test_source_poll_and_disable_requires_admin` |
| 20 | API errors handled gracefully | **Passed** | `test_error_shapes` (uniform body, validation details, reference ID for 500s), `test_wizard_validation`, `test_upload_validation`; UI shows inline errors and toasts |
| 21 | Automated tests cover critical workflows | **Passed** | 65 backend tests + 14 browser tests (list in §Test inventory) |
| 22 | No falsely represented live data | **Passed** | `test_no_unlabelled_synthetic_data` (sources, observations, telemetry flagged; flags reach the client); every page shows the SIMULATED badge for the demo org; planner and simulation carry "SIMULATION ONLY" |
| 23 | No major non-functional controls in the demonstrated workflow | **Passed** | E2E drives every control in the 12 steps; static check of all 102 buttons in `frontend/src` found none without a handler and no `href="#"` links. Unbuilt features (video, S3, SSO) are absent from the UI rather than shown disabled |

**Result: 23 of 23 criteria Passed. Nothing Failed.** Passing these criteria means the MVP works as specified on
fictional data, in both the local and Docker setups. It does not mean the product is validated for real-world
operations — accuracy on real imagery is unmeasured, and the commercial assumptions in
[BUSINESS_PLAN.md](BUSINESS_PLAN.md) are untested (see [LIMITATIONS_AND_SECURITY.md](LIMITATIONS_AND_SECURITY.md)).

## Feature status

### Module A — Unified drone intelligence dashboard

| Feature | Status | Notes |
|---|---|---|
| Overview metrics, alerts, source health | Working | All counts from SQL |
| Operational map (Leaflet), 12 layers, filters, marker → record | Working | AI-generated basemap; optional OSM tiles show only open ocean |
| Intelligence timeline synced with map, data-gap detection, CSV/JSON export | Working | |
| Data sources & fleet health (live/delayed/stale/offline/unavailable/static/on-demand) | Working / **Mocked** data | 13 sources via mock adapters; thresholds are org settings |
| Drone telemetry, fixed cameras, weather, tide gauge, soil sensor, municipal feed | **Mocked** | Simulator thread, demo orgs only; adapter interface documented for real integrations |
| Real photos: GPS, capture time and camera read from the file; shown on the map; multi-file upload | Working | Metadata is editable by anyone, so it is recorded as coming from the file |
| Real sensors, weather stations and drone positions (device key + HTTP) | Working | Tested with generated readings, not field hardware; see [REAL_DATA.md](REAL_DATA.md) |
| CSV import of readings and flight logs, with a check before import | Working | 10 MB / 50,000 rows |
| Camera feeds | **Partial** | Snapshots every few seconds via `tools/camera_bridge.py`; no continuous video |
| Regional fire-service feed | Not configured (deliberate) | Demonstrates "unavailable" handling |
| Observations: create, provenance, information class, review workflow | Working | Human reports can't be entered as observed fact |
| Duplicate detection (flag, never delete) and resolution | Working | PostGIS distance + time + text similarity |
| Conflict detection preserving both accounts | Working | |
| Sector coverage ("not observed in N h") | Working | |
| Image upload with validation and SHA-256 | Working | PNG/JPEG/TIFF/WebP |
| Video upload / analysis | Not implemented | Listed as a source type only |

### Module B — AI mission-support assistant

| Feature | Status | Notes |
|---|---|---|
| Mission wizard with client + server validation, objective screening | Working | |
| Route planner: 4–5 candidates, restricted-zone avoidance, wind triangle, battery/duration bands, coverage gaps | Working (estimates) | Planning aid only. No terrain, obstacles, airspace data or certified performance model |
| Safety & contingency checklists (editable templates) | Working | Labelled as templates requiring validation |
| Lifecycle with separation of duties, rejection notes, edit after rejection | Working | |
| Simulated execution (position/battery replay) and post-mission summary | Working (**simulated**) | Produces no imagery or observations |
| Evidence-citing assistant (deterministic rules) | Working | Documented intents; free-form questions outside them get help text |
| Optional LLM rephrasing with citation validation | **Partial** | Tested with fake providers only; never called a live API |
| Proposed actions requiring human confirmation | Working | |

### Module C — Predictive situational awareness

| Feature | Status | Notes |
|---|---|---|
| OpenCV change detection (ECC alignment, Lab normalisation, regions, heatmap) | Working on AI-generated demo imagery | Real imagery accuracy unmeasured; no thermal radiometry |
| Heuristic change categories | **Partial** | Transparent colour/edge rules; the demo shows one wrong label on purpose |
| Finding review: accept / reject / needs evidence / recategorise / annotate, original preserved | Working | |
| Risk indicators (flood, fire weather, infrastructure) with input-completeness bands | Working | Uncalibrated rule scores, not predictions |
| Alert rules (8 types), dedupe, auto-resolve, actions with notes | Working | |

### Shared platform

| Feature | Status | Notes |
|---|---|---|
| 13-section report builder with provenance; PDF / CSV / JSON; finalise → immutable | Working | |
| Auth (bcrypt, httpOnly JWT cookie), RBAC 5 roles / 17 permissions, multi-tenancy | Working | |
| Audit log with filters and CSV export; secret redaction | Working | |
| Settings, retention preview/apply, user management, customer feedback workflow | Working | |
| Security headers, rate limiting, upload limits, production config guards | Working | In-process limiter (single replica) |
| SSO, MFA, password reset, account lockout | Not implemented | Required before handling customer data |
| S3 object storage | Not implemented | Extension point raises a clear error |
| Email/SMS notifications, billing, Korean UI, offline/mobile app | Not implemented | |
| Docker images / compose stack | Working | Built and smoke-tested by the CI `docker` job (all 4 CI jobs green on 13 Oct 2026) |

## Test inventory

**Backend (65, `backend/tests/`)**

* *Auth & security (15):* `test_health_is_public`, `test_protected_routes_require_session`,
  `test_login_sets_httponly_cookie_and_me`, `test_bad_password_and_rate_limit`, `test_invalid_token_rejected`,
  `test_viewer_is_read_only`, `test_analyst_cannot_manage_users_or_settings`, `test_org_isolation`,
  `test_error_shapes`, `test_security_headers`, `test_upload_validation`, `test_upload_size_limit`,
  `test_audit_redacts_secrets`, `test_production_config_guards`, `test_cors_origins_parsing`
* *Unified intelligence (16):* `test_dashboard_metrics_derive_from_data`, `test_map_filters_change_records`,
  `test_source_health_and_stale_warning`, `test_freshness_classification_unit`,
  `test_source_poll_and_disable_requires_admin`, `test_duplicate_detection_flags_but_keeps`,
  `test_conflicting_report_detected_and_preserved`, `test_human_reports_cannot_claim_observed_fact`,
  `test_confidence_requires_method_and_future_rejected`, `test_observation_review_workflow`,
  `test_duplicate_resolution`, `test_timeline_and_gaps_and_export`, `test_alert_actions`,
  `test_alert_rules_cover_required_types`, `test_sector_coverage`, `test_no_unlabelled_synthetic_data`
* *Missions (7):* `test_wizard_validation`, `test_create_compares_routes_with_assumptions`,
  `test_lifecycle_with_separation_of_duties`, `test_author_cannot_approve_own_plan`,
  `test_infeasible_route_cannot_be_selected`, `test_checklist_edit_and_cancel`, `test_seeded_mission_states`
* *Analysis, reports, admin (15):* `test_run_comparison_via_api`, `test_finding_review_preserves_original`,
  `test_finding_reject_and_needs_more_evidence`, `test_analyst_annotation_is_marked`,
  `test_forecasts_explain_inputs_and_uncertainty`, `test_report_sections_provenance_and_exports`,
  `test_seeded_final_report`, `test_settings_validation_and_audit`, `test_audit_log_records_and_exports`,
  `test_user_management`, `test_feedback_workflow`, `test_assistant_intents_cite_real_records`,
  `test_assistant_never_changes_records_and_refuses_targeting`,
  `test_llm_output_validation_rejects_fabricated_citations`, `test_simulator_tick_keeps_sources_fresh`
* *Units — planner, imaging, forecasting (12):* `test_lawnmower_full_coverage_and_recommendation`,
  `test_restricted_zone_is_avoided`, `test_battery_reserve_and_wind_checks`, `test_missing_weather_is_flagged`,
  `test_wind_band_brackets_estimate`, `test_detour_avoids_obstacle`, `test_image_comparison_detects_flood`,
  `test_identical_images_have_no_change`, `test_misregistration_is_corrected`,
  `test_forecast_band_widens_with_missing_inputs`, `test_stale_inputs_are_marked`,
  `test_weights_sum_to_one_and_categories`

**Browser (14, `frontend/e2e/demo-journey.spec.ts`):** unauthenticated redirect; steps 1–12 of the demonstration
journey using three roles (analyst, flight operations, supervisor); audit-log check. Screenshots:
[WALKTHROUGH.md](WALKTHROUGH.md).
