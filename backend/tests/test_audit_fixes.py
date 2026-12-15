"""Tests for audit remediation fixes (WS auth, WSL paths, run guards, upload hardening)."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.uploads import cleanup_stale_uploads
from app.auth.security import create_access_token
from app.config import settings
from app.db.models import JobRun, Project, UploadSession, User
from app.db.session import get_db
from app.services import runner as runner_mod
from app.services.runners.wsl import WslRunner


def _create_user_and_project(client: TestClient, username: str) -> tuple[str, int]:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        u = User(username=username, password_hash="x", role="researcher", is_active=True)
        db.add(u)
        db.commit()
        db.refresh(u)
        proj_dir = Path(settings.resolved_projects_dir()) / f"proj_{username}"
        proj_dir.mkdir(parents=True, exist_ok=True)
        p = Project(
            user_id=u.id,
            name=f"proj_{username}",
            analysis_mode="somatic_tumor_only",
            directory=str(proj_dir),
            status="created",
        )
        db.add(p)
        db.commit()
        db.refresh(p)
        tok = create_access_token(str(u.id), role=u.role, username=u.username)
        return tok, p.id
    finally:
        db.close()


def test_websocket_requires_auth_and_ownership(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    tok_a, pid_a = _create_user_and_project(client, "alice")
    tok_b, _ = _create_user_and_project(client, "bob")

    # Unauthenticated -> 4401
    with pytest.raises(WebSocketDisconnect) as exc_unauth:
        with client.websocket_connect(f"/oraraksha/api/projects/{pid_a}/ws"):
            pass
    assert exc_unauth.value.code == 4401

    # Wrong owner -> 4403
    with pytest.raises(WebSocketDisconnect) as exc_forbidden:
        with client.websocket_connect(f"/oraraksha/api/projects/{pid_a}/ws?token={tok_b}"):
            pass
    assert exc_forbidden.value.code == 4403

    # Missing project -> 4404
    with pytest.raises(WebSocketDisconnect) as exc_missing:
        with client.websocket_connect(f"/oraraksha/api/projects/99999/ws?token={tok_a}"):
            pass
    assert exc_missing.value.code == 4404

    # Owner -> snapshot frame
    with client.websocket_connect(f"/oraraksha/api/projects/{pid_a}/ws?token={tok_a}") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "snapshot"
        assert frame["project"]["id"] == pid_a


def test_wsl_runner_translates_all_paths_and_logs_failures(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    r = WslRunner()
    monkeypatch.setattr("app.services.runners.wsl.shutil.which", lambda name: None if name == "snakemake" else "wsl.exe")

    def fake_run(cmd, **_kwargs):
        if len(cmd) >= 3 and cmd[1] == "wslpath":
            win_path = cmd[3]
            if win_path == "BAD_PATH":
                return SimpleNamespace(returncode=1, stdout="", stderr="invalid path")
            linux_path = "/mnt/c/" + win_path.replace("C:\\", "").replace("\\", "/")
            return SimpleNamespace(returncode=0, stdout=linux_path + "\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.services.runners.wsl.subprocess.run", fake_run)

    args = [
        "snakemake",
        "--snakefile",
        r"C:\app\workflow\Snakefile",
        "--profile",
        r"C:\app\workflow\config\profiles\local",
        "--cores",
        "4",
        "--directory",
        r"C:\data\proj1",
        "--config",
        r"project_dir=C:\data\proj1",
        r"resources_dir=C:\resources",
        r"bed_file=C:\data\target.bed",
    ]
    wrapped = r.wrap_snakemake_command(args, Path(r"C:\app\workflow"))
    assert wrapped[0] == "wsl.exe"
    bash_cmd = wrapped[3]
    assert "/mnt/c/app/workflow/pixi.toml" in bash_cmd
    assert "/mnt/c/app/workflow/Snakefile" in bash_cmd
    assert "/mnt/c/app/workflow/config/profiles/local" in bash_cmd
    assert "/mnt/c/data/proj1" in bash_cmd
    assert "project_dir=/mnt/c/data/proj1" in bash_cmd
    assert "resources_dir=/mnt/c/resources" in bash_cmd
    assert "bed_file=/mnt/c/data/target.bed" in bash_cmd
    assert "C:\\" not in bash_cmd

    with caplog.at_level(logging.WARNING):
        assert r.to_container_path("BAD_PATH") == "BAD_PATH"
    assert "wslpath failed" in caplog.text


def test_start_disk_space_preflight(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    tok, pid = _create_user_and_project(client, "carol")
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    proj = db.get(Project, pid)
    assert proj is not None
    (Path(proj.directory) / "S1_R1.fastq.gz").write_bytes(b"fq")
    db.close()

    monkeypatch.setattr(settings, "min_free_gb_to_start", 5)
    monkeypatch.setattr(
        "app.api.jobs.shutil.disk_usage",
        lambda _p: SimpleNamespace(total=100 * 1024**3, used=98 * 1024**3, free=2 * 1024**3),
    )
    res = client.post(
        f"/oraraksha/api/projects/{pid}/start",
        json={"mode": "fresh", "retention_policy": "keep_final_and_bams"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 400
    assert "Insufficient disk space" in res.json()["detail"]


def test_reconcile_stale_runs_marks_dead_running_project_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    _, pid = _create_user_and_project(client, "dave")
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    proj = db.get(Project, pid)
    assert proj is not None
    proj.status = "running"
    run = JobRun(project_id=pid, snakemake_mode="fresh", threads=2, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)
    SessionCls = client.app.dependency_overrides[get_db].__closure__[0].cell_contents  # noqa: N806
    monkeypatch.setattr(runner_mod, "SessionLocal", SessionCls)
    db.close()

    count = runner_mod.reconcile_stale_runs()
    assert count == 1

    db2 = SessionCls()
    assert db2.get(Project, pid).status == "error"
    assert db2.get(JobRun, run.id).status == "error"
    db2.close()


def test_chunk_sha256_and_stale_upload_cleanup(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    tok, pid = _create_user_and_project(client, "eve")
    headers = {"Authorization": f"Bearer {tok}"}

    init = client.post(f"/oraraksha/api/projects/{pid}/uploads/init", json={"filename": "S1_R1.fastq.gz", "total_size": 4}, headers=headers)
    assert init.status_code == 201
    uid = init.json()["upload_id"]

    # Bad SHA-256 rejected
    bad = client.patch(
        f"/oraraksha/api/projects/{pid}/uploads/{uid}?chunk_index=0",
        content=b"ABCD",
        headers={**headers, "X-Chunk-SHA256": "0" * 64},
    )
    assert bad.status_code == 400

    # Valid SHA-256 accepted
    good_hash = hashlib.sha256(b"ABCD").hexdigest()
    good = client.patch(
        f"/oraraksha/api/projects/{pid}/uploads/{uid}?chunk_index=0",
        content=b"ABCD",
        headers={**headers, "X-Chunk-SHA256": good_hash},
    )
    assert good.status_code == 200

    # Stale upload session GC
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    sess = db.get(UploadSession, uid)
    assert sess is not None
    sess.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
    db.commit()
    cleaned = cleanup_stale_uploads(db, ttl_hours=24)
    assert cleaned == 1
    assert db.get(UploadSession, uid).status == "aborted"
    db.close()
