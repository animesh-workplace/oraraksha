# projectmem - oraraksha

_Last updated: 2026-12-12_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- [DONE] #0003 Windows-only build failure: app.emit('license-status', ...) in cfg(windows) spawn_license_refresh requires Serialize+Clone, but LicenseStatus only derives Serialize+Debug — Linux cargo check doesn't compile cfg(windows) code so CI caught it (fixed)
- [DONE] #0002 User-reported Windows desktop bug: samplesheet template download errors and 'open results folder' does nothing. Candidates: (a) save_text_file Tauri dialog may fail without a parent window / capability; (b) __TAURI__ global may be undefined if withGlobalTauri is off in tauri.conf.json, making... [frontend/app/pages/index.vue, desktop/src-tauri] (fixed)
- [DONE] #0001 Code re-review found: STANDALONE_PORT/STANDALONE_API_PORT env values were interpolated unvalidated into the root 'bash -lc' WSL start command (shell-injection surface) and the Unix compose fallback computed '+ 10000' on a parse::<u16>() result, overflowing u16 above 55535 (debug panic / release... [desktop/src-tauri/src/main.rs] (fixed)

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

## Notes
- Rationale for 3-probe health retry before service restart: backend/app/api/health.py executes SELECT 1 on SQLite, so /api/health can transiently 500 with 'database is locked' while a Celery job writes. A single failed curl probe must NOT trigger the SIGTERM+SIGKILL restart (it would kill a... [deploy/desktop/oraraksha-start.sh]
- Investigation findings for issue 0002: (1) The webview loads the Nuxt app at http://127.0.0.1:8003 (bootstrap_oraraksha returns this URL; stub ui/index.html does location.replace). (2) useApiBase() in desktopMode first checks localStorage 'oraraksha_api_base' — a stale value like...
- Tauri v2 capability gotcha: a webview navigated to http://127.0.0.1:<port> (non-.localhost origin) is classified Origin::Remote in tauri 2.13 webview/mod.rs and every invoke() from it is rejected by the ACL unless the capability file declares remote.urls patterns like http://127.0.0.1:*. Symptom...
- Commit eb3d261: fix(desktop): fix Tauri v2 remote origin invoke ACL rejection for samplesheet & open folder (files: .env.example,.github/workflows/release-images.yml,.gitignore,CLAUDE.md,backend/app/config.py,code-review-findings.json)
- Commit 50876c5: feat(desktop): access-key licensing, bundled rclone/rootfs, hidden read-only RustFS mount (dev v0.3.0) (files: .github/workflows/ci.yml,.github/workflows/release-desktop.yml,.gitignore,backend/alembic/versions/0003_licensing.py,backend/app/api/admin.py,backend/app/api/jobs.py)
- Commit b4b2346: docs(deploy): license server setup script and guide (dev 10.10.6.80) (files: deploy/LICENSE_SERVER_SETUP.md,deploy/setup-license-server.sh)
- Commit c9b1f5c: fix(license): refuse key admin endpoints when auth is disabled; deploy wiring (env_file, boto3) (files: .gitignore,backend/app/api/admin.py,backend/tests/test_license.py,deploy/standalone/compose.yml,workflow/pixi.toml)
- Commit 72ec009: fix(rootfs): rename rclone build ARGs (RCLONE_VERSION env collides with rclone's own flag env) (files: deploy/desktop/Dockerfile.wsl)
- Commit 8285766: fix(desktop): derive Clone on LicenseStatus so cfg(windows) emit compiles (files: desktop/src-tauri/src/licensing.rs)
- Gotcha: oraraksha desktop Rust code has large cfg(windows)-only sections (spawn_license_refresh etc.); Linux cargo check does NOT compile them, so Windows-only trait-bound/compile errors only surface in GitHub Actions windows-latest jobs. Before pushing Rust changes touching cfg(windows) paths...

## Key files
- `desktop/src-tauri/tauri.conf.json`
- `desktop/src-tauri/src/main.rs`
- `desktop/src-tauri/Cargo.lock`
- `desktop/src-tauri/Cargo.toml`
- `desktop/package.json`
- `deploy/desktop/Dockerfile.wsl`
- `deploy/desktop/oraraksha-start.sh`
- `desktop/ui/index.html`
- `desktop/src-tauri/capabilities/default.json`
- `deploy/standalone/compose.yml`
- `oraraksha-start.sh`
- `main.rs`
- `//127.0.0.1`
- `workflow/pixi.toml`
- `deploy/desktop/compose.yml`
- `.github/workflows/release-desktop.yml`
- `backend/app/api/admin.py`
- `desktop/src-tauri/src/licensing.rs`
- `backend/app/services/runner.py`
- `workflow/rules/qc_trim.smk`

## Open questions
- None logged yet.
