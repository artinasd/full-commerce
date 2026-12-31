#!/usr/bin/env bash
# Safe versioned merchant upgrade: backup -> validate config -> build -> migrate (via API) -> verify.
set -euo pipefail
cd "$(dirname "$0")/.."

env_file="${ENV_FILE:-.env}"
if [[ ! -f "$env_file" ]]; then
  echo "Env file not found: $env_file" >&2
  exit 1
fi
export ENV_FILE="$env_file"

compose_cmd=(docker compose --env-file "$env_file")
[[ -n "${COMPOSE_FILE:-}" ]] && compose_cmd+=(-f "$COMPOSE_FILE")
[[ -n "${COMPOSE_PROJECT_NAME:-}" ]] && compose_cmd+=(-p "$COMPOSE_PROJECT_NAME")

echo "Step 1: Taking pre-upgrade encrypted backup..."
archive=$(bash scripts/backup.sh --with-media)
echo "Backup saved: $archive"

echo "Step 2: Validating Compose configuration and Alembic graph..."
python3 scripts/verify_migrations.py
"${compose_cmd[@]}" config --quiet

echo "Step 3: Building updated images..."
"${compose_cmd[@]}" build api web

echo "Step 4: Rolling out API (owns alembic upgrade head) and web..."
"${compose_cmd[@]}" up -d --wait --wait-timeout 180 api web

echo "Step 5: Verifying readiness, schema revision, and web health..."
bash scripts/verify-deployment.sh
echo "Upgrade complete. Pre-upgrade backup: $archive"
