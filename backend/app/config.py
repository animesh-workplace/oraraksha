"""OraRaksha v2 backend configuration."""
from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_allowed_origins() -> list[str]:
    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "tauri://localhost",
        "http://tauri.localhost",
    ]
    raw_port = os.getenv("HTTP_PORT") or os.getenv("STANDALONE_PORT") or "8003"
    try:
        port = int(raw_port)
    except ValueError:
        port = 8003
    for p in {port, port + 10_000} if port + 10_000 <= 65535 else {port}:
        origins.append(f"http://localhost:{p}")
        origins.append(f"http://127.0.0.1:{p}")
    return origins


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "OraRaksha API"
    app_version: str = "2.0.0"

    # Sub-path routing: "/oraraksha/api" on Web behind Nginx+Anubis, "/api" or "" on Desktop
    api_prefix: str = "/oraraksha/api"
    cookie_path: str = "/oraraksha/"
    cookie_name: str = "oraraksha_token"
    cookie_secure: bool = True
    cookie_samesite: str = "lax"

    # Security & auth
    secret_key: str = "dev-insecure-change-me-at-least-32-chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 720
    admin_username: str = "Admin"
    admin_password_hash: str = ""
    require_admin_approval: bool = False
    auth_disabled: bool = False
    host_home: str = ""

    # Desktop licensing (access keys) + RustFS short-lived bucket credentials
    license_signing_key: str = ""  # 64 hex chars (Ed25519 seed). Dev fallback derives from secret_key.
    license_lease_hours: int = 48
    license_enforce: bool = False  # True inside the desktop distro (set by oraraksha-start.sh)
    license_file: str = ""  # default: <data_dir>/.tmp/license.json
    license_gate_timeout: float = 8.0
    license_cred_seconds: int = 3600
    rustfs_endpoint: str = ""  # e.g. http://10.10.6.80 (local) or https://research.nibmg.ac.in (prod)
    rustfs_bucket: str = "oraraksha-bucket"
    rustfs_region: str = "us-east-1"
    rustfs_sts_access_key: str = ""  # dedicated minting identity (server-side only)
    rustfs_sts_secret_key: str = ""

    # Storage & workflow paths
    # On Server A: point data_dir/projects_dir to the sshfs/rclone mount from Server B.
    # On Server B / Single / Standalone: point to local NVMe data/projects.
    data_dir: str = str(Path(__file__).resolve().parents[2] / "data")
    projects_dir: str = ""
    resources_dir: str = str(Path(__file__).resolve().parents[2] / "resources")
    workflow_dir: str = str(Path(__file__).resolve().parents[2] / "workflow")

    # Database: PostgreSQL on Web, SQLite on Standalone
    database_url: str = ""
    auto_create_tables: bool = True

    # Execution & event bus: "celery" on Web, "local" on Standalone
    runner_mode: str = "celery"
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = ""
    celery_result_backend: str = ""

    # Pipeline tuning (conservative defaults so API/host stays responsive)
    threads: int = 4
    java_max_heap: str = "8g"
    min_free_gb_to_start: int = 5
    upload_chunk_size: int = 25 * 1024 * 1024
    max_upload_bytes: int = 50 * 1024 * 1024 * 1024
    upload_session_ttl_hours: int = 24
    max_active_uploads_per_project: int = 16

    # CORS (primarily for Desktop remote mode or local dev)
    allowed_origins: list[str] = _default_allowed_origins()

    def resolved_projects_dir(self) -> Path:
        return Path(self.projects_dir) if self.projects_dir else Path(self.data_dir) / "projects"

    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_dir = Path(self.data_dir) / "db"
        db_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_dir / 'oraraksha_v2.db'}"

    def resolved_broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    def resolved_backend_url(self) -> str:
        return self.celery_result_backend or self.redis_url

    def resolved_api_prefix(self) -> str:
        p = self.api_prefix.strip()
        if not p or p == "/":
            return ""
        return "/" + p.strip("/")

    def resolved_cookie_path(self) -> str:
        p = self.cookie_path.strip()
        if not p:
            return "/"
        if not p.startswith("/"):
            p = "/" + p
        return p if p.endswith("/") else p + "/"


settings = Settings()


def ensure_runtime_dirs() -> None:
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    (Path(settings.data_dir) / "db").mkdir(parents=True, exist_ok=True)
    (Path(settings.data_dir) / ".tmp").mkdir(parents=True, exist_ok=True)
    settings.resolved_projects_dir().mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TMPDIR", str(Path(settings.data_dir) / ".tmp"))
