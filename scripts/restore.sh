#!/usr/bin/env bash
# Always restore to a fresh database. Never replace the running store.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
source scripts/backup-secret.sh
archive="${1:?Provide an encrypted .dump.gpg file}"
target="${2:?Provide a new database name}"
[[ -f "$archive" && "$target" =~ ^[a-z][a-z0-9_]{0,62}$ ]] || {
  echo "Invalid archive or database name" >&2
  exit 1
}
docker compose exec -T db sh -ec 'exec createdb -U "$POSTGRES_USER" -T template0 "$1"' sh "$target"
# Only restore trusted archives. Check authentication before applying any SQL.
decrypt() {
  gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 \
    --decrypt "$archive" 3<<<"$passphrase"
}
decrypt > /dev/null
decrypt | docker compose exec -T db sh -ec \
  'exec pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U "$POSTGRES_USER" -d "$1"' sh "$target"
echo "Restored into $target. Validate it before switching application traffic."
