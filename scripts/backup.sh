#!/usr/bin/env bash
# Stream an encrypted custom-format PostgreSQL archive (no plaintext dump on disk).
# Multi-merchant aware: set ENV_FILE, COMPOSE_PROJECT_NAME, COMPOSE_FILE, BACKUP_DIR as needed.
# Optional: pass --with-media to also archive the private digitaldata Docker volume.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
source scripts/backup-secret.sh

with_media=0
for arg in "$@"; do
  case "$arg" in
    --with-media) with_media=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

compose_cmd=(docker compose)
[[ -n "${COMPOSE_FILE:-}" ]] && compose_cmd+=(-f "$COMPOSE_FILE")
[[ -n "${COMPOSE_PROJECT_NAME:-}" ]] && compose_cmd+=(-p "$COMPOSE_PROJECT_NAME")
[[ -n "${ENV_FILE:-}" ]] && compose_cmd+=(--env-file "$ENV_FILE")

prefix="${STORE_PROFILE:-${COMPOSE_PROJECT_NAME:-shop}}"
dir="${BACKUP_DIR:-.backups/${prefix}}"
mkdir -p "$dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
tmp=$(mktemp "$dir/.partial-XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
destination="$dir/${prefix}-${stamp}-${tmp##*-}.dump.gpg"

revision=$("${compose_cmd[@]}" exec -T db sh -ec 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version"')
test -n "$revision"

"${compose_cmd[@]}" exec -T db sh -ec 'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' |
  gpg --batch --yes --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 \
    --symmetric --cipher-algo AES256 --output "$tmp" 3<<<"$passphrase"
test -s "$tmp"
mv -- "$tmp" "$destination"

sha256=$(sha256sum "$destination" | awk '{print $1}')
media_file=""
if [[ "$with_media" -eq 1 ]]; then
  media_tmp=$(mktemp "$dir/.partial-media-XXXXXXXX")
  media_file="$dir/${prefix}-${stamp}-media.tar.gz.gpg"
  "${compose_cmd[@]}" exec -T api sh -ec 'exec tar -czf - -C /app/private-digital files' |
    gpg --batch --yes --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 \
      --symmetric --cipher-algo AES256 --output "$media_tmp" 3<<<"$passphrase"
  test -s "$media_tmp"
  mv -- "$media_tmp" "$media_file"
fi

cat > "${destination}.meta.json" <<EOF
{
  "profile": "${prefix}",
  "created_utc": "${stamp}",
  "alembic_revision": "${revision}",
  "archive": "$(basename "$destination")",
  "sha256": "${sha256}",
  "media_archive": "$(basename "${media_file:-}")"
}
EOF

echo "$destination"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
find "$dir" -maxdepth 1 -type f \( -name "${prefix}-*.dump.gpg" -o -name "${prefix}-*.dump.gpg.meta.json" -o -name "${prefix}-*-media.tar.gz.gpg" \) -mtime +"$((retention_days - 1))" -delete
