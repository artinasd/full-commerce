# Maintenance, Multi-Client Upgrades & Rollback Guide

One maintained Git repository powers all merchant installations. Each client stays on its own isolated runtime stack, database, Redis, media volume/bucket, domain, and secrets.

## 1. Branching & Release Discipline

- Keep shared framework fixes, security patches, and migrations on `main` (tagged with semantic releases, e.g., `v2.1.0`).
- **Never** hardcode merchant-specific secrets, prices, or legal copy inside `backend/app/` or `frontend/src/`. Put merchant identity and capabilities strictly in `frontend/stores/<profile>/` and runtime `.env` files.
- Keep custom Figma themes under unique IDs in `frontend/stores/themes.json` and `ThemeHome.tsx` / `storefront.css` so shared upgrades merge cleanly without breaking existing clients.
- Test every release in CI (all profiles + `verify_migrations.py` + backup/restore container job) **before** upgrading any paying client.

## 2. Rolling Out Shared Code Updates Across Multiple Clients

Upgrade **one merchant at a time** (staging first, then low-traffic pilot merchant, then remaining clients):

1. Check release notes and Alembic head change:
   ```bash
   python scripts/verify_migrations.py
   ```
2. On the VPS, pull the target release tag:
   ```bash
   git fetch --tags && git checkout v2.1.0
   ```
3. Run the automated upgrade script for **one** merchant:
   ```bash
   BACKUP_PASSPHRASE_FILE=/etc/shop-keys/<profile>.backup.key \
   COMPOSE_PROJECT_NAME=shop-<profile>-production \
   COMPOSE_FILE=deploy/vps/docker-compose.merchant.yml \
   ENV_FILE=deployments/<profile>/.env.production \
   STORE_PROFILE=<profile> \
   BACKUP_DIR=/var/backups/shops/<profile> \
   PUBLIC_URL=https://<domain> \
   bash scripts/upgrade.sh
   ```
   `upgrade.sh` executes:
   - Encrypted DB (+ optional media) backup with SHA-256 + `alembic_version` manifest
   - Dynamic Alembic single-head graph check & Compose validation
   - Image rebuild for `api` and `web`
   - Single-owner `alembic upgrade head` inside `api` startup
   - `scripts/verify-deployment.sh` (`/healthz`, `/readyz`, web HTTP 200, live `alembic_version` parity, HTTPS security headers)
4. Smoke-test one product page, cart quote, and `/admin` login before moving to the next merchant.

## 3. Rollback Procedure

Prefer **forward-fix** for minor UI issues. For schema/data regressions after an upgrade:

```bash
BACKUP_PASSPHRASE_FILE=/etc/shop-keys/<profile>.backup.key \
COMPOSE_PROJECT_NAME=shop-<profile>-production \
COMPOSE_FILE=deploy/vps/docker-compose.merchant.yml \
ENV_FILE=deployments/<profile>/.env.production \
bash scripts/rollback.sh /var/backups/shops/<profile>/PRE_UPGRADE.dump.gpg rollback_check
```

Then follow the printed checklist: pause writes, reconcile any Zarinpal settlements occurring after the backup timestamp, checkout the previous release tag, verify row counts + `VAULT_KEY` decryption, cut over, and re-run `verify-deployment.sh`.

## 4. Routine Maintenance Cadence

| Cadence | Task |
| --- | --- |
| Daily (automated) | Encrypted backup per merchant + off-host copy + disk/uptime alert |
| Weekly | Check backup logs, `payment_review` queue, failed notifications, failed carrier syncs |
| Monthly | OS/Docker security updates, check TLS renewal, review dependency CVEs (`pip-audit`/`npm audit`), verify worker purge logs |
| Quarterly | Non-destructive restore drill into a fresh DB + `VAULT_KEY` decryption check + test admin role list |
| Yearly | Rotate non-vault secrets (`SECRET_KEY`, `JWT_SECRET`, API keys) with coordinated logout; **do not** casually rotate `VAULT_KEY` without a full re-encryption migration |

## 5. Preserving `HooshCard` and Historical Data

- Never repurpose a populated database with a different `STORE_PROFILE`.
- Keep `VAULT_KEY` stable for every merchant across every upgrade.
- Never remove or modify historical Alembic revisions (`backend/alembic/versions/`). Always add new linear revisions with offline-mode guards and downgrade safety checks.
