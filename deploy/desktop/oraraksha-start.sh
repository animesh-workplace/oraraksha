#!/usr/bin/env bash
# Starts OraRaksha services (Redis, FastAPI API, Celery Worker, Nuxt Web) inside WSL2.
# Usage: /usr/local/bin/oraraksha-start.sh <wsl_oraraksha_dir> [wsl_resources_dir] [web_port] [api_port]
set -euo pipefail

export COLUMNS=120

BASE_DIR="${1:-/app}"
RES_DIR="${2:-$BASE_DIR/resources}"
WEB_PORT="${3:-8003}"
API_PORT="${4:-8004}"

mkdir -p "$BASE_DIR/data/db" "$BASE_DIR/data/projects" "$BASE_DIR/data/.tmp" "$BASE_DIR/data/backups" "$RES_DIR"
mkdir -p /app/data-local/db
mkdir -p /dev/shm && chmod 1777 /dev/shm
mountpoint -q /dev/shm 2>/dev/null || mount -t tmpfs -o rw,nosuid,nodev tmpfs /dev/shm 2>/dev/null || true

# If /app/data or /app/resources is a real directory (from Dockerfile.wsl mkdir), ln -sfn would nest inside it!
if [[ -d /app/data && ! -L /app/data ]]; then
  if [[ -d /app/data/projects ]]; then
    cp -rn /app/data/projects/. "$BASE_DIR/data/projects/" 2>/dev/null || true
  fi
  rm -rf /app/data
fi
if [[ -d /app/resources && ! -L /app/resources ]]; then
  rm -rf /app/resources
fi
ln -sfn "$BASE_DIR/data" /app/data
ln -sfn "$RES_DIR" /app/resources

# Migrate legacy DB from /mnt/* (9P) to ext4 (/app/data-local/db) if present
if [[ -s /app/data/db/standalone.db && ! -s /app/data-local/db/standalone.db ]]; then
  echo "==> Migrating existing SQLite database from Windows mount to WSL2 ext4..."
  cp -f /app/data/db/standalone.db /app/data-local/db/standalone.db
fi

# Ensure Pixi environment completed cleanly (verified via marker file, not just bin/python)
if [[ ! -f /app/workflow/.pixi/envs/default/.install-complete ]]; then
  echo "==> Installing bioinformatics toolchain via Pixi (one-time)..."
  rm -rf /app/workflow/.pixi/envs
  cd /app/workflow
  if ! COLUMNS=120 pixi install -e default; then
    echo "==> Retrying Pixi install with --link-mode copy..."
    rm -rf /app/workflow/.pixi/envs
    COLUMNS=120 pixi install -e default --link-mode copy
  fi
  touch /app/workflow/.pixi/envs/default/.install-complete
fi

