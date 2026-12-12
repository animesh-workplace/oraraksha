#!/usr/bin/env bash
# Sets up the OraRaksha license server on the API host (dev: 10.10.6.80). Idempotent.
#
#   RUSTFS_ADMIN_ACCESS_KEY=... RUSTFS_ADMIN_SECRET_KEY=... \
#   [RUSTFS_ENDPOINT=http://10.10.6.80] [ENV_FILE=backend/.env] deploy/setup-license-server.sh
#
# Does: read-only minting user in RustFS (needs `mc`), writes licensing vars to ENV_FILE
# (never overwrites an existing LICENSE_SIGNING_KEY), runs alembic, prints a test key.
set -euo pipefail
cd "$(dirname "$0")/.."

ENDPOINT="${RUSTFS_ENDPOINT:-http://10.10.6.80}"
BUCKET="${RUSTFS_BUCKET:-oraraksha-bucket}"
ENV_FILE="${ENV_FILE:-backend/.env}"
MINTER=ora-minter
touch "$ENV_FILE"; chmod 600 "$ENV_FILE"

getvar() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true; }
setvar() { grep -qE "^$1=" "$ENV_FILE" && sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE" || echo "$1=$2" >> "$ENV_FILE"; }

# 1. read-only minting user (skipped if the secret is already configured)
if [[ -z "$(getvar RUSTFS_STS_SECRET_KEY)" ]]; then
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
  setvar RUSTFS_STS_ACCESS_KEY "$MINTER"
  setvar RUSTFS_STS_SECRET_KEY "$secret"
fi

# 2. licensing env
[[ -n "$(getvar LICENSE_SIGNING_KEY)" ]] || setvar LICENSE_SIGNING_KEY "$(openssl rand -hex 32)"
setvar RUSTFS_ENDPOINT "$ENDPOINT"
setvar RUSTFS_BUCKET "$BUCKET"
[[ -n "$(getvar LICENSE_LEASE_HOURS)" ]] || setvar LICENSE_LEASE_HOURS 48
[[ -n "$(getvar LICENSE_CRED_SECONDS)" ]] || setvar LICENSE_CRED_SECONDS 3600

# 3. migrate
( cd backend && alembic upgrade head )

# 4. test key + public key (restart the API afterwards so it picks up the new env)
echo "--- public key (set as GitHub var ORARAKSHA_LICENSE_PUBKEY for prod builds):"
( cd backend && python - <<'PY'
from app.services.license import public_key_b64
print(public_key_b64())
PY
)
echo "--- test key (shown once):"
( cd backend && python -m app.cli key create --label dev-test --months 1 --max-analyses 5 )
echo "Restart the API, then verify: curl $ENDPOINT/oraraksha/api/license/public-key"
