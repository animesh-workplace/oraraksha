#!/usr/bin/env bash
# OraRaksha Standalone — One-Command Rootless Installer & Launcher
# Works with rootless Podman (preferred) or Docker Compose.
set -euo pipefail

ORARAKSHA_REPO_URL="${ORARAKSHA_REPO_URL:-}"
ORARAKSHA_BRANCH="${ORARAKSHA_BRANCH:-standalone}"
# Set to your Hugging Face Hub archive URL once uploaded (e.g. https://huggingface.co/datasets/<org>/<repo>/resolve/main/oraraksha-resources.tar.zst)
ORARAKSHA_RESOURCES_URL="${ORARAKSHA_RESOURCES_URL:-}"
ORARAKSHA_RESOURCES_SHA256="${ORARAKSHA_RESOURCES_SHA256:-}"
HF_TOKEN="${HF_TOKEN:-}"
STANDALONE_PORT="${STANDALONE_PORT:-8088}"
STANDALONE_API_PORT="${STANDALONE_API_PORT:-8089}"
HOST_DATA_ROOT="${HOST_DATA_ROOT:-}"
THREADS="${THREADS:-4}"
WORKER_CPUS="${WORKER_CPUS:-$THREADS}"
JAVA_MAX_HEAP="${JAVA_MAX_HEAP:-8g}"
WORKER_MEM_LIMIT="${WORKER_MEM_LIMIT:-12g}"
INSTALL_DIR="${INSTALL_DIR:-$PWD}"

usage() {
  cat <<EOF
Usage: ./install-standalone.sh [options]
  --repo-url <url>        GitHub repository URL to clone (if not already inside repo)
  --resources-url <url>   Hugging Face / mirror archive URL for resources/
  --data-root <dir>       Extra host directory to mount read-only at identical path
  --port <port>           Local loopback port (default: 8088)
  --threads <n>           Snakemake CPU threads (default: nproc)
  --heap <size>           Java max heap (default: 16g)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-url) ORARAKSHA_REPO_URL="$2"; shift 2 ;;
    --resources-url) ORARAKSHA_RESOURCES_URL="$2"; shift 2 ;;
    --data-root) HOST_DATA_ROOT="$2"; shift 2 ;;
    --port) STANDALONE_PORT="$2"; shift 2 ;;
    --threads) THREADS="$2"; shift 2 ;;
    --heap) JAVA_MAX_HEAP="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

# 1. Clone repo if invoked outside an existing checkout
if [[ ! -f "$INSTALL_DIR/deploy/standalone/compose.yml" ]]; then
  if [[ -z "$ORARAKSHA_REPO_URL" ]]; then
    echo "ERROR: Not inside an OraRaksha checkout and ORARAKSHA_REPO_URL is empty." >&2
    exit 1
  fi
  TARGET_DIR="$INSTALL_DIR/oraraksha"
  if [[ ! -d "$TARGET_DIR/.git" ]]; then
    echo "==> Cloning OraRaksha ($ORARAKSHA_BRANCH) into $TARGET_DIR ..."
    git clone --branch "$ORARAKSHA_BRANCH" --single-branch "$ORARAKSHA_REPO_URL" "$TARGET_DIR"
  else
    echo "==> Updating existing checkout in $TARGET_DIR ..."
    git -C "$TARGET_DIR" pull --ff-only origin "$ORARAKSHA_BRANCH"
  fi
  INSTALL_DIR="$TARGET_DIR"
fi

cd "$INSTALL_DIR"
mkdir -p data/db data/projects data/.tmp resources/hg38 resources/annovar resources/humandb resources/mapinsights

# 2. Check / download reference resources (auto-reuses existing local ./resources)
resources_ready() {
  [[ -s "resources/hg38/GRCh38.p14.genome.fa" ]] \
    && [[ -s "resources/annovar/table_annovar.pl" ]] \
    && [[ -s "resources/humandb/hg38_refGene.txt" ]]
}

