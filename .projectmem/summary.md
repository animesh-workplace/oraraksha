# projectmem - oraraksha

_Last updated: 2026-12-13_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- [DONE] #0028 Celery worker crashed on Windows WSL2 (leaving analyses queued) with billiard.heap.Arena FileNotFoundError because prefork tried to mmap in missing/unmounted /dev/shm or 9P TMPDIR (fixed)
- [DONE] #0027 Verify & Continue appeared to do nothing when /verify returned ok:false because handleStepNext stayed on Step 1 while verifyResult.errors only rendered on Step 2 (fixed)
- [DONE] #0026 Tauri v2 ACL rejected license_status (and other custom commands) from http://127.0.0.1:<port>/oraraksha/ because AppManifest::commands was not registered in build.rs and capabilities/default.json (fixed)
- [DONE] #0025 Admin login fails because Compose interpolates the dollar signs in the PBKDF2 ADMIN_PASSWORD_HASH from the project .env, resolving the API environment variable to blank. [deploy/standalone/compose.yml] (fixed)
- [DONE] #0024 User requires access-key administration to be a separate Nuxt app served at /oraraksha/admin/, with all admin UI removed from the standalone OraRaksha Nuxt app. [frontend/app/layouts/default.vue] (fixed)
- [DONE] #0023 Admin Keys is hidden in standalone mode, while standalone key endpoints reject all calls because AUTH_DISABLED is true, preventing browser access to create/list access keys. [frontend/app/layouts/default.vue] (fixed)
- [DONE] #0022 Access-key activation fails in browser development because the composable only calls Tauri invoke; the activation-reason textarea is not used and should be removed. [frontend/app/composables/useLicenseStatus.ts] (fixed)
- [DONE] #0021 Windows FilePond drop does not fire because Tauri native drag/drop handler is enabled by default and replaces WebView2 HTML5 drop handling; FilePond listens for HTML5 events. [desktop/src-tauri/tauri.conf.json] (fixed)
- [DONE] #0020 API and worker fail to start because their tmpfs mounts target /home/appuser beneath the read-only host /home bind mount. Docker cannot create the nested mountpoint. [deploy/standalone/compose.yml] (fixed)
- [DONE] #0019 HOST_HOME is required for Compose because the host-home bind mount has no interpolation fallback, despite the container environment defaulting HOST_HOME to /home. [deploy/standalone/compose.yml] (fixed)
- ...and 19 older fixed issues not shown (`pjm search`, or `get_issue(issue_id)` via MCP)

## Decisions
- Use multi-stage Dockerfile: lightweight Python 3.11 web image and micromamba worker image with ./resources mounted :ro and TMPDIR=/app/data/.tmp.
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

## Notes
- Fixed DAG node-click file viewer drawer: removed stale fileViewer.state.* template refs (fileViewer is already reactive state), destructured filteredGroups, changed fixed inset-y-0 right-0 to fixed inset-0 so backdrop/drawer renders, opened drawer even for 0-output nodes, fixed USelect... [frontend/app/pages/projects/[id]/index.vue]
- Completed project page UX polish: sticky equal-height Files & Logs edge tabs, grouped All-Files popup + full-list Prev/Next + backdrop closeAll, compact scrollable Snakemake logs popup, green WS dot indicator, always-visible clickable navbar license indicator + modal summary, and... [frontend/app/pages/projects/[id]/index.vue]
- Commit 9d723bd: feat(ui,admin): separate admin portal, navbar license indicator, sticky Files & Logs popups, and Windows debug guide (v0.3.0-dev.3) (files...
- Commit 5400092: desktop: register custom commands in Tauri ACL for local webview (files: desktop/src-tauri/build.rs,desktop/src-tauri/capabilities/default.json,desktop/src-tauri/gen/schemas/acl-manifests.json,desktop/src-tauri/gen/schemas/capabilities.json,desktop/src-tauri/gen/schemas/desktop-sc...
- Commit 6094513: fix(desktop,frontend): show verify errors on step 2 and run Celery with --pool=solo (files: deploy/desktop/oraraksha-start.sh,frontend/app/pages/index.vue)
- Added navbar version tag badge (config.public.appVersion) wired from github.ref_name via Dockerfile.wsl ORARAKSHA_VERSION and main.rs ORARAKSHA_TAG so existing WSL2 distros also auto-extract app code on every new tag
- New feature: feat(frontend,desktop): display release tag version in navbar and auto-upgrade WSL2 by tag [desktop/src-tauri/src/main.rs]
- Commit ac565a5: feat(frontend,desktop): display release tag version in navbar and auto-upgrade WSL2 by tag (files: .github/workflows/release-desktop.yml,deploy/desktop/Dockerfile.wsl,desktop/src-tauri/src/main.rs,frontend/app/layouts/default.vue,frontend/nuxt.config.ts)
- UI polish on results page: removed logScope stage/all switcher (always all logs), made Files/Logs edge dock draggable across viewport with edge-snap + localStorage persistence, and added skeleton loaders for initial DAG/telemetry loading
- Replaced Download button in results file viewer with Open Folder (openInFolder); moved oraraksha-wsl-rootfs.tar.gz to tauri.windows.conf.json and added Linux (AppImage/deb) + macOS (dmg) build jobs to release-desktop.yml

## Key files
- `frontend/app/pages/index.vue`
- `desktop/src-tauri/src/main.rs`
- `desktop/src-tauri/tauri.conf.json`
- `deploy/standalone/compose.yml`
- `desktop/src-tauri/Cargo.lock`
- `desktop/src-tauri/Cargo.toml`
- `desktop/package.json`
- `deploy/desktop/oraraksha-start.sh`
- `deploy/standalone/compose.dev.yml`
- `desktop/ui/index.html`
- `deploy/desktop/Dockerfile.wsl`
- `frontend/app/layouts/default.vue`
- `desktop/src-tauri/capabilities/default.json`
- `frontend/app/composables/useLicenseStatus.ts`
- `data/db/standalone.db`
- `.github/workflows/release-desktop.yml`
- `frontend/nuxt.config.ts`
- `main.rs`
- `//127.0.0.1`
- `oraraksha-start.sh`

## Open questions
- None logged yet.
