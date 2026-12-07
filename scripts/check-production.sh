#!/usr/bin/env bash
# Production readiness verification for OraRaksha portal.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"

FAIL=0
WARN=0

pass() { echo "  [PASS] $*"; }
warn() { echo "  [WARN] $*"; WARN=$((WARN + 1)); }
fail() { echo "  [FAIL] $*" >&2; FAIL=$((FAIL + 1)); }

echo "=== OraRaksha Production Readiness Check ==="

# 1. Check .env presence & required variables
ENV_FILE="${HERE}/.env"
if [ ! -f "$ENV_FILE" ]; then
    fail ".env file not found. Copy .env.example to .env and populate secrets."
else
    pass ".env file exists"
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a

    HTTP_PORT="${HTTP_PORT:-8004}"
    echo "  [INFO] Active HTTP_PORT: 127.0.0.1:${HTTP_PORT}"
    echo "  [INFO] Reminder: run ./scripts/sync-host-nginx.sh and reload outer Nginx if HTTP_PORT changed."

    # Check SECRET_KEY
    if [ -z "${SECRET_KEY:-}" ] || [[ "${SECRET_KEY}" == CHANGE_ME* ]] || [ "${#SECRET_KEY}" -lt 32 ]; then
        fail "SECRET_KEY is missing, placeholder, or shorter than 32 chars."
    else
        pass "SECRET_KEY is set and non-placeholder"
    fi

    # Check ANUBIS_ED25519_PRIVATE_KEY_HEX
    if [[ "${ANUBIS_ED25519_PRIVATE_KEY_HEX:-}" =~ ^[0-9a-fA-F]{64}$ ]]; then
        pass "ANUBIS_ED25519_PRIVATE_KEY_HEX is valid 64-char hex"
    else
        fail "ANUBIS_ED25519_PRIVATE_KEY_HEX must be a 64-character hex string (openssl rand -hex 32)."
    fi

    # Check HTTPS cookie flags
    [ "${SESSION_COOKIE_SECURE:-}" = "true" ] && pass "SESSION_COOKIE_SECURE=true" || fail "SESSION_COOKIE_SECURE must be true in production"
    [ "${ANUBIS_COOKIE_SECURE:-}" = "true" ] && pass "ANUBIS_COOKIE_SECURE=true" || fail "ANUBIS_COOKIE_SECURE must be true in production"
    [ "${ANUBIS_COOKIE_PARTITIONED:-}" = "true" ] && pass "ANUBIS_COOKIE_PARTITIONED=true" || fail "ANUBIS_COOKIE_PARTITIONED must be true in production"
    [ "${PORTAL_BASE_PATH:-/oraraksha}" = "/oraraksha" ] && pass "PORTAL_BASE_PATH=/oraraksha" || fail "PORTAL_BASE_PATH should be /oraraksha"
fi

# 2. Check data/ and .projectmem/ permissions (never 777 or 666)
for d in data data/db data/projects data/.tmp data/nginx-cache data/nginx-logs .projectmem; do
    if [ -e "$d" ]; then
        perm="$(stat -c '%a' "$d")"
        if [ "$perm" = "777" ] || [ "$perm" = "666" ] || [ $(( 8#$perm & 8#002 )) -ne 0 ]; then
            fail "Insecure world-writable permissions (${perm}) on ${d}"
        else
            pass "Permissions OK (${perm}) on ${d}"
        fi
    fi
done

# 3. Validate Docker Compose files (v2 Server A + Server B)
COMPOSE_ENV="${ENV_FILE}"
[ -f "$COMPOSE_ENV" ] || COMPOSE_ENV="${HERE}/.env.example"
if command -v docker >/dev/null 2>&1; then
    for cf in deploy/server-a/docker-compose.yml deploy/server-b/docker-compose.worker.yml; do
        if docker compose --env-file "$COMPOSE_ENV" -f "$cf" config -q 2>/dev/null; then
            pass "${cf} config is valid"
        else
            fail "${cf} config validation failed"
        fi
    done

    # 4. Check running containers & health endpoints if Docker daemon is reachable
    if docker info >/dev/null 2>&1; then
        for svc in oraraksha-postgres oraraksha-redis oraraksha-api oraraksha-frontend oraraksha-nginx oraraksha-anubis; do
            state="$(docker inspect -f '{{.State.Status}}' "$svc" 2>/dev/null || echo "missing")"
            health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$svc" 2>/dev/null || echo "unknown")"
            if [ "$state" = "running" ] && { [ "$health" = "healthy" ] || [ "$health" = "none" ]; }; then
                pass "Container ${svc}: ${state} (health: ${health})"
            else
                fail "Container ${svc}: ${state} (health: ${health})"
            fi
        done

        # Probe internal nginx health via web/nginx and loopback Anubis port
        PORT_PROBE="${HTTP_PORT:-8004}"
        if command -v curl >/dev/null 2>&1; then
            code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1:${PORT_PROBE}/oraraksha/api/health" || echo "000")"
            if [ "$code" = "200" ] || [ "$code" = "401" ]; then
                pass "Loopback endpoint http://127.0.0.1:${PORT_PROBE}/oraraksha/api/health responded (HTTP ${code})"
            else
                fail "Loopback endpoint http://127.0.0.1:${PORT_PROBE}/oraraksha/api/health returned HTTP ${code}"
            fi
        else
            warn "curl not installed; skipped loopback HTTP probe"
        fi
    else
        warn "Docker daemon not reachable; skipped live container & HTTP endpoint checks"
    fi
else
    warn "docker CLI not found; skipped Docker Compose checks"
fi

echo "=== Summary: ${FAIL} failure(s), ${WARN} warning(s) ==="
[ "$FAIL" -eq 0 ]
