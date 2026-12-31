# Backup, Encryption & Disaster Recovery Guide

Every merchant stack has its own PostgreSQL database, Redis persistence volume, `VAULT_KEY`, private digital files (`digitaldata` volume or S3 bucket), and dedicated backup encryption passphrase.

## 1. Encryption Key Hygiene

Generate a dedicated single-line backup passphrase per merchant outside the repository (`chmod 600`):

```bash
umask 077
sudo mkdir -p /etc/shop-keys
sudo sh -c 'openssl rand -hex 48 > /etc/shop-keys/rose-beauty.backup.key'
sudo chmod 600 /etc/shop-keys/rose-beauty.backup.key
```

Store a copy of **both** `VAULT_KEY` (from `.env.production`) and the `.backup.key` file offline in an encrypted password manager. A database backup without `VAULT_KEY` cannot decrypt inventory items, addresses, customer notes, or provider credentials.

## 2. Running an Encrypted Backup

`scripts/backup.sh` streams `pg_dump -Fc` directly into GnuPG symmetric AES-256 encryption — **no plaintext dump is ever written to disk**. It also creates a `.meta.json` manifest recording the `alembic_version` and SHA-256 checksum. Pass `--with-media` for stores with local `digitaldata` files or courses.

```bash
BACKUP_PASSPHRASE_FILE=/etc/shop-keys/rose-beauty.backup.key \
COMPOSE_PROJECT_NAME=shop-rose-beauty-production \
COMPOSE_FILE=deploy/vps/docker-compose.merchant.yml \
ENV_FILE=deployments/rose-beauty/.env.production \
STORE_PROFILE=rose-beauty \
BACKUP_DIR=/var/backups/shops/rose-beauty \
bash scripts/backup.sh --with-media
```

## 3. Scheduled Automated Backups

Copy and adapt [deploy/backup-cron.example](../deploy/backup-cron.example) into `/etc/cron.d/shop-backups`. Stagger merchant schedules (e.g., `03:00`, `03:15`, `03:30`) to avoid simultaneous disk/CPU spikes.

- Local retention defaults to **14 days** (`BACKUP_RETENTION_DAYS=14`).
- **Off-host copy (mandatory for commercial SLAs):** sync `/var/backups/shops/<profile>` daily (e.g., `rclone`, `restic`, or encrypted S3 bucket in a separate region/account) and alert on missing backups older than 26 hours.
- If using S3 for digital files/courses, enable bucket **versioning** and cross-bucket replication separately.

## 4. Non-Destructive Restore Drill

`scripts/restore.sh` **always** restores into a brand-new database — it never overwrites a live store. It verifies:
1. SHA-256 checksum against `.meta.json` (if present).
2. Full GPG AES-256 decryption before executing any SQL.
3. Restored `alembic_version` matches the backup metadata **and** the codebase's single Alembic head (`scripts/verify_migrations.py`).

```bash
BACKUP_PASSPHRASE_FILE=/etc/shop-keys/rose-beauty.backup.key \
COMPOSE_PROJECT_NAME=shop-rose-beauty-production \
COMPOSE_FILE=deploy/vps/docker-compose.merchant.yml \
ENV_FILE=deployments/rose-beauty/.env.production \
bash scripts/restore.sh /var/backups/shops/rose-beauty/FILE.dump.gpg restore_drill_20261231
```

Validate the restored DB:
- Check row counts (`orders`, `payments`, `inventory_items`, `users`).
- Confirm exact sum of `wallet_balance` and settled `payments`.
- Verify AES-256-GCM decryption of one inventory item using the merchant's `VAULT_KEY` in an isolated API instance (disconnected from live SMTP/SMS/Zarinpal/workers).
- Run a restore drill at least once before launch and **quarterly** thereafter.

## 5. Emergency Recovery & Rollback

Use `scripts/rollback.sh <archive.dump.gpg> <verify_db_name>` to restore an older revision cleanly (passes `--allow-revision-drift` intentionally). Before switching traffic:
1. Halt writes (stop `web`, `bot`, or enable maintenance response).
2. Reconcile **every payment** settled in Zarinpal after the backup timestamp.
3. Check out the matching release tag for the backup's `alembic_revision`.
4. Restore matching `digitaldata` media archive if files/courses changed.
5. Re-verify with `scripts/verify-deployment.sh`.

## 6. Redis Note

Redis runs with `--appendonly yes --maxmemory-policy noeviction` for auth revocations, rate limits, OTPs, and worker leases. If Redis data is lost, active JWT revocations expire until token TTL and users may re-login; persistent commerce data lives strictly in PostgreSQL.
