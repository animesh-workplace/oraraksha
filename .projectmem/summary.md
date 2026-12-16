# projectmem - oraraksha

_Last updated: 2026-12-15_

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
- ...1 earlier decision not shown (`pjm search`, or `search_events(query)` via MCP)
- OraRaksha v2 architecture: monorepo (workflow/ Pixi+Snakemake 8+, backend/ FastAPI+Celery+SQLAlchemy2+Alembic, frontend/ Nuxt4+Bun, desktop/ Tauri v2). Web runs Server A (Nuxt+FastAPI+Postgres+Redis+sshfs/rclone mount) + Server B (Celery worker on local NVMe over SSH/VPN). Desktop runs Linux...
- UI design system: pastel elevated workflow/retention cards, pastel FilePond dropzones (0.8rem sans subtitle), studio charcoal-ink squircle buttons, Figma-dotted VisualLinker DAG with exact data-vl-port anchors and GitHub Actions spinners, My Analysis table hiding unstarted 'created' drafts, and...
- Snakemake quick-win speedups: fastqc threads=1 for full parallel QC, bwa mem + samtools sort --write-index single-pass BAM sort+index with balanced threads, GATK HaplotypeCaller --native-pair-hmm-threads, and ANNOVAR table_annovar.pl -thread.
- Two separate container environments: deploy/standalone/compose.yml stays untouched for NIBMG server (/oraraksha/ behind nibmg-nginx), while deploy/desktop/compose.yml + desktop/ Tauri v2 launcher use pre-built GHCR images (ghcr.io/animesh-workplace/oraraksha-{core,web}) at '/' root and public HF...
- MANDATORY RELEASE RULE: Always explain all changes clearly to the user and verify desktop builds locally BEFORE pushing anything to GitHub. Never push unannounced.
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

## Notes
- Commit 18441ea: fix(ci): resolve backend setuptools flat-layout/lint/mypy and switch smoke S3 to rustfs (files: backend/app/api/admin.py,backend/app/api/jobs.py,backend/app/api/projects.py,backend/app/api/viewer.py,backend/app/config.py,backend/app/db/models.py)
- Commit a54053f: chore(desktop): bump version to 0.4.0 and regenerate OS icons (files: desktop/package.json,desktop/src-tauri/Cargo.toml,desktop/src-tauri/icons/128x128.png,desktop/src-tauri/icons/128x128@2x.png,desktop/src-tauri/icons/32x32.png,desktop/src-tauri/icons/64x64.png)
- Commit a6eb115: fix(docker): wire oraraksha-workflow-core via PYTHONPATH in api and wsl images (files: deploy/desktop/Dockerfile.wsl,deploy/desktop/oraraksha-start.sh,deploy/standalone/Dockerfile.api,desktop/src-tauri/Cargo.lock,desktop/src-tauri/src/platform/windows.rs)
- Commit 669dc13: chore(desktop): lower minimum disk requirement to 10 GB and set rclone cache max to 10G (files: desktop/src-tauri/src/licensing.rs,desktop/src-tauri/src/main.rs,desktop/ui/index.html)
- Commit cdc159e: fix(desktop): ignore empty ORARAKSHA_LICENSE_PUBKEY in local builds (files: desktop/src-tauri/src/licensing.rs)
- Commit ee75b52: fix(desktop): isolate desktop Compose project/containers and add nginx sync script (files: deploy/desktop/compose.yml,desktop/src-tauri/src/platform/linux.rs,desktop/src-tauri/src/platform/macos.rs,desktop/src-tauri/src/platform/unix_common.rs,docker/nginx/host-nginx-snippet.conf...
- Commit d99e452: fix: audit remediation (WS auth, pixi core, WSL paths, run/upload hardening) and Linux pixi podman fallback (files: .env.example,README.md,backend/app/api/admin.py,backend/app/api/auth.py,backend/app/api/jobs.py,backend/app/api/projects.py)
- Commit 15eceae: feat: parallel somatic+germline workflow, AVX PairHMM fix, unified PDF with logos, and desktop/UI polish (files: backend/app/services/runner.py,desktop/src-tauri/src/main.rs,desktop/src-tauri/src/platform/linux.rs,desktop/src-tauri/src/platform/mod.rs,desktop/src-tauri/tauri.conf....
- New feature: feat: parallel somatic+germline workflow, AVX PairHMM fix, unified PDF with logos, and desktop/UI polish [backend/app/services/runner.py]
- Commit 68e9ae1: fix(workflow,ui,desktop): constrain prefix wildcard, animate file drawers, and harden open_file_location (files: desktop/src-tauri/src/main.rs,desktop/src-tauri/src/platform/linux.rs,frontend/app/assets/css/main.css,frontend/app/pages/projects/[id]/index.vue,workflow/Snakefile)

## Key files
- `desktop/src-tauri/src/main.rs`
- `frontend/app/pages/index.vue`
- `desktop/src-tauri/tauri.conf.json`
- `.github/workflows/release-desktop.yml`
- `deploy/desktop/compose.yml`
- `desktop/src-tauri/Cargo.lock`
- `deploy/standalone/compose.yml`
- `desktop/ui/index.html`
- `desktop/package.json`
- `desktop/src-tauri/Cargo.toml`
- `desktop/src-tauri/src/licensing.rs`
- `deploy/desktop/oraraksha-start.sh`
- `deploy/desktop/Dockerfile.wsl`
- `frontend/app/layouts/default.vue`
- `deploy/standalone/compose.dev.yml`
- `desktop/src-tauri/capabilities/default.json`
- `frontend/nuxt.config.ts`
- `frontend/app/pages/projects/[id]/index.vue`
- `main.rs`
- `oraraksha-start.sh`

## Open questions
- None logged yet.
