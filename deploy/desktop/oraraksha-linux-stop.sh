#!/usr/bin/env bash
# Stops OraRaksha native Linux services started by oraraksha-linux-start.sh.
# Usage: oraraksha-linux-stop.sh <root_dir>
set -u

ROOT_DIR="${1:?root_dir required}"
RUN_DIR="$ROOT_DIR/run"
[[ -d "$RUN_DIR" ]] || exit 0

pids=()
for svc in web worker api redis; do
  pf="$RUN_DIR/${svc}.pid"
  if [[ -f "$pf" ]]; then
    pid="$(cat "$pf" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null || true
      pids+=("$pid")
    fi
    rm -f "$pf"
  fi
done

if [[ ${#pids[@]} -gt 0 ]]; then
  for _ in $(seq 1 10); do
    alive=0
    for pid in "${pids[@]}"; do
      if kill -0 "$pid" 2>/dev/null; then
        alive=1
        break
      fi
    done
    [[ $alive -eq 0 ]] && break
    sleep 0.2
  done
  for pid in "${pids[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      kill -KILL "$pid" 2>/dev/null || true
    fi
  done
fi
