#!/usr/bin/env bash
# Starts OraRaksha native Linux services (Redis, FastAPI API, Celery Worker, Nuxt Web)
# inside ORARAKSHA_HOME with zero Docker, Podman, or root privileges.
# Usage: oraraksha-linux-start.sh <root_dir> <resources_dir> <web_port> <api_port> <redis_port> <bun_bin> <pixi_bin>
set -euo pipefail

export COLUMNS=120
unset PYTHONHOME PYTHONPATH PERLLIB PERL5LIB LD_LIBRARY_PATH LD_PRELOAD \
  APPDIR APPIMAGE OWD GSETTINGS_SCHEMA_DIR GI_TYPELIB_PATH GIO_MODULE_DIR \
  GTK_DATA_PREFIX GTK_THEME GTK_EXE_PREFIX GTK_PATH GTK_IM_MODULE_FILE \
  GDK_PIXBUF_MODULE_FILE QT_PLUGIN_PATH GST_PLUGIN_SYSTEM_PATH \
  R_HOME R_LIBS R_LIBS_USER R_LIBS_SITE R_ENVIRON R_ENVIRON_USER R_PROFILE R_PROFILE_USER \
  JAVA_HOME _JAVA_OPTIONS CONDA_PREFIX CONDA_DEFAULT_ENV VIRTUAL_ENV
export R_LIBS_USER=""

ROOT_DIR="${1:?root_dir required}"
RES_DIR="${2:?resources_dir required}"
WEB_PORT="${3:-8003}"
API_PORT="${4:-8004}"
REDIS_PORT="${5:-6379}"
BUN_BIN="${6:-bun}"
PIXI_BIN="${7:-$ROOT_DIR/app/bin/pixi}"
if [[ ! -x "$PIXI_BIN" ]] && [[ -x "$ROOT_DIR/app/bin/pixi" ]]; then
  PIXI_BIN="$ROOT_DIR/app/bin/pixi"
fi

APP_DIR="$ROOT_DIR/app"
DATA_DIR="$ROOT_DIR/data"
RUN_DIR="$ROOT_DIR/run"
LOG_DIR="$DATA_DIR/.tmp"
mkdir -p "$DATA_DIR/db" "$DATA_DIR/projects" "$LOG_DIR" "$DATA_DIR/backups" "$RUN_DIR"

LOCK_HASH=""
if [[ -f "$APP_DIR/workflow/pixi.lock" ]]; then
  LOCK_HASH="$(sha256sum "$APP_DIR/workflow/pixi.lock" | awk '{print $1}')"
fi
MARKER="$APP_DIR/workflow/.pixi/envs/default/.install-complete"
ENV_BIN="$APP_DIR/workflow/.pixi/envs/default/bin"

if [[ ! -x "$ENV_BIN/python" ]] || [[ ! -f "$MARKER" ]] || [[ "$(cat "$MARKER" 2>/dev/null || true)" != "$LOCK_HASH" ]]; then
  echo "==> Installing/updating bioinformatics & API runtime via Pixi (streaming logs)..."
  cd "$APP_DIR/workflow"
  if ! COLUMNS=120 "$PIXI_BIN" install --locked -e default -v; then
    echo "==> Retrying Pixi install with --link-mode copy..."
    rm -rf "$APP_DIR/workflow/.pixi/envs"
    COLUMNS=120 "$PIXI_BIN" install --locked -e default --link-mode copy -v
  fi
  mkdir -p "$(dirname "$MARKER")"
  printf '%s' "$LOCK_HASH" > "$MARKER"
fi

chmod +x "$RES_DIR/mapinsights/"* 2>/dev/null || true
chmod +x "$RES_DIR/annovar/"* 2>/dev/null || true

