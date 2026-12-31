#!/usr/bin/env bash
# Guided rollback helper: restores an encrypted backup to a fresh verification DB
# without overwriting live data, then prints exact cutover verification steps.
set -euo pipefail
cd "$(dirname "$0")/.."

archive="${1:?Usage: bash scripts/rollback.sh <backup.dump.gpg> <verify_db_name>}"
target="${2:?Provide a fresh verification DB name (e.g. rollback_verify_20261231)}"

bash scripts/restore.sh "$archive" "$target" --allow-revision-drift

cat <<EOF

Rollback rehearsal database '$target' is ready.
Next manual steps before reopening traffic:
  1. Stop writes (scale down web/bot/worker or enter maintenance mode).
  2. Reconcile any payments settled AFTER the backup timestamp in Zarinpal panel.
  3. Checkout the previous git release tag matching the backup's alembic_revision.
  4. Verify row counts, wallet balances, and AES-256-GCM vault decryption with the SAME VAULT_KEY.
  5. Restore matching digitaldata media archive if digital products/courses were updated.
  6. Point POSTGRES_DB to '$target' (or rename DBs cleanly), restart services, and run scripts/verify-deployment.sh.
EOF
