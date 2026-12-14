# #0029 Linux Docker api container fails alembic upgrade head with sqlite3.OperationalError when host UID != 1000

- 2026-12-14T21:54:48Z `issue`: Linux Docker api container fails alembic upgrade head with sqlite3.OperationalError when host UID != 1000 [deploy/desktop/compose.yml]
- 2026-12-14T21:54:49Z `fix`: Pass host UID:GID via CONTAINER_UID/CONTAINER_GID in main.rs (0:0 for rootless Podman) and set user + HOME=/home/appuser on api/worker in deploy/desktop/compose.yml (v0.3.0-dev.15, v0.3.0-dev.16) [desktop/src-tauri/src/main.rs:1320]
