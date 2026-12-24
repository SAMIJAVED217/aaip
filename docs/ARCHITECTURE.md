# Architecture & key design decisions

## System overview

```mermaid
flowchart LR
  B[Browser] -->|HTML/JS| N[Next.js 16 app server<br/>standalone build in Docker]
  B -->|/api/* same origin, httpOnly cookie| N
  N -->|rewrite /api → BACKEND_URL| F[FastAPI modular monolith]
  F --> R[Routers<br/>auth · operations · intelligence ·<br/>missions & assistant · imagery & analysis ·<br/>reports/audit/settings]
  R --> S[Service layer<br/>planner · imaging · forecasting · alerts ·<br/>correlation · assistant · reports · adapters]
  S --> DB[(PostgreSQL 16 + PostGIS 3.4)]
  S --> ST[(Object storage<br/>local FS · S3 extension point)]
  SIM[Simulator thread<br/>demo orgs only] --> AD[Mock adapters] --> DB
  S -. optional, off by default .-> LLM[LLM provider<br/>Anthropic / OpenAI-compatible]
```

One deployable backend and one frontend. No microservices: the boundaries are Python packages, so a module can be
extracted later without rewriting callers.

| Module | Router | Main services |
|---|---|---|
| Auth, tenancy, users | `api/routes_auth.py` | `services/security.py`, `services/audit.py` |
| A · Unified dashboard | `api/routes_ops.py`, `api/routes_intel.py` | `freshness`, `adapters`, `simulator`, `correlation`, `coverage`, `alerts` |
| B · Mission support | `api/routes_missions.py` | `planner`, `missions`, `assistant` |
| C · Predictive awareness | `api/routes_analysis.py` | `imaging`, `analysis`, `assets`, `forecasting` |
| Reports, audit, settings | `api/routes_admin.py` | `reports`, `audit` |

## Data model

27 tables (Alembic migrations `0001` to `0003`). Every tenant-owned table carries `org_id`; IDs are prefixed strings
(`OBS-…`, `EVT-…`, `MSN-…`) so they can be cited in reports and assistant answers. Geometry is WGS84 (SRID 4326)
with GiST indexes.

| Area | Tables |
|---|---|
| Tenancy & access | `organizations`, `users`, `roles`, `permissions`, `role_permissions` |
| Geography & sources | `monitored_areas` (polygon, sectors, assets; `kind` = monitored/restricted), `data_sources` (point), `telemetry_readings` (point; time-series), `aircraft_profiles` |
| Intelligence | `observations` (point; information class, assertion, status, duplicate link), `events` (point), `event_observations` (supporting/contradicting), `event_links`, `evidence_assets`, `observation_assets` |
| Missions | `missions` (optional custom AOI polygon), `mission_constraints`, `mission_routes` (multilinestring + metrics + assumptions) |
| Analysis | `image_comparisons`, `change_findings` (point; immutable `original_result`), `risk_forecasts`, `alerts` (dedupe key), `analyst_reviews` |
| Reporting & governance | `intelligence_reports`, `report_evidence` (provenance links), `audit_logs`, `feedback_items` |

**Provenance chain.** A report section item → `report_evidence` row → observation/event/finding/forecast →
`data_source` + `evidence_assets` (SHA-256) → `audit_logs` for every review that changed it. Findings keep the
machine output in `original_result`; analyst changes live in `analyst_reviews`.

## Tenancy, authentication, authorisation

* Login issues an HS256 JWT in an **httpOnly, SameSite=Lax** cookie (also returned as a bearer token for API clients).
  The browser talks only to the Next.js origin; `/api` is proxied, so the cookie stays first-party and no secret
  reaches the client bundle.
* `require("permission")` guards every route. Five roles map to 17 permissions (matrix in the Organization page).
  Separation of duties: mission authors cannot approve their own plans.
* `owned()` loads any record by ID and returns **404** if it belongs to another organisation — existence is never
  revealed. Tested for 8 resource types.
* Production guard: the app refuses to start outside development with a short/default secret, insecure cookies, or
  the synthetic simulator enabled.

## Methods

### Data-source health & freshness (`services/freshness.py`)
`online` if last success ≤ 2× expected interval, `delayed` ≤ 6×, else `stale`; `offline` if never delivered or
erroring; `unavailable` if not configured/disabled; `static` for reference datasets; `on_demand` for human reports.
Observations are additionally classed `live` / `delayed` (ingest lag > 5 min) / `historical` (> 24 h) and always
carry a `simulated` flag. All factors are org settings.

### Duplicates & conflicts (`services/correlation.py`)
Duplicate candidates: same category and assertion, within 30 min and 150 m (PostGIS `ST_DWithin` on geography), text
similarity ≥ 0.45. The later record is **flagged** with a score; nothing is deleted, and the UI explains that a
match may be corroboration rather than duplication. A new observation is attached to an event within 6 h and 200 m of
a compatible category; if its assertion (`present`/`absent`) disagrees with the supporting evidence it is linked as
**contradicting** and the event becomes `Conflicting`. The system never decides which account is right.

### Route & coverage planner (`services/planner.py`)
Works in a local azimuthal-equidistant projection (metres).
* Swath = 2·h·tan(HFOV/2); lane spacing = swath·(1 − sidelap).
* Allowed region = AOI − restricted zones (zones inflated by a 12 m margin for lane generation).
* Candidates: lawnmower at 0°, 90° and the minimum-rotated-rectangle axis; inset perimeter; two-aircraft split of
  the fastest lawnmower (illustrates multi-aircraft allocation; lanes split by order, not optimised).
