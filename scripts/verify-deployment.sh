#!/usr/bin/env bash
# Verify liveness, readiness, Alembic head consistency, and web/header responses.
set -euo pipefail
cd "$(dirname "$0")/.."

compose_cmd=(docker compose)
[[ -n "${COMPOSE_FILE:-}" ]] && compose_cmd+=(-f "$COMPOSE_FILE")
[[ -n "${COMPOSE_PROJECT_NAME:-}" ]] && compose_cmd+=(-p "$COMPOSE_PROJECT_NAME")
[[ -n "${ENV_FILE:-}" ]] && compose_cmd+=(--env-file "$ENV_FILE")

echo "[1/4] Checking API liveness and readiness..."
"${compose_cmd[@]}" exec -T api curl -fsS http://127.0.0.1:8000/healthz
echo
"${compose_cmd[@]}" exec -T api curl -fsS http://127.0.0.1:8000/readyz
echo

echo "[2/4] Checking web service response..."
"${compose_cmd[@]}" exec -T web node -e 'fetch("http://127.0.0.1:3000/login").then(r => {if (!r.ok) process.exit(1); console.log("web status:", r.status)})'

echo "[3/4] Verifying live DB alembic_version matches single codebase head..."
live_rev=$("${compose_cmd[@]}" exec -T db sh -ec 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version"')
python3 scripts/verify_migrations.py --check-db-revision "$live_rev"

if [[ -n "${PUBLIC_URL:-}" ]]; then
  echo "[4/4] Checking public HTTPS endpoint and security headers at ${PUBLIC_URL}..."
  headers=$(curl -fsSI "${PUBLIC_URL}/login")
  echo "$headers" | grep -iq "strict-transport-security" || { echo "Missing HSTS header" >&2; exit 1; }
  echo "$headers" | grep -iq "x-content-type-options: nosniff" || { echo "Missing nosniff header" >&2; exit 1; }
  echo "Public HTTPS headers verified."
else
  echo "[4/4] PUBLIC_URL not set; skipping external HTTPS probe."
fi
echo "Deployment verification passed."
