#!/usr/bin/env bash
# Stream an encrypted custom-format PostgreSQL archive. No plaintext dump on disk.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
source scripts/backup-secret.sh

dir="${BACKUP_DIR:-.backups}"
mkdir -p "$dir"
tmp=$(mktemp "$dir/.partial-XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
destination="$dir/hoshcard-$(date -u +%Y%m%dT%H%M%SZ)-${tmp##*-}.dump.gpg"
docker compose exec -T db sh -ec 'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' |
  gpg --batch --yes --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 \
    --symmetric --cipher-algo AES256 --output "$tmp" 3<<<"$passphrase"
test -s "$tmp"
mv -- "$tmp" "$destination"
echo "$destination"
# Keep the latest two weeks of local copies. Off-host retention is independent.
find "$dir" -maxdepth 1 -type f -name 'hoshcard-*.dump.gpg' -mtime +13 -delete