* Transit legs avoid restricted zones via a visibility graph + Dijkstra; any remaining crossing is a hard failure.
* Ground speed per leg from the wind triangle (gs = √(v² − crosswind²) + tailwind); turns > 30° cost a fixed
  penalty; climb/descent at hover power; cruise energy × (1 + 0.5·(w/w_max)²).
* Hard checks: reserve, duration, wind limit, precipitation, restricted zones, ground speed. Coverage below target
  is a warning. Battery and duration **bands** re-run the model with wind −2 / +3 m/s.
* Recommendation = feasible route meeting coverage with the shortest time (else highest coverage) — always with a
  stated reason and still requiring human approval.

### Change detection (`services/imaging.py`, method `opencv_lab_absdiff_v1`)
ECC translation alignment on downsampled grayscale → per-channel mean/std normalisation in CIELAB → weighted Lab
difference (lightness ×0.5) → blur → threshold → morphology → connected components ≥ min area. Each region gets a
**change magnitude** (normalised mean difference, explicitly not a probability; `confidence` stays empty) and a
category *suggestion* from transparent colour/edge rules (e.g. desaturated + brighter + softer edges ⇒ smoke-like).
Limitations (lighting, parallax, resolution, weather, residual misalignment) are returned with every result. The
seeded generation-block comparison deliberately produces a false "fire/smoke" suggestion on an orange shipping
container, which the demo corrects through analyst recategorisation.

### Risk indicators (`services/forecasting.py`)
Score = Σ wᵢ·sᵢ / Σ wᵢ over available inputs, each sᵢ from a documented piecewise-linear rule. The **band** is
[Σ over known inputs with stale ones −0.3 and missing ones = 0, the same with stale +0.3 and missing = 1] — the range
of possible scores given incomplete inputs, not a confidence interval. Rule sets are versioned
(`flood-rules-v0.2`, …), exposed at `/api/forecasts/rules`, and every forecast stores its inputs, evidence IDs,
historical/current/projected explanation and recommended verification steps.

### Alerts (`services/alerts.py`)
Stale/offline sources, conflicting events, significant change (> 1 % pixels), sensor anomaly (|z| ≥ 3 vs 24 h),
rain rate, missed scheduled observation, forecast with missing/stale inputs, elevated indicator, possible duplicate.
Alerts are de-duplicated by key, auto-resolve when the condition clears (dismissals stick), and every human action
requires a note where it matters.

### Assistant (`services/assistant.py`)
1. **Retrieval** of this organisation's records only. 2. **Rules** — intent classification and deterministic
answer composition with `[ID]` citations, assumptions and uncertainty. 3. **Optional LLM** rephrasing (provider
interface; disabled unless configured *and* enabled per organisation; rate-limited). 4. **Validation** — any cited ID
not in the retrieved set rejects the LLM output and the rules answer is shown. 5. **Human gate** — the assistant only
*proposes* actions (e.g. submit mission, generate report); the user confirms and the normal API + RBAC + audit apply.
Requests about identifying/tracking people, weapons or attacks are refused.

### Reports (`services/reports.py`)
The builder assembles 13 sections from records (system-drafted text is labelled), writes `report_evidence` links, and
renders PDF (ReportLab: map snapshot drawn on the basemap, comparison overlays, tables), CSV (appendix + timeline)
and JSON. Finalising requires analyst conclusions and makes the report immutable.

## Adding a real integration

1. Implement an adapter in `services/adapters.py` with `info`, `due()` and `poll(db, src, now)`; write
   `TelemetryReading`s and/or `Observation`s with `is_simulated=False`.
2. Read credentials from environment/secret manager, never from the database or the frontend.
3. Register it in `REGISTRY`; create the `DataSource` with `config_status="not_configured"` until an admin supplies
   configuration under an approved data-sharing agreement.
4. Disable the simulator for that organisation (`organizations.is_demo = false`).
5. Add contract tests with recorded fixtures; never call live providers from CI.

## Key decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| Modular monolith (FastAPI + one DB) | Small team, < $5k budget, simple deploy and debugging | Background work runs in-process; scale-out needs a job queue |
| PostgreSQL + PostGIS | Spatial queries (`ST_DWithin`, `ST_Contains`) and GiST indexes now; raster/COG later | Requires a PostGIS-capable managed DB |
| Sync SQLAlchemy + simulator thread | Simplicity and reliable transactions | Not suited to thousands of concurrent streams |
| Deterministic rules before any LLM | Explainable, free to run, testable; no customer data leaves by default | Less fluent answers until an LLM is enabled |
| Magnitude, not confidence; bands, not CIs | No calibrated model exists yet — fake precision would mislead | Users must learn the distinction (UI explains it) |
| Flag duplicates, preserve conflicts | Evidence integrity; auditors can reconstruct decisions | Analysts do more triage |
| Cookie session via same-origin proxy | No tokens in JS, CSRF limited by SameSite=Lax + JSON | API clients use the bearer token instead |
| Fictional facility in open ocean | Demo can use real-world coordinates/tiles without depicting a real place | OSM tiles show only sea; AI-generated basemap carries the scene |
| AI-generated site pictures (Google Gemini), changes blended in locally | Realistic to look at, and change detection runs on pixels with known changes | Two dates share the same base picture, so they are easier to compare than two real flights |