export PATH="$ENV_BIN:$RES_DIR/annovar:$ROOT_DIR/bin:$PATH"
export PYTHONPATH="$APP_DIR/backend:$APP_DIR/packages/oraraksha-workflow-core/src"
export API_PREFIX="/api"
export COOKIE_PATH="/"
export COOKIE_SECURE="false"
export AUTH_DISABLED="true"
export LICENSE_ENFORCE="${LICENSE_ENFORCE:-true}"
export LICENSE_FILE="$DATA_DIR/.tmp/license.json"
export RUNNER_MODE="celery"
export REDIS_URL="redis://127.0.0.1:${REDIS_PORT}/0"
export DATABASE_URL="sqlite:////${DATA_DIR}/db/standalone.db"
export DATA_DIR
export PROJECTS_DIR="$DATA_DIR/projects"
export WORKFLOW_DIR="$APP_DIR/workflow"
export RESOURCES_DIR="$RES_DIR"
export HOST_HOME="${HOST_HOME:-$HOME}"
export TMPDIR="$LOG_DIR"
AUTO_THREADS="$(nproc 2>/dev/null || echo 4)"
if [[ "$AUTO_THREADS" -gt 4 ]]; then AUTO_THREADS=$((AUTO_THREADS - 2)); fi
export THREADS="${THREADS:-$AUTO_THREADS}"
export JAVA_MAX_HEAP="${JAVA_MAX_HEAP:-8g}"
export MIN_FREE_GB_TO_START="${MIN_FREE_GB_TO_START:-5}"
export ALLOWED_ORIGINS="[\"http://127.0.0.1:${WEB_PORT}\",\"http://localhost:${WEB_PORT}\"]"

# Stop any stale services from a previous unclean exit before starting
if [[ -x "$APP_DIR/oraraksha-linux-stop.sh" ]]; then
  "$APP_DIR/oraraksha-linux-stop.sh" "$ROOT_DIR" || true
fi

# 1. Redis
nohup "$ENV_BIN/redis-server" \
  --save "" --appendonly no \
  --dir "$LOG_DIR" \
  --bind 127.0.0.1 --port "$REDIS_PORT" \
  </dev/null >"$LOG_DIR/redis.log" 2>&1 &
echo $! > "$RUN_DIR/redis.pid"

for _ in $(seq 1 25); do
  if "$ENV_BIN/redis-cli" -h 127.0.0.1 -p "$REDIS_PORT" ping >/dev/null 2>&1; then
    break
  fi
  sleep 0.2
done
if ! "$ENV_BIN/redis-cli" -h 127.0.0.1 -p "$REDIS_PORT" ping >/dev/null 2>&1; then
  echo "ERROR: Redis did not become ready on port $REDIS_PORT." >&2
  tail -n 30 "$LOG_DIR/redis.log" >&2 || true
  exit 1
fi

# 2. DB migrations + FastAPI API
cd "$APP_DIR/backend"
"$ENV_BIN/alembic" upgrade head
nohup "$ENV_BIN/uvicorn" app.main:app \
  --host 127.0.0.1 --port "$API_PORT" \
  </dev/null >"$LOG_DIR/api.log" 2>&1 &
echo $! > "$RUN_DIR/api.pid"

# 3. Celery worker
nohup "$ENV_BIN/celery" -A app.worker.celery_app:celery_app worker \
  --pool=solo --loglevel=INFO --concurrency=1 --prefetch-multiplier=1 \
  </dev/null >"$LOG_DIR/worker.log" 2>&1 &
echo $! > "$RUN_DIR/worker.pid"

# 4. Nuxt Web UI (Bun Nitro server)
nohup env \
  PORT="$WEB_PORT" \
  HOST="127.0.0.1" \
  NUXT_PUBLIC_API_BASE="http://127.0.0.1:${API_PORT}/api" \
  NUXT_PUBLIC_WS_ORIGIN="ws://127.0.0.1:${API_PORT}" \
  NUXT_PUBLIC_HTTP_PORT="$WEB_PORT" \
  NUXT_PUBLIC_API_PORT="$API_PORT" \
  "$BUN_BIN" "$APP_DIR/frontend/.output/server/index.mjs" \
  </dev/null >"$LOG_DIR/web.log" 2>&1 &
echo $! > "$RUN_DIR/web.pid"

# 5. Wait for HTTP 200 on /api/health and web root
for _ in $(seq 1 50); do
  if "$ENV_BIN/python" -c "
import urllib.request
for u in ('http://127.0.0.1:${API_PORT}/api/health', 'http://127.0.0.1:${WEB_PORT}/'):
    with urllib.request.urlopen(u, timeout=2) as r:
        assert r.status == 200
" >/dev/null 2>&1; then
    echo "OraRaksha services healthy (web=$WEB_PORT api=$API_PORT redis=$REDIS_PORT)"
    exit 0
  fi
  sleep 0.5
done

echo "ERROR: Services did not become healthy within 25s." >&2
echo "--- api.log ---" >&2
tail -n 40 "$LOG_DIR/api.log" >&2 || true
echo "--- web.log ---" >&2
tail -n 20 "$LOG_DIR/web.log" >&2 || true
exit 1
