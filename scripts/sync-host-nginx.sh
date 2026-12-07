#!/usr/bin/env bash
# Render outer-Nginx snippet from .env (regular file) and sync maintenance page.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${HERE}/.env"
TEMPLATE="${HERE}/docker/nginx/host-nginx-snippet.conf"
MAINT_SRC="${HERE}/docker/nginx/maintenance.html"

PORTALS_D_DIR="${1:-${PORTALS_D_DIR:-/etc/nginx/portals.d}}"
MAINTENANCE_DIR="${2:-${MAINTENANCE_DIR:-/var/www/maintenance}}"

if [ ! -f "$ENV_FILE" ]; then
    if [ -f "${HERE}/.env.example" ]; then
        echo "WARNING: .env not found; falling back to .env.example for HTTP_PORT." >&2
        ENV_FILE="${HERE}/.env.example"
    else
        echo "ERROR: neither .env nor .env.example found in ${HERE}." >&2
        exit 1
    fi
fi

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

: "${HTTP_PORT:?HTTP_PORT must be set in .env}"

mkdir -p "$PORTALS_D_DIR" "$MAINTENANCE_DIR"

CONF_OUT="${PORTALS_D_DIR}/oraraksha.conf"
MAINT_OUT="${MAINTENANCE_DIR}/oraraksha.html"

# Never leave a symlink or hard link behind; write regular files.
rm -f "$CONF_OUT" "$MAINT_OUT"

TMP_CONF="$(mktemp "${PORTALS_D_DIR}/.oraraksha.conf.XXXXXX")"
envsubst '${HTTP_PORT}' < "$TEMPLATE" > "$TMP_CONF"
chmod 0644 "$TMP_CONF"
mv -f "$TMP_CONF" "$CONF_OUT"

cp -f "$MAINT_SRC" "$MAINT_OUT"
chmod 0644 "$MAINT_OUT"

echo "Synced outer Nginx snippet -> ${CONF_OUT} (upstream http://127.0.0.1:${HTTP_PORT})"
echo "Synced maintenance page    -> ${MAINT_OUT}"
