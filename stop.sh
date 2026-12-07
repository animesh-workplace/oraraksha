#!/usr/bin/env bash
# Stop the OraRaksha portal. Use --force to skip the running-analysis question.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

DB="$HERE/data/db/app.db"
PY="$HERE/env/main/bin/python"
if [ "$FORCE" = "0" ] && [ -f "$DB" ] && [ -x "$PY" ]; then
  N="$("$PY" - "$DB" <<'PYEOF' 2>/dev/null || echo 0
import sqlite3, sys
try:
    c = sqlite3.connect(sys.argv[1])
    print(c.execute("select count(*) from project where status in ('running','queued')").fetchone()[0])
except Exception:
    print(0)
PYEOF
)"
  if [ "${N:-0}" -gt 0 ]; then
    echo "WARNING: $N analysis project(s) are running or queued."
    echo "Stopping now will cancel them."
    read -r -p "Stop anyway? [y/N] " ans
    case "$ans" in y|Y|yes|YES) ;; *) echo "Cancelled. Nothing was stopped."; exit 0 ;; esac
  fi
fi

stop_one() {  # name
  local pf="$HERE/run/$1.pid"
  [ -f "$pf" ] || return 0
  local pid; pid="$(cat "$pf" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    local i
    for i in $(seq 1 15); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pf"
}

stop_one web
stop_one celery
stop_one redis

echo "OraRaksha stopped."
