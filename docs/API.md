# API overview

Base path `/api`. Interactive OpenAPI docs: `http://localhost:8000/api/docs` (ReDoc at `/api/redoc`). The full
schema is committed as [openapi.json](openapi.json) (83 paths, 96 operations; regenerate with `make openapi`).

## Conventions

* **Auth** — `POST /api/auth/login {email, password}` sets an httpOnly cookie and returns `access_token` for
  `Authorization: Bearer …`. Every other route (except `/api/health`) requires a session.
* **Authorisation** — each route requires a named permission (see `GET /api/org/roles`). Records from another
  organisation return **404**.
* **Errors** — always `{"error": {"code", "message", "details"}}`. Validation errors (`422`, code
  `validation_error`) list `details: [{field, message, type}]`. Other codes: `not_authenticated`, `invalid_session`,
  `forbidden`, `not_found`, `invalid_transition`, `invalid_state`, `infeasible_route`, `upload_rejected`,
  `rate_limited` (with `Retry-After`), `internal_error` (with a reference ID; details are logged server-side only).
* **Pagination** — list endpoints that can grow take `limit` (≤ 200) and `offset` and return
  `{items, total, limit, offset}`.
* **Rate limits** — login 10/min per IP+email, assistant 30/min per user, uploads 60/min per user, connected devices 120/min per source, optional LLM per
  hour.

## Endpoints

| Group | Endpoints |
|---|---|
| Auth & org | `POST /auth/login` · `POST /auth/logout` · `GET /auth/me` · `GET /org` · `GET /org/roles` · `GET/POST /org/users` · `PATCH /org/users/{id}` |
| Dashboard & map | `GET /dashboard/overview` · `GET /map/config` · `GET /map/basemap` · `GET /map/features?start&end&categories&source_ids&statuses&area_id&q` |
| Sources & fleet | `GET /sources` · `GET /sources/adapters` · `GET/PATCH /sources/{id}` · `POST /sources/{id}/poll` · `GET /fleet` · `GET /aircraft` |
| Areas | `GET/POST /areas` · `PATCH /areas/{id}` · `GET /areas/{id}/coverage?hours` |
| Observations | `GET/POST /observations` · `GET /observations/{id}` · `POST /observations/{id}/review` · `POST /observations/{id}/duplicate-resolution` · `POST /observations/duplicates/scan` |
| Events & timeline | `GET /events` · `GET /events/{id}` · `POST /events/{id}/review` · `POST /events/{id}/link` · `GET /timeline` · `GET /timeline/export?format=csv\|json` |
| Alerts | `GET /alerts` · `POST /alerts/{id}/action` · `POST /alerts/evaluate` |
| Missions | `GET /missions` · `GET /missions/meta` · `POST /missions` · `GET/PATCH /missions/{id}` · `POST /missions/{id}/routes/compute` · `POST /missions/{id}/routes/{route}/select` · `POST /missions/{id}/transition` · `PUT /missions/{id}/checklist` · `POST /missions/{id}/checklist/regenerate` · `GET /missions/{id}/simulation` |
| Assistant | `GET /assistant/status` · `POST /assistant/query {message, mission_id?, area_id?}` |
| Imagery | `GET/POST /assets` (multipart upload) · `GET /assets/{id}` · `GET /assets/{id}/file` · `GET /assets/{id}/thumb` |
| Analysis | `GET/POST /comparisons` · `GET /comparisons/{id}` · `POST /comparisons/{id}/annotations` · `GET /findings` · `POST /findings/{id}/review` |
| Forecasts | `GET /forecasts` · `GET /forecasts/rules` · `GET /forecasts/{id}` · `POST /forecasts/run` · `POST /forecasts/{id}/review` |
| Reports | `GET/POST /reports` · `GET/PATCH /reports/{id}` · `POST /reports/{id}/regenerate` · `POST /reports/{id}/finalize` · `GET /reports/{id}/export?format=pdf\|csv\|json` |
| Audit & settings | `GET /audit` · `GET /audit/export` · `GET/PUT /settings` · `GET /settings/retention/preview` · `POST /settings/retention/apply` |
| Feedback & meta | `POST/GET /feedback` · `PATCH /feedback/{id}` · `GET /meta/vocabulary` · `GET /health` |

## Example

```bash
curl -s -c jar -H 'content-type: application/json' \
  -d '{"email":"analyst@harborline.demo","password":"demo-password"}' localhost:8000/api/auth/login >/dev/null
curl -s -b jar 'localhost:8000/api/map/features?categories=fire_smoke' | jq '.observations[].id'
curl -s -b jar -H 'content-type: application/json' localhost:8000/api/assistant/query \
  -d '{"message":"Which sections of the facility have not been observed?","area_id":"AREA-COAST"}' | jq .answer
```
