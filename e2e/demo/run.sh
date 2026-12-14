#!/usr/bin/env bash
# Makes docs/assets/screenshots/*.png and demo.gif from demo data, on an empty database of its own.
# Needs: PostgreSQL (DEMO_DB_URL, an empty database that may be overwritten), the backend's Python packages,
# Node with the e2e packages (cd e2e && npm ci) and ffmpeg for the GIF.
#   DEMO_DB_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1/homepage_demo e2e/demo/run.sh
# PYTHON (default python3) and PW_CHROMIUM (a Chromium binary) can be set too.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${PYTHON:-python3}"
: "${DEMO_DB_URL:?set DEMO_DB_URL to an empty PostgreSQL database}"
TMP="$(mktemp -d)"
API_PORT=8000
PIDS=()
stop() {
  for p in "${PIDS[@]}"; do pkill -P "$p" 2>/dev/null || true; kill "$p" 2>/dev/null || true; done
  rm -rf "$TMP"
}
trap stop EXIT

export HOMEPAGE_DATABASE_URL="$DEMO_DB_URL"
export HOMEPAGE_SECRET_KEY_FILE="$TMP/secret.key" HOMEPAGE_SETUP_TOKEN_FILE="$TMP/setup-token"
export HOMEPAGE_COOKIE_SECURE=false HOMEPAGE_TAAL="${HOMEPAGE_TAAL:-en}" SETUP_TOKEN=demo-setup-token
echo "$SETUP_TOKEN" > "$TMP/setup-token"
"$PY" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > "$TMP/secret.key"

cd "$ROOT/backend"
"$PY" -m alembic upgrade head >/dev/null
"$PY" -m app.demo --target "http://127.0.0.1:$API_PORT/api/ping"
"$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" > "$TMP/api.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 30); do curl -fs -o /dev/null "http://127.0.0.1:$API_PORT/api/ping" && break; sleep 1; done

cd "$ROOT/frontend"
[ -d dist ] || npm run build >/dev/null
npx vite preview --host 127.0.0.1 --port 4173 --strictPort > "$TMP/vite.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 30); do curl -fs -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done

cd "$ROOT/e2e"
node demo/demo.mjs
