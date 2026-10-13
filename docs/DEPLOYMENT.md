# Deployment guide

## Environments

| Profile | File | Data | Guards |
|---|---|---|---|
| demo | `deploy/env/demo.env.example` | Fictional seed + synthetic simulator | HTTP allowed for localhost |
| staging | `deploy/env/staging.env.example` | Test tenants; simulator off unless testing adapters | Refuses default/short secret and insecure cookies |
| production | `deploy/env/production.env.example` | Customer data only | Also refuses to start with the simulator enabled; entrypoint refuses demo seeding |

Secrets (`AAIP_SECRET_KEY`, DB password, optional `AAIP_LLM_API_KEY`) come from the environment or a secret manager —
never from the repository or the frontend. Generate the secret with `openssl rand -hex 32`.

## Low-cost hosting (fits the < $5k first-year budget)

**Option A — single VM (recommended for pilots).** One 4 vCPU / 8 GB Linux VM from any mainstream provider, Docker
Compose, and a reverse proxy for TLS. A separate small VM (or the same VM with a second compose project) for staging.

```
Internet ──443──▶ Caddy (auto TLS) ──▶ frontend:3000 ──/api──▶ backend:8000 ──▶ db (PostGIS)
                                                                      └──▶ storage volume
```

Example `Caddyfile` (add a `caddy` service to compose or run on the host):

```
app.example.com {
  encode gzip
  reverse_proxy frontend:3000
  header Strict-Transport-Security "max-age=31536000; includeSubDomains"
}
```

Set `AAIP_COOKIE_SECURE=true` and `AAIP_CORS_ORIGINS=https://app.example.com`. Only port 443 (and 80 for the ACME
challenge) should be open; the database and backend stay on the internal Docker network.

**Option B — managed services.** Container hosting for the two images plus a managed PostgreSQL with the PostGIS
extension enabled. The first migration runs `CREATE EXTENSION IF NOT EXISTS postgis`, which needs a role allowed to
create that extension — on managed services enable PostGIS from the provider console first.

## Deploy steps (Option A)

```bash
git clone <repo> aaip && cd aaip
cp deploy/env/production.env.example .env       # fill in secrets; add POSTGRES_* values
docker compose up -d --build
docker compose logs -f backend                  # migrations run automatically on start
curl -fsS https://app.example.com/api/health
```

Create the first organisation and admin with a one-off script (production does not seed demo data). A minimal
example lives in `app/seed/scenario.py:ensure_roles` (roles/permissions) — create the `Organization` and an `admin`
`User` with a hashed password via `app.services.security.hash_password`.

## Backups and restore

* **Database:** nightly `docker compose exec -T db pg_dump -U aaip -Fc aaip > backups/aaip-$(date +%F).dump`, keep
  14 daily + 8 weekly, copy off-host (object storage). Restore:
  `docker compose exec -T db pg_restore -U aaip -d aaip --clean --if-exists < aaip-YYYY-MM-DD.dump`.
* **Evidence files:** sync the `storage` volume nightly (`rclone sync` / `aws s3 sync`). Files are content-addressed by
  SHA-256 in the database, so integrity can be verified after restore.
* Test a restore into staging at least monthly; record the result in the audit log.

## Monitoring

* Uptime check on `/api/health` (returns `database: false` and `status: degraded` if the DB is unreachable).
* Container health checks are defined in the backend image.
* Logs: JSON-friendly single-line logs to stdout; unhandled errors log the exception type and a reference ID (also
  returned to the client) without request bodies or credentials.
* Watch for: rising `stale_source` alerts (integration health), 429s (abuse or a mis-sized limit), report-export
  latency (PDF rendering is CPU-bound).

## Scaling notes (when needed, not before)

* The rate limiter and simulator are in-process — run one API replica, or move rate limiting to Redis and the
  simulator/adapters to a worker before adding replicas.
* Implement `S3Storage` (documented extension point) before running more than one backend container.
* Add PgBouncer and read replicas only when query latency requires it.

## Verification status

The local (non-Docker) path was executed end to end from a clean copy of the repository (fresh virtualenv, `npm ci`,
new database, migrations, seed, backend test suite, 14 browser tests). `docker compose config` validates the compose
file, but the images were **not built** in the development environment because Docker Hub was blocked by its network
policy. `.github/workflows/ci.yml` therefore includes a `docker` job that builds both images and checks that the stack
comes up healthy, plus an `e2e` job; **CI has not been run yet** — push to a GitHub repository and confirm all four
jobs pass before relying on the images.
