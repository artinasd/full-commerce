#!/usr/bin/env bash
# Restore an encrypted .dump.gpg backup to a brand-new database (never overwrites the live DB).
# Validates GPG decryption, optional SHA-256 metadata, and Alembic revision consistency.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
source scripts/backup-secret.sh

archive="${1:?Provide an encrypted .dump.gpg file}"
target="${2:?Provide a new target database name}"
shift 2 || true
allow_revision_drift=0
for arg in "$@"; do
  case "$arg" in
    --allow-revision-drift) allow_revision_drift=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

[[ -f "$archive" && "$target" =~ ^[a-z][a-z0-9_]{0,62}$ ]] || {
  echo "Invalid archive or database name" >&2
  exit 1
}

meta="${archive}.meta.json"
expected_meta_rev=""
if [[ -f "$meta" ]]; then
  expected_sha=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "$meta")
  actual_sha=$(sha256sum "$archive" | awk '{print $1}')
  if [[ "$expected_sha" != "$actual_sha" ]]; then
    echo "ERROR: SHA-256 mismatch for $archive" >&2
    exit 1
  fi
  expected_meta_rev=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["alembic_revision"])' "$meta")
fi

compose_cmd=(docker compose)
[[ -n "${COMPOSE_FILE:-}" ]] && compose_cmd+=(-f "$COMPOSE_FILE")
[[ -n "${COMPOSE_PROJECT_NAME:-}" ]] && compose_cmd+=(-p "$COMPOSE_PROJECT_NAME")
[[ -n "${ENV_FILE:-}" ]] && compose_cmd+=(--env-file "$ENV_FILE")

"${compose_cmd[@]}" exec -T db sh -ec 'exec createdb -U "$POSTGRES_USER" -T template0 "$1"' sh "$target"

decrypt() {
  gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 \
    --decrypt "$archive" 3<<<"$passphrase"
}
decrypt > /dev/null
decrypt | "${compose_cmd[@]}" exec -T db sh -ec \
  'exec pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U "$POSTGRES_USER" -d "$1"' sh "$target"

restored_rev=$("${compose_cmd[@]}" exec -T db sh -ec 'psql -U "$POSTGRES_USER" -d "$1" -Atc "SELECT version_num FROM alembic_version"' sh "$target")
if [[ -n "$expected_meta_rev" && "$restored_rev" != "$expected_meta_rev" ]]; then
  echo "ERROR: restored DB revision '$restored_rev' != backup metadata '$expected_meta_rev'" >&2
  exit 1
fi
if [[ "$allow_revision_drift" -eq 0 ]]; then
  python3 scripts/verify_migrations.py --check-db-revision "$restored_rev"
fi

echo "Restored into $target (alembic_version=$restored_rev). Verify counts & vault decryption before cutover."