if resources_ready; then
  echo "==> Using existing local ./resources (skipping download)."
elif [[ -n "$ORARAKSHA_RESOURCES_URL" ]]; then
  echo "==> Downloading reference resources from $ORARAKSHA_RESOURCES_URL ..."
  ARCHIVE="data/.tmp/oraraksha-resources.archive"
  CURL_ARGS=(-fL -C - -o "$ARCHIVE")
  if [[ -n "$HF_TOKEN" ]]; then
    CURL_ARGS+=(-H "Authorization: Bearer $HF_TOKEN")
  fi
  curl "${CURL_ARGS[@]}" "$ORARAKSHA_RESOURCES_URL"
  if [[ -n "$ORARAKSHA_RESOURCES_SHA256" ]]; then
    echo "$ORARAKSHA_RESOURCES_SHA256  $ARCHIVE" | sha256sum -c -
  fi
  case "$ORARAKSHA_RESOURCES_URL" in
    *.tar.zst) tar --zstd -xf "$ARCHIVE" -C resources ;;
    *.tar.gz|*.tgz) tar -xzf "$ARCHIVE" -C resources ;;
    *.tar) tar -xf "$ARCHIVE" -C resources ;;
    *.zip) unzip -o "$ARCHIVE" -d resources ;;
    *) tar -xf "$ARCHIVE" -C resources ;;
  esac
  rm -f "$ARCHIVE"
else
  echo "WARNING: ./resources is not populated yet and ORARAKSHA_RESOURCES_URL is empty."
  echo "         Place reference files in ./resources/ or re-run with --resources-url <HF_URL>."
fi

# 3. Pick rootless Podman Compose (preferred) or Docker Compose
COMPOSE_CMD=()
if command -v podman >/dev/null 2>&1; then
  if podman compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(podman compose)
  elif command -v podman-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(podman-compose)
  fi
fi
if [[ ${#COMPOSE_CMD[@]} -eq 0 ]] && command -v docker >/dev/null 2>&1; then
  COMPOSE_CMD=(docker compose)
fi
if [[ ${#COMPOSE_CMD[@]} -eq 0 ]]; then
  echo "ERROR: Neither podman compose nor docker compose was found." >&2
  exit 1
fi

export APP_UID="$(id -u)"
export APP_GID="$(id -g)"
export HOST_HOME="$HOME"
export STANDALONE_PORT STANDALONE_API_PORT THREADS WORKER_CPUS JAVA_MAX_HEAP WORKER_MEM_LIMIT

COMPOSE_FILES=(-f deploy/standalone/compose.yml)
if [[ -n "$HOST_DATA_ROOT" ]]; then
  cat > deploy/standalone/compose.override.yml <<EOF
services:
  api:
    volumes:
      - "${HOST_DATA_ROOT}:${HOST_DATA_ROOT}:ro"
  worker:
    volumes:
      - "${HOST_DATA_ROOT}:${HOST_DATA_ROOT}:ro"
EOF
  COMPOSE_FILES+=(-f deploy/standalone/compose.override.yml)
fi

echo "==> Starting OraRaksha Standalone using: ${COMPOSE_CMD[*]}"
"${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" up -d --build

echo "==> Waiting for http://127.0.0.1:${STANDALONE_API_PORT}/api/health ..."
for _ in $(seq 1 45); do
  if curl -fsS "http://127.0.0.1:${STANDALONE_API_PORT}/api/health" >/dev/null 2>&1; then
    echo ""
    echo "OraRaksha Standalone is ready: http://127.0.0.1:${STANDALONE_PORT}/oraraksha/"
    exit 0
  fi
  sleep 2
done

echo "WARNING: Stack started, but health check did not pass within 90s. Check logs with:"
echo "  ${COMPOSE_CMD[*]} ${COMPOSE_FILES[*]} logs -f"
exit 1
