# OraRaksha v2 Portal

OraRaksha v2 is a targeted sequencing somatic and germline variant analysis platform built around a shared **Pixi + Snakemake 8+** bioinformatics core (`linux-64`), **FastAPI + Celery + SQLAlchemy 2 / Alembic** backend, **Nuxt 4 (Bun)** frontend & admin portal, and **Tauri v2** cross-platform desktop app (Windows WSL2, Linux Docker/Podman, macOS Docker/Podman).

## Repository Layout

| Path | Purpose |
| :--- | :--- |
| `packages/oraraksha-workflow-core/` | Installable shared Python package (`samplesheet`, `filter_variants`, `mane_lookup`, `vcf_to_csv`, `report_pdf`, `progress_hook` / `ORARAKSHA_EVENT`) |
| `workflow/` | `pixi.toml` (`linux-64`), Snakemake 8+ `Snakefile` & `rules/*.smk` |
| `backend/` | FastAPI API, licensing/STS gate, chunked uploads, WebSocket stream, Alembic migrations, Celery worker & `pytest` suite |
| `frontend/` | Nuxt 4 + Bun UI (`/oraraksha/` web SSR and `/` desktop mode) |
| `admin-frontend/` | Separate Nuxt 4 + Bun key-management admin UI (`/oraraksha/admin/`), intentionally air-gapped from `frontend/` so production can host licensing without the `full` research workbench |
| `desktop/` | Tauri v2 shell (`src-tauri/src/platform/{windows,linux,macos}.rs`), `license-core/` Rust crate, and setup UI (`ui/`) |
| `deploy/standalone/` | Dockerfiles (`Dockerfile.api`, `Dockerfile.web`, `Dockerfile.admin`) for the portal stack |
| `deploy/desktop/` | Desktop container compose (`compose.yml`), Windows WSL2 rootfs (`Dockerfile.wsl`), and `oraraksha-start.sh` |
| `docker/nginx/` | Outer-Nginx snippet (`host-nginx-snippet.conf`) synced into `research-nibmg/infra/nginx/portals.d/` |
| `maintenance/` | Self-contained 503 maintenance page (`oraraksha.html`) |
| `docker-compose.yml` | NIBMG-compliant portal Compose stack (`redis`, `api-init`, `api`, `worker`, `web`, `admin-ui`) |
| `docker-compose.podman.yml` | Rootless Podman overlay (`userns_mode: keep-id` on UID-pinned services) |
| `docker-compose.dev.yml` | Source-mounted local dev Compose stack (Nuxt HMR + Uvicorn `--reload`) |

## Quick Start

### 1. Run Tests Locally

```bash
# Shared workflow core tests
cd packages/oraraksha-workflow-core && python -m pytest -v

# Backend API, licensing, and Alembic tests
cd backend && python -m pytest -v

# Desktop Rust & license-core tests
cargo test --manifest-path desktop/license-core/Cargo.toml
cargo test --manifest-path desktop/src-tauri/Cargo.toml

# Frontend Bun build
cd frontend && bun install && bun run build
```

### 2. Run as an NIBMG Portal (from `research-nibmg` root)

```bash
pixi run portal-up oraraksha        # Starts docker-compose.yml (+ docker-compose.podman.yml on Podman)
pixi run portal-up oraraksha --dev  # Source-mounted HMR dev stack (docker-compose.dev.yml)
pixi run infra-sync-portals         # Syncs docker/nginx/host-nginx-snippet.conf
pixi run infra-validate             # Validates ports, binds, and Nginx snippets
```

All published ports bind strictly to `127.0.0.1` and read `HTTP_PORT` (default `8003`), `STANDALONE_API_PORT` (default `8004`), and `ADMIN_PORT` (default `8006`).
