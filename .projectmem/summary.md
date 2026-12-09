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
- Fixed Lucide client icon bundle (63 icons bundled locally, fixed plus-circle/check-circle-2/trash-2 names), replaced empty Gosling BAM tab with native Coverage + Read Alignment Tracks view ('Tabular' / 'Tracks'), redesigned index page with FilePond dropzones and single-select workflow/retention...
- Pinned r-ggplot2 = '>=3.5,<4.0' in workflow/pixi.toml (resolving ggplot2 3.5.2) to fix MapInsights R script crashing on unnamed labs('QV') under ggplot2 4.0.5; verified all 31/31 MapInsights PNGs generate and embed into Bamqc.html.
- Pruned dead legacy v1 Flask PoC, multi-server deploy/scripts, unused frontend components/pages/composables, and 9 unused npm packages (gosling.js, gsap, lenis, old fonts/icons) from standalone branch; client bundle dropped from 7.49 MB to 3.14 MB.
- New feature: feat(desktop): auto-install Podman, compose provider & uv on first run [desktop/src-tauri/src/main.rs]
- Desktop Tauri v2 gotchas solved: (1) bundle.icon must be explicitly declared in desktop/src-tauri/tauri.conf.json for Linux AppImage linuxdeploy; (2) Windows/macOS/Linux launcher auto-installs Podman + standalone docker-compose + uv/hf CLI and mounts HOST_HOME to /host_home on Windows; (3) Linux...
- New feature: feat(desktop): suppress Windows console popups, add 5-step setup UI & Windows-only v0.1.2 release [desktop/src-tauri/src/main.rs]
- Tauri v2 ACL is deny-by-default: desktop/src-tauri/capabilities/default.json MUST grant core:default + core:event:default to window 'main', otherwise window.__TAURI__.event.listen() rejects and blocks logs/step updates.
- Windows Podman gotcha: running 'podman machine start' under Win32 CREATE_NO_WINDOW causes 'your 131072x1 screen size is bogus' and kills win-sshproxy.exe. Solution: run podman machine init/start via PowerShell Start-Process -WindowStyle Hidden (allocates a real hidden console) and check 'podman...
- New feature: feat(desktop): switch Windows to Direct WSL2 rootfs (drop Podman, v0.2.0) [deploy/desktop/oraraksha-start.sh]
- New feature: feat(desktop): add pre-download disk space check, drive/folder picker & off-C HF cache (v0.2.1) [deploy/desktop/oraraksha-start.sh]

## Key files
- `desktop/src-tauri/tauri.conf.json`
- `desktop/src-tauri/src/main.rs`
- `desktop/package.json`
- `desktop/src-tauri/Cargo.toml`
- `desktop/src-tauri/Cargo.lock`
- `desktop/ui/index.html`
- `deploy/desktop/Dockerfile.wsl`
- `backend/app/services/runner.py`
- `workflow/rules/qc_trim.smk`
- `deploy/standalone/compose.yml`
- `deploy/desktop/compose.yml`
- `.github/workflows/release-desktop.yml`
- `desktop/src-tauri/capabilities/default.json`
- `deploy/desktop/oraraksha-start.sh`
- `/app/data/.tmp`
- `infra/gatus-config.yaml`
- `infra/nginx/portals.d/oraraksha.conf`
- `deploy/server-a/docker-compose.yml`
- `FilePondUploader.vue`
- `default.yaml`

## Open questions
- None logged yet.
