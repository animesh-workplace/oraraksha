#!/usr/bin/env bash
# Start the OraRaksha portal (web + Celery worker + Redis).
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

if [ ! -f "$HERE/env/.installed" ]; then
  echo "OraRaksha is not installed yet. Please run ./install.sh first."
  exit 1
fi

PORT="${PORTAL_PORT:-5000}"
RPORT="${PORTAL_REDIS_PORT:-6380}"

mkdir -p run/redis data/projects data/db

export PORTAL_HOME="$HERE"
export PATH="$HERE/env/main/bin:$HERE/resources/annovar:$PATH"
export PORT
export SECRET_KEY="$(cat "$HERE/data/.secret_key")"
export DATABASE_URL="sqlite:///$HERE/data/db/app.db"
export CELERY_BROKER_URL="redis://127.0.0.1:$RPORT/0"
export CELERY_RESULT_BACKEND="redis://127.0.0.1:$RPORT/0"

is_running() {  # name
  local pf="$HERE/run/$1.pid"
  [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null
}
port_open() {  # port
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && { exec 3>&- 3<&-; return 0; } || return 1
}
wait_port() {  # port seconds
  local i
  for i in $(seq 1 "$2"); do port_open "$1" && return 0; sleep 1; done
  return 1
}

show_urls() {
  echo
  echo "OraRaksha is running."
  echo "  On this computer:  http://localhost:$PORT"
  LAN="$(hostname -I 2>/dev/null | awk '{print $1}')"
  [ -n "${LAN:-}" ] && echo "  On your network:   http://$LAN:$PORT"
  echo "  Stop with:         ./stop.sh"
}

if is_running web && is_running celery && is_running redis; then
  show_urls
  exit 0
fi

if ! is_running web && port_open "$PORT"; then
  echo "Port $PORT is already used by another program."
  echo "Choose another port, for example:  PORTAL_PORT=5050 ./start.sh"
  exit 1
fi
if ! is_running redis && port_open "$RPORT"; then
  echo "Port $RPORT (Redis) is already used by another program."
  echo "Choose another port, for example:  PORTAL_REDIS_PORT=6390 ./start.sh"
  exit 1
fi

if ! is_running redis; then
  echo "Starting Redis ..."
  setsid nohup redis-server --bind 127.0.0.1 --port "$RPORT" --dir "$HERE/run/redis" \
    --save "" --appendonly no > "$HERE/run/redis.log" 2>&1 &
  echo $! > "$HERE/run/redis.pid"
  wait_port "$RPORT" 20 || { echo "Redis did not start. See run/redis.log"; exit 1; }
fi

if ! is_running celery; then
  echo "Starting the analysis worker ..."
  ( cd "$HERE/app" && setsid nohup celery -A tasks worker --loglevel=INFO --concurrency=1 \
      > "$HERE/run/celery.log" 2>&1 & echo $! > "$HERE/run/celery.pid" )
  sleep 2
  is_running celery || { echo "The worker did not start. See run/celery.log"; exit 1; }
fi

if ! is_running web; then
  echo "Starting the web server ..."
  ( cd "$HERE/app" && setsid nohup gunicorn -b "0.0.0.0:$PORT" -w 1 --threads 16 --timeout 0 app:app \
      > "$HERE/run/web.log" 2>&1 & echo $! > "$HERE/run/web.pid" )
  wait_port "$PORT" 40 || { echo "The web server did not start. See run/web.log"; exit 1; }
fi

show_urls
if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://localhost:$PORT" >/dev/null 2>&1 || true
fi
