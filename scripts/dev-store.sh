#!/usr/bin/env bash
# Single-command isolated dev store creator and launcher (Linux/macOS).
# Usage: bash scripts/dev-store.sh <preset> <profile-id> [web-port] [api-port]
set -euo pipefail
preset="${1:?Provide preset (retail, handmade, cosmetics, jewelry, boutique, books, license-keys, digital-accounts, mobile-accessories, furniture, electronics, downloads, large-fashion, grocery, online-courses)}"
profile="${2:?Provide new profile ID}"
web_port="${3:-3000}"
api_port="${4:-8000}"

root="$(cd "$(dirname "$0")/.." && pwd)"
python="$root/backend/.venv/bin/python"
if [[ ! -x "$python" ]]; then python=python3; fi

if [[ ! -f "$root/frontend/stores/$profile/store.json" ]]; then
  (cd "$root/backend" && "$python" -m app.cli onboard \
    --preset "$preset" --profile "$profile" \
    --name "${preset} Demo" --domain "${profile}.local.test" \
    --contact "support@${profile}.local.test" --no-deploy)
fi

export STORE_PROFILE="$profile"
export STORE_DIRECTORY="$root/frontend/stores"
export DATABASE_URL="sqlite+aiosqlite:///$root/backend/preview-${profile}.db"
export ENVIRONMENT="development"
export FRONTEND_URL="http://127.0.0.1:${web_port}"
export API_URL="http://127.0.0.1:${api_port}"
export API_INTERNAL_URL="http://127.0.0.1:${api_port}"
export RATE_SOURCE="manual"
export SMS_PROVIDER="mock"
export CRYPTO_VERIFIED_RELAY_ENABLED="false"

(cd "$root/backend" && "$python" -m alembic upgrade head && "$python" -m app.cli seed)
(cd "$root/backend" && "$python" -m uvicorn app.main:app --host 127.0.0.1 --port "$api_port") &
api_pid=$!
trap 'kill "$api_pid" 2>/dev/null || true' EXIT

for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${api_port}/healthz" >/dev/null 2>&1; then break; fi
  sleep 0.5
done

cd "$root/frontend"
echo "Preview $profile at http://127.0.0.1:${web_port} (API: $api_port). Ctrl+C to stop."
exec node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p "$web_port"
