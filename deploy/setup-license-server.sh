#!/usr/bin/env bash
# Sets up the OraRaksha production licensing & admin server (api-init + api + admin-ui)
# using the root docker-compose.yml (no worker/redis/web unless COMPOSE_PROFILES=full).
#
# Usage:
#   RUSTFS_ADMIN_ACCESS_KEY=... RUSTFS_ADMIN_SECRET_KEY=... \
#   [RUSTFS_ENDPOINT=http://127.0.0.1:9000] [ENV_FILE=.env.license] deploy/setup-license-server.sh
set -euo pipefail
cd "$(dirname "$0")/.."

ENDPOINT="${RUSTFS_ENDPOINT:-http://127.0.0.1:9000}"
BUCKET="${RUSTFS_BUCKET:-oraraksha-bucket}"
ENV_FILE="${ENV_FILE:-.env.license}"
ADMIN_ENV_FILE="${ADMIN_ENV_FILE:-.env.admin}"
MINTER=ora-minter
touch "$ENV_FILE" "$ADMIN_ENV_FILE"
chmod 600 "$ENV_FILE" "$ADMIN_ENV_FILE"

getvar() { grep -E "^$1=" "$2" | tail -1 | cut -d= -f2- || true; }
setvar() {
  local key="$1" val="$2" file="$3"
  if grep -qE "^${key}=" "$file"; then
    sed -i "s|^${key}=.*|${key}=${val}|" "$file"
  else
    echo "${key}=${val}" >> "$file"
  fi
}

# 1. Read-only RustFS minting user (skipped if already configured)
if [[ -z "$(getvar RUSTFS_STS_SECRET_KEY "$ENV_FILE")" ]]; then
  : "${RUSTFS_ADMIN_ACCESS_KEY:?set RUSTFS_ADMIN_ACCESS_KEY}" "${RUSTFS_ADMIN_SECRET_KEY:?set RUSTFS_ADMIN_SECRET_KEY}"
  command -v mc >/dev/null || { echo "mc (MinIO client) is required"; exit 1; }
  mc alias set orarustfs "$ENDPOINT" "$RUSTFS_ADMIN_ACCESS_KEY" "$RUSTFS_ADMIN_SECRET_KEY" >/dev/null
  pol=$(mktemp)
  cat > "$pol" <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:GetObject","s3:ListBucket","s3:GetBucketLocation"],"Resource":["arn:aws:s3:::$BUCKET","arn:aws:s3:::$BUCKET/*"]}]}
JSON
  mc admin policy create orarustfs ora-readonly "$pol" || true
  secret=$(openssl rand -hex 24)
  mc admin user add orarustfs "$MINTER" "$secret"
  mc admin policy attach orarustfs ora-readonly --user "$MINTER"
  rm -f "$pol"
  setvar RUSTFS_STS_ACCESS_KEY "$MINTER" "$ENV_FILE"
  setvar RUSTFS_STS_SECRET_KEY "$secret" "$ENV_FILE"
fi

# 2. Licensing & Admin env
[[ -n "$(getvar LICENSE_SIGNING_KEY "$ENV_FILE")" ]] || setvar LICENSE_SIGNING_KEY "$(openssl rand -hex 32)" "$ENV_FILE"
setvar RUSTFS_ENDPOINT "$ENDPOINT" "$ENV_FILE"
setvar RUSTFS_BUCKET "$BUCKET" "$ENV_FILE"
[[ -n "$(getvar LICENSE_LEASE_HOURS "$ENV_FILE")" ]] || setvar LICENSE_LEASE_HOURS 48 "$ENV_FILE"
[[ -n "$(getvar LICENSE_CRED_SECONDS "$ENV_FILE")" ]] || setvar LICENSE_CRED_SECONDS 3600 "$ENV_FILE"
[[ -n "$(getvar SECRET_KEY "$ADMIN_ENV_FILE")" ]] || setvar SECRET_KEY "$(openssl rand -hex 32)" "$ADMIN_ENV_FILE"

# 3. Start lightweight licensing + admin stack (no full profile)
COMPOSE_PROFILES="" docker compose -f docker-compose.yml up -d --build api-init api admin-ui

# 4. Run migrations and print public key + initial key
docker compose -f docker-compose.yml exec -T api alembic upgrade head
echo "--- Public key (set as GitHub variable ORARAKSHA_LICENSE_PUBKEY for prod desktop builds):"
docker compose -f docker-compose.yml exec -T api /app/workflow/.pixi/envs/default/bin/python -c "from app.services.license import public_key_b64; print(public_key_b64())"
echo "--- Initial key (shown once):"
docker compose -f docker-compose.yml exec -T api /app/workflow/.pixi/envs/default/bin/python -m app.cli key create --label prod-initial --months 1 --max-analyses 5
