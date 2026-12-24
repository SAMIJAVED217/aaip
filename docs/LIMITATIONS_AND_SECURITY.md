# Known limitations & security considerations

## Product and technical limitations

* **Demo data sources are mock adapters.** Real photos, pushed readings, CSV files and camera snapshots can be
  received ([REAL_DATA.md](REAL_DATA.md)), but this has been tested with generated files and test devices, not yet with
  field hardware. There is no vendor drone, municipal or fire-service integration. The regional fire-service feed is deliberately shown as *not configured*.
* **Demo imagery is simpler than real drone data.** The change-detection pipeline has only been exercised on
  AI-generated demo pictures of a site that does not exist, and on small uploads. Real imagery needs orthorectification, larger rasters (COG tiling),
  radiometric thermal parsing and evaluation against labelled data before any accuracy can be claimed.
* **Change categories are heuristics** (colour/edge rules). The seeded demo shows one producing a wrong label
  (orange shipping container → "fire/smoke"). Magnitude is not a probability; no confidence is reported.
* **Risk indicators are uncalibrated rule scores** with hand-set thresholds. They rank concern for triage; they are
  not predictions and have no validated accuracy.
* **Planner is a planning aid, not a flight planner.** No terrain, obstacles, airspace database, battery
  temperature/ageing, or regulatory checks; the two-aircraft split is a naive half split, not an optimised
  multi-agent allocation.
* **Simulation produces no data.** A simulated mission replays the route; it never creates imagery or observations.
* **Video** is received as snapshots every few seconds. Continuous video, video upload and video analysis are not
  implemented.
* **Photo metadata is not proof.** GPS position and time are read from the file, which anyone can edit.
* **Alerts outside demo organisations** are not re-evaluated automatically, because the background job covers demo
  organisations only.
* **Device keys** are per source, stored as SHA-256 hashes of random 256-bit keys, and can be replaced at any time. They
  are only as private as the connection: use HTTPS outside a trusted network.
* **Not implemented:** S3 storage (extension point raises a clear error), SSO, MFA, password reset, email
  notifications, billing, Korean-language UI, offline/mobile field app, PostGIS raster support.
* **Single-process assumptions:** rate limiting and the simulator run in-process (one API replica).
* **Assistant:** deterministic intent matching handles the documented question types; free-form questions outside
  them fall back to help text. The optional LLM path was tested with fake providers, not against a live API.
* **Desktop-first UI.** Layout adapts to narrow screens but the operational picture is designed for ≥ 1280 px.
* **Docker images not built in the development environment** (registry blocked); compose file validated only.

## Security controls implemented

| Control | Implementation | Verified by |
|---|---|---|
| Authentication | bcrypt (cost 12) password hashes; HS256 JWT in httpOnly SameSite=Lax cookie; bearer for API clients; 8 h expiry | `test_login_sets_httponly_cookie_and_me`, `test_invalid_token_rejected` |
| Authorisation | Per-route permissions; 5 roles / 17 permissions; separation of duties for mission approval | `test_viewer_is_read_only`, `test_lifecycle_with_separation_of_duties` |
| Tenant isolation | `org_id` on every row; cross-org IDs return 404; list queries filtered | `test_org_isolation` |
| Input validation | Pydantic schemas with ranges/enums on every write; GeoJSON validity; objective screening | `test_wizard_validation`, `test_error_shapes` |
| Upload safety | Size limit, Pillow decode + verify, allowed formats (PNG/JPEG/TIFF/WebP), decompression-bomb pixel cap, SHA-256, served with `nosniff` | `test_upload_validation`, `test_upload_size_limit` |
| Rate limiting | Login, assistant, uploads, optional LLM | `test_bad_password_and_rate_limit` |
| Secrets | Env only; `.env.example` placeholders; production start-up guards; audit log redacts secret-like keys | `test_production_config_guards`, `test_audit_redacts_secrets` |
| Transport & headers | HSTS when secure cookies on; `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` | `test_security_headers` |
| Error handling | Uniform error body; unhandled errors return a reference ID; logs exclude bodies/credentials | `test_error_shapes` |
| Audit | Append-only records for logins, reviews, transitions, exports, settings, assistant queries | `test_audit_log_records_and_exports` |
| Data minimisation | No personal data in the demo; external LLM off by default and per-org opt-in | `test_llm_output_validation_rejects_fabricated_citations` |
| Static analysis | Ruff incl. flake8-bandit (`S`) rules; `npm audit --omit=dev` = 0 vulnerabilities (Next 16.4.0) | CI |

## Known security gaps (to close before handling customer data)

1. No MFA, password reset or account lockout beyond rate limiting; no SSO (SAML/OIDC).
2. CSRF relies on SameSite=Lax + JSON bodies; add a double-submit token before allowing any form-encoded endpoint.
3. JWTs cannot be revoked before expiry (no server-side session store); deactivating a user blocks them on the next
   request because the user record is checked, but a stolen token remains valid for the org until expiry.
4. No encryption at rest beyond the host/provider disk encryption; evidence files are stored unencrypted on the volume.
5. No malware scanning of uploads (only image decoding/validation).
6. In-memory rate limiter resets on restart and is per-process.
7. Dev-only dependency advisory: `braces` via `eslint-config-next` (not shipped to production).
8. No independent penetration test has been performed.

## Naming

"Aegis" is the name of a well-known naval combat system made by a large defence contractor. Combined with
"intelligence" and "protective monitoring", the name signals defence/security to buyers and may create trademark
friction — and it works against the commercial inspection customers this MVP is best positioned for. The name is a
single setting (`AAIP_APP_NAME`, `AAIP_APP_SHORT_NAME`, plus the page title in `frontend/src/app/layout.tsx`); check
trademark availability before any public use.

## Use boundaries (dual-use safeguards)

* Supported purposes: infrastructure inspection, environmental monitoring, emergency-response support, protective
  monitoring of the operator's own facilities.
* Mission objectives containing weapon/attack/person-targeting language are rejected server-side.
* The assistant refuses requests to identify, track or locate people, facial recognition, licence-plate reading,
  weapons or attacks.
* Change detection never infers intent; categories are appearance-based and require analyst review.
* No code path sends commands to aircraft; all execution is simulated and labelled.
