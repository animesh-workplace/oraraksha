#!/usr/bin/env bash
# Package the local FastAPI sidecar binary for Tauri desktop bundles (Linux / Windows).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$HERE/backend"

pixi run --manifest-path "$HERE/workflow/pixi.toml" -e desktop-api \
    pyinstaller --onefile --name oraraksha-api \
    --paths "$HERE/backend" \
    --add-data "$HERE/workflow/scripts:workflow/scripts" \
    app/main.py