# Route /usr/bin/perl to Pixi Perl so ANNOVAR coding_change.pl finds Pod/Usage.pm
printf '#!/bin/sh\nexec /app/workflow/.pixi/envs/default/bin/perl "$@"\n' > /usr/bin/perl
chmod 0755 /usr/bin/perl
chmod +x /app/resources/mapinsights/* 2>/dev/null || true

export PATH="/app/workflow/.pixi/envs/default/bin:/app/resources/annovar:/usr/local/bin:$PATH"
export PYTHONPATH="/app/backend:/app/packages/oraraksha-workflow-core/src"
export API_PREFIX="/api"
export COOKIE_PATH="/"
export COOKIE_SECURE="false"
export AUTH_DISABLED="true"
# Desktop licensing: analyses are gated by the access-key lease written by the app (see license_gate.py)
export LICENSE_ENFORCE="${LICENSE_ENFORCE:-true}"
export LICENSE_FILE="/app/data/.tmp/license.json"
export RUNNER_MODE="celery"
export REDIS_URL="redis://127.0.0.1:6379/0"
# Keep SQLite WAL database on WSL2 ext4 (/app/data-local/db); 9P (/mnt/*) does not support WAL -shm mmap
export DATABASE_URL="sqlite:////app/data-local/db/standalone.db"
export DATA_DIR="/app/data"
export PROJECTS_DIR="/app/data/projects"
export WORKFLOW_DIR="/app/workflow"
export RESOURCES_DIR="/app/resources"
export HOST_HOME="/mnt/c/Users"
export TMPDIR="/app/data/.tmp"
AUTO_THREADS="$(nproc 2>/dev/null || echo 4)"
if [ "$AUTO_THREADS" -gt 4 ]; then AUTO_THREADS=$((AUTO_THREADS - 2)); fi
export THREADS="${THREADS:-$AUTO_THREADS}"
export JAVA_MAX_HEAP="${JAVA_MAX_HEAP:-8g}"

LOG_DIR="$BASE_DIR/data/.tmp"

# Probe an HTTP endpoint up to 3 times over ~4s; succeed on the first OK.
# A single failed probe may just be a transient 'database is locked' while a
# Celery job writes to SQLite — only restart a service that stays unreachable.
probe_retry() {
  local url="$1"
  for i in 1 2 3; do
    if curl -sf "$url" >/dev/null 2>&1; then
      return 0
    fi
    [[ $i -lt 3 ]] && sleep 2
  done
  return 1
}

# 1. Redis
if ! redis-cli ping >/dev/null 2>&1; then
  redis-server --daemonize yes --save "" --appendonly no --dir /tmp --bind 127.0.0.1 --port 6379
fi

# 2. DB migrations + FastAPI API (bind 0.0.0.0 for reliable WSL2 <-> Windows localhost forwarding)
cd /app/backend
/app/workflow/.pixi/envs/default/bin/alembic upgrade head
if ! probe_retry "http://127.0.0.1:${API_PORT}/api/health"; then
  # Graceful restart: SIGTERM first, wait 3s, then SIGKILL
  pkill -TERM -f '[u]vicorn app.main:app' || true
  sleep 3
  pkill -KILL -f '[u]vicorn app.main:app' || true
  setsid -f /app/workflow/.pixi/envs/default/bin/uvicorn app.main:app --host 0.0.0.0 --port "$API_PORT" \
    >"$LOG_DIR/api.log" 2>&1 </dev/null
fi

# 3. Celery Worker
# Note: No HTTP health endpoint exists for Celery. We use pgrep as a basic liveness check;
# a stuck worker (lost Redis, deadlock) won't be detected here. Consider adding a custom
# health endpoint in the worker if needed.
if ! pgrep -f "celery.*app.worker.celery_app" >/dev/null 2>&1; then
  setsid -f /app/workflow/.pixi/envs/default/bin/celery -A app.worker.celery_app:celery_app worker \
    --pool=solo --loglevel=INFO --concurrency=1 --prefetch-multiplier=1 \
    >"$LOG_DIR/worker.log" 2>&1 </dev/null
fi

# 4. Nuxt Web (Bun)
if ! probe_retry "http://127.0.0.1:${WEB_PORT}/"; then
  # Graceful restart: SIGTERM first, wait 3s, then SIGKILL
  pkill -TERM -f '[/]app/frontend/.output/server/index.mjs' || true
  sleep 3
  pkill -KILL -f '[/]app/frontend/.output/server/index.mjs' || true
  cd /app/frontend
  HOST=0.0.0.0 NITRO_HOST=0.0.0.0 PORT="$WEB_PORT" NITRO_PORT="$WEB_PORT" \
  NUXT_APP_BASE_URL="/" \
  NUXT_PUBLIC_API_BASE="http://127.0.0.1:${API_PORT}/api" \
  NUXT_PUBLIC_WS_ORIGIN="ws://127.0.0.1:${API_PORT}" \
  NUXT_PUBLIC_STANDALONE_MODE="true" \
  NUXT_PUBLIC_DESKTOP_MODE="true" \
  API_INTERNAL_ORIGIN="http://127.0.0.1:${API_PORT}" \
  setsid -f /usr/local/bin/bun /app/frontend/.output/server/index.mjs \
    >"$LOG_DIR/web.log" 2>&1 </dev/null
fi

# Wait briefly inside WSL2 to confirm both API and Web are listening
for i in $(seq 1 25); do
  if curl -sf "http://127.0.0.1:${API_PORT}/api/health" >/dev/null 2>&1 \
     && curl -sf "http://127.0.0.1:${WEB_PORT}/" >/dev/null 2>&1; then
    echo "==> OraRaksha WSL2 services healthy (web=http://127.0.0.1:${WEB_PORT}, api=http://127.0.0.1:${API_PORT})."
    exit 0
  fi
  sleep 1
done

echo "ERROR: Services did not become healthy within 25s." >&2
echo "--- api.log ---" >&2
tail -n 30 "$LOG_DIR/api.log" >&2 || true
echo "--- web.log ---" >&2
tail -n 30 "$LOG_DIR/web.log" >&2 || true
exit 1
