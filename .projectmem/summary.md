# projectmem - oraraksha

_Last updated: 2026-12-17_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- [DONE] #0042 workflow/Snakefile: AmbiguousRuleException between annovar_annotate and annovar_annotate_germline because {prefix} matched '<sample>_germline' and '<sample>.germline' (fixed)
- [DONE] #0041 deploy/desktop/compose.yml: missing top-level 'name:' caused Docker Compose project name to default to 'oraraksha' (from .../OraRaksha/compose.yml), so 'compose down --remove-orphans' killed oraraksha-standalone-* services started via pixi (fixed)
- [DONE] #0040 desktop/src-tauri/src/licensing.rs: v0.4.0-dev.3 license check loops because empty ORARAKSHA_LICENSE_PUBKEY='' in CI shadows Env::Local public_key() lookup (fixed)
- [DONE] #0039 GHCR build-core failed: /app/workflow/.pixi/envs/default/bin/pip not found in pixi env; Dockerfile.wsl & oraraksha-start.sh also lacked packages/oraraksha-workflow-core on PYTHONPATH [deploy/standalone/Dockerfile.api:27] (fixed)
- [DONE] #0038 CI rootfs-mount-smoke failed pulling quay.io/minio/minio:latest with 401 Unauthorized [tests/e2e/rclone_mount_smoke.sh:15] (fixed)
- [DONE] #0037 CI backend job failed editable pip install with Multiple top-level packages discovered in a flat-layout: app, alembic; ruff/mypy also had lint/type errors [backend/pyproject.toml] (fixed)
- [DONE] #0036 Open Folder did not open exact folder or select file on Windows (quoted /select, arg) and Linux (AppImage LD_LIBRARY_PATH + xdg-open folder-only) [desktop/src-tauri/src/main.rs:495] (fixed)
- [DONE] #0035 OPEN (Linux): Startup only polls TCP connect on web_port (8003) instead of api/health (8004), and config.py allowed_origins lacks fallback port 18003, causing Verify/CORS failures until page refresh [desktop/src-tauri/src/main.rs:1343] (fixed)
- [DONE] #0034 OPEN (Linux): RunEvent::Exit unmounts rclone without stopping Docker/Podman compose stack, leaving stale FUSE mounts and forcing 18003/18004 port fallback on relaunch [desktop/src-tauri/src/main.rs:1543] (fixed)
- [DONE] #0033 OPEN (Linux): Drag and drop fails in WebKitGTK AppImage because tauri.conf.json sets dragDropEnabled=false for Windows WebView2 [desktop/src-tauri/tauri.linux.conf.json] (fixed)
- ...and 33 older fixed issues not shown (`pjm search`, or `get_issue(issue_id)` via MCP)

