"""Pytest fixtures for OraRaksha v2 FastAPI backend."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth.security import hash_password
from app.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    projects_dir = data_dir / "projects"
    (data_dir / "db").mkdir(parents=True)
    projects_dir.mkdir(parents=True)

    monkeypatch.setattr(settings, "data_dir", str(data_dir))
    monkeypatch.setattr(settings, "projects_dir", str(projects_dir))
    monkeypatch.setattr(settings, "secret_key", "test-secret-key-at-least-32-characters-long")
    monkeypatch.setattr(settings, "admin_password_hash", hash_password("admin-secret-pw"))
    monkeypatch.setattr(settings, "runner_mode", "local")
    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "upload_chunk_size", 16)

    db_url = f"sqlite:///{data_dir / 'db' / 'test.db'}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)

    app = create_app()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as tc:
        yield tc
    eng.dispose()
