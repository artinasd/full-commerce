# Production Deployment & Multi-Merchant VPS Guide

Each merchant runs an **isolated** stack (dedicated PostgreSQL, Redis, `digitaldata` volume, `VAULT_KEY`, secrets, domain, and backups) built from one maintained codebase.

## 1. Two Supported Topologies

| Topology | When to Use | Compose Files |
| --- | --- | --- |
| Dedicated VPS (1 merchant) | High-traffic stores, strict compliance, heavy video/downloads | `docker-compose.yml` + `Caddyfile` |
| Shared VPS (multiple independent merchants) | Small/medium freelance clients on one Linux server | `deploy/vps/docker-compose.caddy.yml` + per-merchant `deploy/vps/docker-compose.merchant.yml` |

### Resource Sizing Baseline (Guideline)

- **Single small merchant**: 2 vCPU, 2–4 GiB RAM, 40 GiB SSD.
- **3–5 small/medium merchants on one VPS**: 4 vCPU, 8–12 GiB RAM, 100+ GiB SSD (plus S3-compatible storage for large downloads/courses and off-host backups).
- Monitor RAM (`free -h`), disk (`df -h`), Docker volume usage (`docker system df`), and PostgreSQL connection pools.

## 2. One-Time VPS Preparation

1. Install Docker Engine, Compose plugin, Bash, GnuPG, `python3`, `ufw`.
2. Firewall: allow **only** TCP `22` (SSH, key-only), `80`, and `443`. Never expose `5432`, `6379`, `8000`, or `3000`.
3. For shared multi-merchant hosting, create the shared proxy network and start the single Caddy container:
   ```bash
   docker network create shop_edge
   docker compose -f deploy/vps/docker-compose.caddy.yml up -d
   ```

## 3. Deploying a Merchant (Shared VPS)

1. Generate the merchant profile and isolated env files (see [new-client-onboarding.md](new-client-onboarding.md)):
   ```bash
   python -m app.cli onboard --config client.json
   ```
2. Copy `deployments/<profile>/.env.production` to the VPS (`chmod 600`), populate Zarinpal UUID, SMTP TLS, SMS, and S3 credentials (see [provider-configuration.md](provider-configuration.md)), and confirm `shipping.json` has `"demo": false`.
3. Start the isolated merchant stack:
   ```bash
   docker compose -p shop-<profile>-production \
     -f deploy/vps/docker-compose.merchant.yml \
     --env-file deployments/<profile>/.env.production \
     up -d --build --wait --wait-timeout 180
   ```
   - The `api` entrypoint validates production settings (`validate_startup()`), runs `alembic upgrade head` (single owner!), imports profile photos, and starts Uvicorn.
   - `db` and `redis` attach **only** to the merchant's `internal: true` Docker network, so other merchants on the same VPS cannot reach them.
4. Append `deployments/<profile>/caddy-shared.conf` to `deploy/vps/Caddyfile.shared`, confirm DNS points to the VPS, and reload Caddy:
   ```bash
   docker compose -f deploy/vps/docker-compose.caddy.yml exec caddy \
     caddy validate --config /etc/caddy/Caddyfile
   docker compose -f deploy/vps/docker-compose.caddy.yml exec caddy \
     caddy reload --config /etc/caddy/Caddyfile
   ```
   Caddy automatically provisions and renews Let's Encrypt HTTPS certificates.
5. Verify deployment health, readiness, Alembic head parity, and public HTTPS security headers:
   ```bash
   COMPOSE_PROJECT_NAME=shop-<profile>-production \
   COMPOSE_FILE=deploy/vps/docker-compose.merchant.yml \
   ENV_FILE=deployments/<profile>/.env.production \
   PUBLIC_URL=https://<domain> \
   bash scripts/verify-deployment.sh
   ```
6. Bootstrap the merchant owner once:
   ```bash
   docker compose -p shop-<profile>-production \
     -f deploy/vps/docker-compose.merchant.yml \
     --env-file deployments/<profile>/.env.production \
     exec api python -m app.cli create-admin --email owner@<domain>
   ```

## 4. Staging Environment

Use `deployments/<profile>/.env.staging` with a separate project name (`shop-<profile>-staging`), separate DB/Redis/volumes, `ENVIRONMENT=development` (allows `ZARINPAL_SANDBOX=true`), strong generated secrets, and a staging subdomain (`staging.<domain>`). Never point staging at a production database, Redis, bucket, or live Zarinpal terminal.

## 5. Health & Readiness Monitoring

- **Liveness**: `GET /healthz` inside the API container (process alive).
- **Readiness**: `GET /readyz` inside the API container (DB query + Redis ping; returns `503` if Redis or DB stops).
- **Deep diagnostics**: `GET /api/healthz/deep` (requires staff `settings` permission in production; returns `404` anonymously).
- **External uptime monitor**: monitor `https://<domain>/` and `https://<domain>/login` with alerting on non-200 or TLS expiry < 14 days.
- **Operational alerts**: review failed notifications, `payment_review` queue, failed carrier submissions, backup log timestamps, and disk usage daily.

## 6. Security Notes

- Production automatically disables `/docs`, `/openapi.json`, demo seeding, mock SMS, mock payments, demo `shipping.json`, and insecure `TIPAX_SANDBOX=true` with live creds.
- `FORWARDED_ALLOW_IPS` defaults to `172.16.0.0/12,127.0.0.1` instead of `*`; narrow further to your exact Caddy subnet IP if needed.
- Next.js and Caddy both set baseline security headers (`nosniff`, `SAMEORIGIN`, `Permissions-Policy`, `Referrer-Policy`, plus HSTS and CSP at Caddy).
