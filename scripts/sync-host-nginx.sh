#!/usr/bin/env bash
set -euo pipefail

PORTALS_D_DIR="${1:?Usage: sync-host-nginx.sh <portals.d-dir> <maintenance-dir>}"
MAINTENANCE_DIR="${2:?Usage: sync-host-nginx.sh <portals.d-dir> <maintenance-dir>}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORTAL_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -f "${PORTAL_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  . "${PORTAL_DIR}/.env"
  set +a
fi

export HTTP_PORT="${HTTP_PORT:-8003}"
export STANDALONE_API_PORT="${STANDALONE_API_PORT:-8004}"
export ADMIN_PORT="${ADMIN_PORT:-8006}"

tmp_conf="$(mktemp)"
trap 'rm -f "$tmp_conf"' EXIT
envsubst '${HTTP_PORT} ${STANDALONE_API_PORT} ${ADMIN_PORT}' \
  < "${PORTAL_DIR}/docker/nginx/host-nginx-snippet.conf" \
  > "$tmp_conf"
install -m 0644 "$tmp_conf" "${PORTALS_D_DIR}/oraraksha.conf"

if [[ -f "${PORTAL_DIR}/maintenance/oraraksha.html" ]]; then
  install -m 0644 "${PORTAL_DIR}/maintenance/oraraksha.html" "${MAINTENANCE_DIR}/oraraksha.html"
fi

echo "Synced oraraksha.conf (HTTP=${HTTP_PORT}, API=${STANDALONE_API_PORT}, ADMIN=${ADMIN_PORT}) -> ${PORTALS_D_DIR}/oraraksha.conf"
