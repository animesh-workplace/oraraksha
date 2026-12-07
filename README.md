# OraRaksha v2 Portal

OraRaksha v2 is a modular targeted sequencing somatic and germline variant analysis platform built around a shared **Pixi + Snakemake 8+** bioinformatics core, **FastAPI + Celery + SQLAlchemy 2 / Alembic** backend, **Nuxt 4 (Bun)** frontend, and **Tauri v2** cross-platform desktop shell.

## Architecture Overview

1. **Web Portal (`/oraraksha/` — Two-Server Topology):**
   - **Server A (Web Host):** Outer Nginx + Anubis (`127.0.0.1:${HTTP_PORT}`, default `8004`) → internal rootless Nginx (`nginx:1.30-alpine`) → **Nuxt 4 (Bun)** + **FastAPI** + **PostgreSQL** + **Redis**. Uploads (25 MB resumable chunks) write directly to an `sshfs`/`rclone` mount backed by Server B's local storage.
   - **Server B (Heavy Compute Host):** **Celery Worker (`Pixi + Snakemake 8+`)** operating directly on its own local NVMe storage (`data/projects/` + `resources/:ro`), connecting outbound over SSH tunnel/WireGuard to Server A's Redis and PostgreSQL.
2. **Universal Desktop App (`desktop/` — Linux & Windows):**
   - **Tauri v2** wrapping the static Nuxt UI + local FastAPI sidecar + SQLite, with a **Local / Remote Server** switcher.
   - **Linux:** runs `Pixi + Snakemake` locally.
   - **Windows:** runs natively without requiring WSL2/Docker/Admin (connects to a remote Linux FastAPI server + views local reports/CSVs), and auto-unlocks local execution if WSL2 or Docker is already present.

## Repository Layout

| Path | Purpose |
| :--- | :--- |
| `workflow/` | Shared `pixi.toml`, Snakemake 8+ `Snakefile` + `rules/*.smk`, variant/CSV/MANE/ReportLab scripts & unit tests |
| `backend/` | FastAPI API, JWT cookie/bearer auth, chunked uploads, SSE stream, Alembic migrations, Celery worker & pytest suite |
| `frontend/` | Nuxt 4 + Bun UI (`bun run build` for `/oraraksha/` SSR; `bun run generate` for Desktop SPA) |
| `desktop/` | Tauri v2 Windows + Linux shell (`src-tauri/`) + sidecar packager |
| `deploy/server-a/` | Hardened Web Compose stack (`postgres`, `redis`, `api`, `frontend`, `nginx`, `anubis`) |
| `deploy/server-b/` | Heavy compute worker Compose + systemd + SSH tunnel units |
| `docker/nginx/` | Outer-Nginx snippet (`host-nginx-snippet.conf`) and self-contained 503 `maintenance.html` |
| `scripts/` | `sync-host-nginx.sh`, `check-production.sh`, `setup-ssh-tunnel.sh` |

## Quick Start

### 1. Configure `.env`

```bash
cp .env.example .env
# Generate SECRET_KEY and ANUBIS_ED25519_PRIVATE_KEY_HEX:
openssl rand -hex 32
openssl rand -hex 32
# Generate ADMIN_PASSWORD_HASH:
cd backend && python -m app.cli hash-password
```

### 2. Run Tests Locally

```bash
# Workflow unit tests (uses Pixi or env/main Python with reportlab)
./env/main/bin/python -m pytest workflow/tests -v

# Backend API + Alembic migration tests
cd backend && pytest -v

# Frontend Bun build + static Desktop export
cd frontend && bun install && bun run build && bun run generate
```

### 3. Deploy Server A & Server B

```bash
# On Server A:
docker compose -f deploy/server-a/docker-compose.yml --env-file .env up -d --build
./scripts/sync-host-nginx.sh /etc/nginx/portals.d /var/www/maintenance
sudo nginx -t && sudo systemctl reload nginx

# On Server B (via Docker or systemd):
./scripts/setup-ssh-tunnel.sh tunnel oraraksha@server-a
docker compose -f deploy/server-b/docker-compose.worker.yml --env-file .env up -d --build
```
