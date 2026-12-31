#!/usr/bin/env bash
# The API entrypoint owns the migration. Always take a backup before upgrade.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
  echo ".env not found. Copy .env.example to .env and fill in the values first." >&2
  exit 1
fi

git pull --ff-only
docker compose config --quiet
docker compose build
docker compose up -d --wait --wait-timeout 180
docker compose ps
echo "Deploy complete."
