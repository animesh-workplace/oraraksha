# projectmem - oraraksha

_Last updated: 2026-12-09_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- No issues logged yet.

## Decisions
- Serve OraRaksha natively at /oraraksha/ via Werkzeug DispatcherMiddleware with oraraksha_session cookie scoped to Path=/oraraksha/ on loopback port 127.0.0.1:8004 behind Anubis v1.28.2 and rootless Nginx 1.30-alpine.
- Use multi-stage Dockerfile: lightweight Python 3.11 web image and micromamba worker image with ./resources mounted :ro and TMPDIR=/app/data/.tmp.
- OraRaksha v2 architecture: monorepo (workflow/ Pixi+Snakemake 8+, backend/ FastAPI+Celery+SQLAlchemy2+Alembic, frontend/ Nuxt4+Bun, desktop/ Tauri v2). Web runs Server A (Nuxt+FastAPI+Postgres+Redis+sshfs/rclone mount) + Server B (Celery worker on local NVMe over SSH/VPN). Desktop runs Linux...
- UI design system: pastel elevated workflow/retention cards, pastel FilePond dropzones (0.8rem sans subtitle), studio charcoal-ink squircle buttons, Figma-dotted VisualLinker DAG with exact data-vl-port anchors and GitHub Actions spinners, My Analysis table hiding unstarted 'created' drafts, and...
- Snakemake quick-win speedups: fastqc threads=1 for full parallel QC, bwa mem + samtools sort --write-index single-pass BAM sort+index with balanced threads, GATK HaplotypeCaller --native-pair-hmm-threads, and ANNOVAR table_annovar.pl -thread.
- Two separate container environments: deploy/standalone/compose.yml stays untouched for NIBMG server (/oraraksha/ behind nibmg-nginx), while deploy/desktop/compose.yml + desktop/ Tauri v2 launcher use pre-built GHCR images (ghcr.io/animesh-workplace/oraraksha-{core,web}) at '/' root and public HF...
- MANDATORY RELEASE RULE: Always explain all changes clearly to the user and verify desktop builds locally BEFORE pushing anything to GitHub. Never push unannounced.
- Windows desktop architecture (v0.2.0+): dropped Podman completely on Windows in favor of Direct WSL2 ('wsl --import OraRaksha' using lean ~160 MB oraraksha-wsl-rootfs.tar.gz built from deploy/desktop/Dockerfile.wsl). Eliminates Podman, Docker, win-sshproxy.exe, docker-compose.exe, and uvx on...
- Problem 0 implemented: DesktopConfig (install_root, resources_dir, install_completed) stored in Tauri app_config_dir(); Step 0 mandatory install location picker via tauri-plugin-dialog + DriveType=3 local fixed disk check + >=70 GB (55 GB refs + 15 GB headroom) + write-probe validation; all...
- Fixed Windows WSL2 bootstrap Problems 1, 2, 3 (v0.2.2): (1) pre-Step-1 stale WSL distro self-heal (wsl --shutdown + --unregister only when ext4.vhdx is missing); (2) Pixi .install-complete marker + rm -rf .pixi/envs + COLUMNS=120 + --link-mode copy fallback; (3) SQLite WAL DB moved to WSL2 ext4...

## Notes
- Release v0.1.3 (63fc0f3): Awaited Tauri event listeners before launch(), joined stdout/stderr reader threads so command errors display stderr, moved install dir from ~/.oraraksha to visible ~/OraRaksha, removed hardcoded podman machine --cpus/--memory flags.
- Release v0.1.4 (ca9d4af): Added desktop/src-tauri/capabilities/default.json (core:default + core:event:default) so Tauri v2 ACL permits bootstrap-log/bootstrap-step events; wrapped event.listen in try/catch.
- Release v0.1.5 (a47cc48): Fixed Windows Podman '131072x1 screen size is bogus' / win-sshproxy.exe failure by running podman machine init/start via PowerShell Start-Process -WindowStyle Hidden.
- Release v0.2.0 (b0d4ec4..7b9e3c6): Dropped Podman/Docker completely on Windows in favor of Direct WSL2 (wsl --import OraRaksha from ~124 MB oraraksha-wsl-rootfs.tar.gz built from deploy/desktop/Dockerfile.wsl with oven/bun:1.3.11-slim + Pixi + hf + Redis + FastAPI + Celery + Nuxt).
- Release v0.2.1 (367fcbe): Added pre-download disk space check + drive/folder picker when C: lacks 55 GB, routed HF_HOME/HF_XET_CACHE to chosen target drive, and synced custom /app/resources symlink.
- Release v0.2.2 (ba3e45c): Problem 0 user-chosen install_root (tauri-plugin-dialog, DriveType=3 fixed-disk >=70 GB check, zero C:\Users files); Problem 1 stale WSL2 registration self-heal before wsl --status; Problem 2 Pixi .install-complete marker + rm -rf .pixi/envs + COLUMNS=120 + --link-mode...
- Release v0.2.3 (4a64f4e): Fixed empty api.log/web.log & :8088 timeout caused by WSL2 8s idle shutdown by holding persistent 'wsl.exe -d OraRaksha -- sleep infinity' in WslKeepAlive state, using setsid -f + 0.0.0.0 bind + curl health check, and in-place include_str! sync of oraraksha-start.sh.
- Release v0.2.4 (0ecef86): Fixed desktop useApiBase() ignoring :8089 (had leftover :8004 override), added Blob template download, added _normalize_host_path() supporting D:\... & D:/... Windows paths alongside /mnt/d/..., and added /app/.oraraksha-version in-place upgrades.
- Release v0.2.5 (be8eb6b): Fixed Celery module typo (app.workers.celery_app -> app.worker.celery_app:celery_app) in oraraksha-start.sh + compose.yml, added native save_text_file Tauri Save As dialog for WebView2 sample sheet download, and added pkill before tar upgrade.
- Release v0.2.6 (e65a65b): Fixed SIGTERM exit code 15 during upgrade caused by pkill -f matching its own bash -lc argv by using bracketed [u]vicorn / [c]elery / [/]app regexes.

## Key files
- `desktop/src-tauri/tauri.conf.json`
- `desktop/src-tauri/src/main.rs`
- `desktop/src-tauri/Cargo.toml`
- `desktop/package.json`
- `desktop/src-tauri/Cargo.lock`
- `desktop/ui/index.html`
- `deploy/desktop/oraraksha-start.sh`
- `desktop/src-tauri/capabilities/default.json`
- `deploy/desktop/Dockerfile.wsl`
- `deploy/desktop/compose.yml`
- `oraraksha-start.sh`
- `backend/app/services/runner.py`
- `workflow/rules/qc_trim.smk`
- `deploy/standalone/compose.yml`
- `.github/workflows/release-desktop.yml`
- `/app/data-local/db/standalone.db`
- `frontend/app/pages/index.vue`
- `/app/data/.tmp`
- `infra/gatus-config.yaml`
- `infra/nginx/portals.d/oraraksha.conf`

## Open questions
- None logged yet.