## Decisions
- ...6 earlier decisions not shown (`pjm search`, or `search_events(query)` via MCP)
- Windows desktop architecture (v0.2.0+): dropped Podman completely on Windows in favor of Direct WSL2 ('wsl --import OraRaksha' using lean ~160 MB oraraksha-wsl-rootfs.tar.gz built from deploy/desktop/Dockerfile.wsl). Eliminates Podman, Docker, win-sshproxy.exe, docker-compose.exe, and uvx on...
- Problem 0 implemented: DesktopConfig (install_root, resources_dir, install_completed) stored in Tauri app_config_dir(); Step 0 mandatory install location picker via tauri-plugin-dialog + DriveType=3 local fixed disk check + >=70 GB (55 GB refs + 15 GB headroom) + write-probe validation; all...
- Fixed Windows WSL2 bootstrap Problems 1, 2, 3 (v0.2.2): (1) pre-Step-1 stale WSL distro self-heal (wsl --shutdown + --unregister only when ext4.vhdx is missing); (2) Pixi .install-complete marker + rm -rf .pixi/envs + COLUMNS=120 + --link-mode copy fallback; (3) SQLite WAL DB moved to WSL2 ext4...
- OraRaksha standalone/desktop binds web on 127.0.0.1:8003 and API on 127.0.0.1:8004 (was web+API both on 8004 in the old DispatcherMiddleware decision, evt_de7478eb6a1f4d3e9364). 8003/8004 match the nibmg-infra 8000-series portal port allocation (oraraksha=8003, oraraksha-api=8004); all... [infra/portals.env]
- Use the built standalone Compose stack for the shared /oraraksha development route on loopback ports 8003/8004; do not expose the Nuxt HMR dev server there. [deploy/standalone/compose.yml]
- Access-key administration lives in a separate Nuxt app (admin-frontend/ at /oraraksha/admin/ on port 8005) rather than inside frontend/. Even when AUTH_DISABLED=true in standalone/dev mode, /admin/keys endpoints require a valid env-admin bearer token (credentials loaded via .env.admin to avoid... [backend/app/api/admin.py]
- Added Cross-OS Desktop Parity Checklist to AGENTS.md covering startup api/health readiness, RunEvent::Exit compose down before rclone unmount, relaunch port/UID idempotency, and WebView2 vs WebKitGTK drag-and-drop
- Refactored repo on main branch: NIBMG root docker-compose.yml (api-init, ADMIN_PORT=8006) + docker-compose.podman.yml + docker/nginx/host-nginx-snippet.conf; env-driven ports in useApi.ts/config.py; oraraksha-workflow-core package with canonical RULE_TO_STAGE; Rust PlatformOps trait...
- Added Compose full profile (redis/worker/web dev-only; default starts api-init/api/admin-ui for prod licensing), unified Windows http_health_ok parity, and sanitized/normalized release-desktop.yml (-dev tags -> local, other tags -> prod, always pre-release, no IPs in release notes).
- Lowered minimum install free-space requirement from 70 GB to 10 GB across all OSes and set rclone VFS CACHE_MAX to 10G since reference genomes are streamed read-only from RustFS.
- Added four targeted-panel clinician charts in ResultStatsGrid.vue + backend/app/services/standalone.py: Target Coverage QC (reusing _parse_mapinsights), VAF vs. Read Depth scatter (Somatic vs. Germline), Clinical Significance (ClinVar CLNSIG Somatic vs. Germline), and Cohort OncoPrint matrix.
- All host subprocesses spawned from the Linux desktop app must use unix_common::host_command() to scrub LD_LIBRARY_PATH and LD_PRELOAD, preventing AppImage-bundled libraries from shadowing host system libraries (e.g. libnghttp2 for curl, podman, docker, rclone).
- Linux desktop app now uses a native zero-root Pixi runtime (oraraksha-linux-start.sh / oraraksha-linux-stop.sh + bundled oraraksha-app.tar.gz, pixi, bun, rclone) instead of Docker/Podman containers, eliminating uidmap/newuidmap, policy.json, AppArmor, and pkexec fuse.conf issues across Linux...
- Gate release-desktop.yml on reusable ci.yml (needs: [ci] on prepare-release) so CI must pass before creating a release or starting any OS build
- Auto-detect THREADS via nproc (nproc-2 when >4) in oraraksha-linux-start.sh and oraraksha-start.sh, and cap heavy Snakemake rules at RULE_THREADS = THREADS // 2 (when >=4) in workflow/rules/common.smk so Tumor/Normal and Somatic/Germline stages run in parallel

## Notes
- Commit a446e95: Remove Step 3 DAG preview and add Duration column to My Analysis table (files: backend/app/api/projects.py,backend/app/schemas/project.py,frontend/app/pages/index.vue,frontend/app/pages/projects/index.vue)
- Commit f0b703c: Fix mypy variable reuse in list_projects (files: backend/app/api/projects.py)
- Commit 3931a46: Gate desktop release builds on CI workflow passing first (files: .github/workflows/ci.yml,.github/workflows/release-desktop.yml)
- Commit 20064dc: Pause macos-latest in CI workflow-core matrix (files: .github/workflows/ci.yml)
- Fixed rclone flag typo in desktop/license-core/src/mount.rs: --vfs-min-free-space -> --vfs-cache-min-free-space (verified against rclone mount --help)
- Commit 11fe485: Fix rclone flag name: --vfs-cache-min-free-space (files: desktop/license-core/src/mount.rs)
- Commit 0e353d8: Bump desktop version to 0.5.0 and refresh release notes on tag rebuild (files: .github/workflows/release-desktop.yml,desktop/package.json,desktop/src-tauri/Cargo.lock,desktop/src-tauri/Cargo.toml,desktop/src-tauri/tauri.conf.json)
- Auto-set WEBKIT_DISABLE_DMABUF_RENDERER=1 in linux.rs pre_init() when NVIDIA driver (/proc/driver/nvidia/version or /sys/module/nvidia) or missing /dev/dri/renderD* is detected, fixing GBM EGL_NOT_INITIALIZED crash on dual-GPU/NVIDIA Ubuntu 22.04+ machines
- Made WebKitGTK DMABUF GPU acceleration strictly whitelist-based in linux.rs pre_init(): enabled only for pure Intel (0x8086) or AMD (0x1002) local non-SSH systems on Ubuntu >=22.04 with /dev/dri/renderD*; all NVIDIA, dual-GPU, VM/BMC, legacy Ubuntu, and SSH sessions safely disable DMABUF (and...
- Updated linux.rs GPU selection: native Mesa for Intel/AMD/nouveau, __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json for dual-GPU Intel/AMD + NVIDIA proprietary (verified on nibmg-f2), and WEBKIT_DISABLE_DMABUF_RENDERER=1 for NVIDIA-only proprietary, VMs, legacy Ubuntu...

## Key files
- `frontend/app/pages/index.vue`
- `desktop/src-tauri/src/main.rs`
- `.github/workflows/release-desktop.yml`
- `desktop/src-tauri/tauri.conf.json`
- `deploy/desktop/compose.yml`
- `desktop/src-tauri/Cargo.lock`
- `desktop/src-tauri/src/licensing.rs`
- `desktop/package.json`
- `desktop/src-tauri/Cargo.toml`
- `deploy/standalone/compose.yml`
- `desktop/ui/index.html`
- `deploy/desktop/oraraksha-start.sh`
- `desktop/src-tauri/src/platform/linux.rs`
- `frontend/app/layouts/default.vue`
- `deploy/desktop/Dockerfile.wsl`
- `deploy/desktop/oraraksha-linux-start.sh`
- `deploy/standalone/compose.dev.yml`
- `backend/app/services/standalone.py`
- `desktop/src-tauri/capabilities/default.json`
- `frontend/app/pages/projects/[id]/index.vue`

## Open questions
- None logged yet.
