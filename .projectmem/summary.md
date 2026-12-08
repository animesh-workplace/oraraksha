# projectmem - oraraksha

_Last updated: 2026-12-08_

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

## Notes
- Fixed inline PDF/HTML viewing (registered viewer.router before downloads.router so /files/ serves Content-Disposition: inline by default and ?download=1 for attachments) and enabled native VisualLinker block dragging in WorkflowLinkerGraph.vue.
- Auto-clear stale .snakemake/locks/* in backend/app/services/runner.py before launching/resuming Snakemake so resuming a killed/failed workflow never blocks on stale directory locks.
- Fixed Lucide client icon bundle (63 icons bundled locally, fixed plus-circle/check-circle-2/trash-2 names), replaced empty Gosling BAM tab with native Coverage + Read Alignment Tracks view ('Tabular' / 'Tracks'), redesigned index page with FilePond dropzones and single-select workflow/retention...
- Pinned r-ggplot2 = '>=3.5,<4.0' in workflow/pixi.toml (resolving ggplot2 3.5.2) to fix MapInsights R script crashing on unnamed labs('QV') under ggplot2 4.0.5; verified all 31/31 MapInsights PNGs generate and embed into Bamqc.html.
- Pruned dead legacy v1 Flask PoC, multi-server deploy/scripts, unused frontend components/pages/composables, and 9 unused npm packages (gosling.js, gsap, lenis, old fonts/icons) from standalone branch; client bundle dropped from 7.49 MB to 3.14 MB.
- New feature: feat(desktop): auto-install Podman, compose provider & uv on first run [desktop/src-tauri/src/main.rs]
- Desktop Tauri v2 gotchas solved: (1) bundle.icon must be explicitly declared in desktop/src-tauri/tauri.conf.json for Linux AppImage linuxdeploy; (2) Windows/macOS/Linux launcher auto-installs Podman + standalone docker-compose + uv/hf CLI and mounts HOST_HOME to /host_home on Windows; (3) Linux...
- New feature: feat(desktop): suppress Windows console popups, add 5-step setup UI & Windows-only v0.1.2 release [desktop/src-tauri/src/main.rs]
- Tauri v2 ACL is deny-by-default: desktop/src-tauri/capabilities/default.json MUST grant core:default + core:event:default to window 'main', otherwise window.__TAURI__.event.listen() rejects and blocks logs/step updates.
- Windows Podman gotcha: running 'podman machine start' under Win32 CREATE_NO_WINDOW causes 'your 131072x1 screen size is bogus' and kills win-sshproxy.exe. Solution: run podman machine init/start via PowerShell Start-Process -WindowStyle Hidden (allocates a real hidden console) and check 'podman...

## Key files
- `desktop/src-tauri/tauri.conf.json`
- `desktop/src-tauri/src/main.rs`
- `desktop/package.json`
- `desktop/src-tauri/Cargo.lock`
- `desktop/src-tauri/Cargo.toml`
- `desktop/ui/index.html`
- `backend/app/services/runner.py`
- `workflow/rules/qc_trim.smk`
- `deploy/standalone/compose.yml`
- `deploy/desktop/compose.yml`
- `desktop/src-tauri/capabilities/default.json`
- `/app/data/.tmp`
- `infra/nginx/portals.d/oraraksha.conf`
- `infra/gatus-config.yaml`
- `deploy/server-a/docker-compose.yml`
- `FilePondUploader.vue`
- `default.yaml`
- `Gosling.js`
- `install-standalone.sh`
- `WorkflowLinkerGraph.vue`

## Open questions
- None logged yet.
