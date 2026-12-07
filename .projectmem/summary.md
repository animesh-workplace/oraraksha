# projectmem - oraraksha

_Last updated: 2026-12-07_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- No issues logged yet.

## Decisions
- Serve OraRaksha natively at /oraraksha/ via Werkzeug DispatcherMiddleware with oraraksha_session cookie scoped to Path=/oraraksha/ on loopback port 127.0.0.1:8004 behind Anubis v1.28.2 and rootless Nginx 1.30-alpine.
- Use multi-stage Dockerfile: lightweight Python 3.11 web image and micromamba worker image with ./resources mounted :ro and TMPDIR=/app/data/.tmp.
- OraRaksha v2 architecture: monorepo (workflow/ Pixi+Snakemake 8+, backend/ FastAPI+Celery+SQLAlchemy2+Alembic, frontend/ Nuxt4+Bun, desktop/ Tauri v2). Web runs Server A (Nuxt+FastAPI+Postgres+Redis+sshfs/rclone mount) + Server B (Celery worker on local NVMe over SSH/VPN). Desktop runs Linux...

## Notes
- Upgraded Nuxt 4 frontend to Editorial Clinical Observatory design system with bespoke generated hero/specimen imagery, bundled Fontsource fonts, tree-shaken offline Solar icons, GSAP+ScrollTrigger+Lenis motion with prefers-reduced-motion bypass, and full workspace parity across all pages.
- Started OraRaksha v2 web Docker stack (postgres, redis, api, frontend, nginx, anubis on 127.0.0.1:8004), synced Nginx snippet to infra/nginx/portals.d/oraraksha.conf, reloaded nibmg-nginx, and added OraRaksha (Web & API) checks to infra/gatus-config.yaml (both passing).
- Redesigned user flow into Master-Detail Workbench (WorkbenchShell + 3-phase Stage/Monitor/Dossier studio) with FilePond 25 MB chunked uploader, interactive tumor-normal/patient Pair Builder, Sample x Snakemake matrix, and Clinical Dossier viewer. Enabled COMPOSE_PROFILES=single in .env +...
- Fixed FilePond maxFileSize in FilePondUploader.vue from '50GB' string (which FilePond toBytes parsed as 50 bytes) to integer 50 * 1024 * 1024 * 1024 bytes (50 GiB); verified live 85 MB chunked upload end-to-end.
- Fixed Snakemake launch failure in read-only worker container: added writable tmpfs /home/appuser (mode=1777) in docker-compose files, added HOME/XDG cache/config/MPLCONFIGDIR writable fallback in backend/app/services/runner.py, and fixed workflow/Snakefile configfile path via...
- Fixed FastQC v0.13.0 CLI option (-o -> --outdir) and trim_pe unbound CONDA_PREFIX adapter lookup in workflow/rules/qc_trim.smk; verified FastQC execution and full 30-job DAG dry-run in oraraksha-worker.
- Fixed Trimmomatic 1GB default heap OOM (passing -Xmx{params.heap} directly in workflow/rules/qc_trim.smk) and ANNOVAR coding_change.pl #!/usr/bin/perl missing Pod::Usage (routing /usr/bin/perl to Pixi perl in Dockerfile.worker). Verified all 30 Snakemake jobs end-to-end on data/test_data in...
- Built OraRaksha Standalone Local Web on branch 'standalone': install-standalone.sh (rootless Podman/Docker Compose, empty HF ORARAKSHA_RESOURCES_URL reusing local ./resources), auth-free SQLite+Snakemake backend with host-path sample sheet verification, 3-level retention cleanup, live per-stage...
- Replaced SSE with direct FastAPI WebSocket (/api/projects/{pid}/ws) over persistent Redis Pub/Sub, added dedicated Celery worker + Redis to deploy/standalone/compose.yml capped at 4 CPUs / 8g heap / 12g RAM, switched SQLite to NullPool + busy_timeout=15000 (fixing QueuePool exhaustion on...
- Linked OraRaksha Standalone to parent nibmg-nginx (/oraraksha/ -> 127.0.0.1:8088, /oraraksha/api/ + WebSockets -> 127.0.0.1:8089, /orarakhsha -> 301 /oraraksha/) and rebuilt standalone web with NUXT_APP_BASE_URL=/oraraksha/.

## Key files
- `workflow/rules/qc_trim.smk`
- `/app/data/.tmp`
- `infra/nginx/portals.d/oraraksha.conf`
- `infra/gatus-config.yaml`
- `deploy/server-a/docker-compose.yml`
- `FilePondUploader.vue`
- `backend/app/services/runner.py`
- `default.yaml`
- `Gosling.js`
- `install-standalone.sh`
- `deploy/standalone/compose.yml`

## Open questions
- None logged yet.
