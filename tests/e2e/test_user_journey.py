"""Sequential end-to-end API user journey & edge-case tests against the live OraRaksha backend."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import websockets

from conftest import (
    AUTH_DISABLED,
    SKIP_RUN,
    WS_BASE,
    make_fastq_gz,
    upload_chunked,
)


def _is_ws_auth_rejection(exc: BaseException) -> bool:
    """Strictly verify 4401 close code or HTTP 401 rejection (never bare 'rejected')."""
    code = getattr(exc, "code", None)
    if code == 4401:
        return True
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is not None and getattr(rcvd, "code", None) == 4401:
        return True
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) == 401:
        return True
    text = str(exc)
    return "4401" in text or "HTTP 401" in text or "status code 401" in text


def test_01_system_capabilities(api_client: httpx.Client) -> None:
    resp = api_client.get("/system/capabilities")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data, dict)
    assert "mode" in data or "platform" in data or "runner_mode" in data


def test_02_template_downloads(api_client: httpx.Client) -> None:
    # 4-column wizard samplesheet
    ss = api_client.get("/templates/samplesheet", params={"mode": "somatic_paired"})
    assert ss.status_code == 200, ss.text
    header = ss.text.splitlines()[0].strip().split("\t")
    assert header == ["patient_id", "sample_name", "sample_type", "fastq_path"]

    # Demo patients TSV
    pts = api_client.get("/projects/demos/patients.tsv")
    assert pts.status_code == 200, pts.text
    assert len(pts.text.strip().splitlines()) >= 2


def test_03_project_lifecycle_and_initial_sheet_state(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    detail = api_client.get(f"/projects/{pid}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["project"]["id"] == pid
    assert body["samplesheet"]["state"] == "missing"


def test_04_chunked_upload_with_resend_and_sha256(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]
    fq_bytes = make_fastq_gz("T1_R1", reads=20)

    res = upload_chunked(
        api_client,
        pid,
        "T1_R1.fastq.gz",
        fq_bytes,
        send_sha256=True,
        resend_chunk_index=0,
    )
    assert res["stage"] == "complete"
    comp = res["response"]
    assert comp.status_code == 200, comp.text
    body = comp.json()
    assert body["filename"] == "T1_R1.fastq.gz"
    assert body["size_bytes"] == len(fq_bytes)
    # Re-sending chunk 0 must be idempotent (chunk 0 appears once in received_chunks)
    assert res["patch_responses"][-1].json()["received_chunks"] == [0]


def test_05_upload_rejections(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    # 1. Garbage/disallowed file type -> 400
    bad_type = api_client.post(
        f"/projects/{pid}/uploads/init",
        json={"filename": "malware.exe", "total_size": 128},
    )
    assert bad_type.status_code == 400

    # 2. Oversize (> 50 GB max_upload_bytes) -> 413 before filling disk
    oversize = api_client.post(
        f"/projects/{pid}/uploads/init",
        json={"filename": "huge_R1.fastq.gz", "total_size": 60 * 1024 * 1024 * 1024},
    )
    assert oversize.status_code == 413

    # 3. Incomplete chunks -> 400 on /complete
    init = api_client.post(
        f"/projects/{pid}/uploads/init",
        json={"filename": "partial_R1.fastq.gz", "total_size": 2048},
    )
    assert init.status_code == 201
    uid = init.json()["upload_id"]
    p = api_client.patch(
        f"/projects/{pid}/uploads/{uid}",
        params={"chunk_index": 0},
        content=b"only-ten-b",
    )
    assert p.status_code == 200
    comp = api_client.post(f"/projects/{pid}/uploads/{uid}/complete", params={"kind": "auto"})
    assert comp.status_code == 400


def test_06_corrupt_chunk_checksum(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]
    fq_bytes = make_fastq_gz("BAD_SHA", reads=4)

    res = upload_chunked(
        api_client,
        pid,
        "BAD_SHA_R1.fastq.gz",
        fq_bytes,
        send_sha256=True,
        bad_sha256_chunk_index=0,
    )
    assert res["stage"] == "patch"
    assert res["response"].status_code == 400


def test_07_samplesheet_mismatch_returns_200_then_ok(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    # Upload real FASTQs for T1 and N1
    for fname in ("T1_R1.fastq.gz", "T1_R2.fastq.gz", "N1_R1.fastq.gz", "N1_R2.fastq.gz"):
        r = upload_chunked(api_client, pid, fname, make_fastq_gz(fname))
        assert r["response"].status_code == 200, r["response"].text

    # Mismatched-but-well-formed samplesheet -> HTTP 200 with samplesheet_state == "mismatch" (NOT 400)
    mismatched_tsv = "tumor_id\tnormal_id\nWRONG_T\tWRONG_N\n"
    r_mis = api_client.post(
        f"/projects/{pid}/uploads/sheet/samplesheet",
        files={"file": ("samplesheet.tsv", mismatched_tsv.encode("utf-8"), "text/tab-separated-values")},
    )
    assert r_mis.status_code == 200, r_mis.text
    assert r_mis.json()["samplesheet_state"] == "mismatch"

    # Matching samplesheet -> HTTP 200 with samplesheet_state == "ok"
    matching_tsv = "tumor_id\tnormal_id\nT1\tN1\n"
    r_ok = api_client.post(
        f"/projects/{pid}/uploads/sheet/samplesheet",
        files={"file": ("samplesheet.tsv", matching_tsv.encode("utf-8"), "text/tab-separated-values")},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["samplesheet_state"] == "ok"


@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="verify_and_stage_inputs maps C:\\ -> /mnt/c for WSL2 backend; native Windows uvicorn has no /mnt/c",
)
def test_08_verify_valid_sheet_and_bed(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    # Upload FASTQs into project directory so we have real files on the backend host/container
    for fname in ("P1T_R1.fastq.gz", "P1T_R2.fastq.gz", "P1N_R1.fastq.gz", "P1N_R2.fastq.gz"):
        r = upload_chunked(api_client, pid, fname, make_fastq_gz(fname))
        assert r["response"].status_code == 200, r["response"].text

    # Build a 4-column wizard samplesheet referencing the uploaded FASTQ paths in project_dir
    pdir = api_client.get(f"/projects/{pid}").json()["project"]["directory"]
    assert pdir, "Project detail missing directory"
    sep = "\\" if "\\" in pdir and "/" not in pdir else "/"
    prefix = f"{pdir.rstrip('/\\\\')}{sep}"
    wizard_tsv = "\n".join(
        [
            "patient_id\tsample_name\tsample_type\tfastq_path",
            f"PAT1\tP1T\ttumor\t{prefix}P1T_R1.fastq.gz",
            f"PAT1\tP1T\ttumor\t{prefix}P1T_R2.fastq.gz",
            f"PAT1\tP1N\tnormal\t{prefix}P1N_R1.fastq.gz",
            f"PAT1\tP1N\tnormal\t{prefix}P1N_R2.fastq.gz",
        ]
    ) + "\n"
    bed_content = "chr1\t10000\t20000\tTARGET1\nchr2\t30000\t40000\tTARGET2\n"

    resp = api_client.post(
        f"/projects/{pid}/verify",
        data={"analysis_mode": "somatic_paired"},
        files={
            "samplesheet": ("samplesheet.tsv", wizard_tsv.encode("utf-8"), "text/tab-separated-values"),
            "bed_file": ("panel.bed", bed_content.encode("utf-8"), "text/plain"),
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True, f"Verify failed: {body}"
    assert len(body["dag"]["nodes"]) > 0
    assert len(body["dag"]["edges"]) > 0

    proj_detail = api_client.get(f"/projects/{pid}").json()["project"]
    assert proj_detail.get("bed_file") == "target.bed"


@pytest.mark.skipif(SKIP_RUN, reason="E2E_SKIP_RUN=1 (no worker in native matrix)")
def test_09_run_failure_path_terminal_error(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    for fname in ("F1T_R1.fastq.gz", "F1T_R2.fastq.gz", "F1N_R1.fastq.gz", "F1N_R2.fastq.gz"):
        r = upload_chunked(api_client, pid, fname, make_fastq_gz(fname))
        assert r["response"].status_code == 200
    r_ss = api_client.post(
        f"/projects/{pid}/uploads/sheet/samplesheet",
        files={"file": ("samplesheet.tsv", b"tumor_id\tnormal_id\nF1T\tF1N\n", "text/tab-separated-values")},
    )
    assert r_ss.status_code == 200
    assert r_ss.json()["samplesheet_state"] == "ok"

    start = api_client.post(f"/projects/{pid}/start", json={"mode": "fresh", "retention_policy": "keep_all"})
    assert start.status_code == 200, start.text

    # Without reference genomes in CI, Snakemake should terminate in `error` cleanly
    deadline = time.time() + 120
    final_proj = None
    while time.time() < deadline:
        final_proj = api_client.get(f"/projects/{pid}").json()["project"]
        if final_proj["status"] in ("error", "finished", "stopped"):
            break
        time.sleep(2.0)

    assert final_proj is not None
    assert final_proj["status"] == "error", f"Expected terminal error, got: {final_proj}"
    assert final_proj.get("error_message"), "Expected non-empty error_message on failed run"

    runs = api_client.get(f"/projects/{pid}/runs").json()
    assert len(runs) >= 1
    assert runs[0]["finished_at"] is not None


def test_10_stop_guards(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    # Idle project -> 409
    idle_stop = api_client.post(f"/projects/{pid}/stop")
    assert idle_stop.status_code == 409

    if SKIP_RUN:
        return

    # Start a run and immediately stop -> 200
    for fname in ("S1T_R1.fastq.gz", "S1T_R2.fastq.gz", "S1N_R1.fastq.gz", "S1N_R2.fastq.gz"):
        assert upload_chunked(api_client, pid, fname, make_fastq_gz(fname))["response"].status_code == 200
    assert (
        api_client.post(
            f"/projects/{pid}/uploads/sheet/samplesheet",
            files={"file": ("samplesheet.tsv", b"tumor_id\tnormal_id\nS1T\tS1N\n", "text/tab-separated-values")},
        ).status_code
        == 200
    )
    start = api_client.post(f"/projects/{pid}/start", json={"mode": "fresh"})
    assert start.status_code == 200, start.text
    stop = api_client.post(f"/projects/{pid}/stop")
    assert stop.status_code in (200, 409)  # 200 if still queued/running; 409 only if it already errored instantaneously
    if stop.status_code == 200:
        assert stop.json()["status"] == "stopping"


def test_11_sse_snapshot_stream(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    with api_client.stream("GET", f"/projects/{pid}/events") as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())

    assert "event: snapshot" in text
    assert f'"project_id": {pid}' in text or f'"project_id":{pid}' in text


def test_12_websocket_auth_matches_mode(
    api_client: httpx.Client,
    project_factory,
    admin_token: str,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    async def probe(token: str | None) -> dict:
        url = f"{WS_BASE}/projects/{pid}/ws"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with websockets.connect(url, additional_headers=headers) as ws:
            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            return json.loads(raw)

    if AUTH_DISABLED:
        # Standalone / AUTH_DISABLED=true: anonymous is auto-authenticated and receives snapshot
        msg = asyncio.run(probe(None))
        assert msg.get("type") == "snapshot"
    else:
        with pytest.raises(Exception) as exc_info:
            asyncio.run(probe(None))
        assert _is_ws_auth_rejection(exc_info.value), (
            f"Expected strict 4401/401 auth rejection, got: {exc_info.value!r}"
        )
        # Positive control: authenticated WS connects and receives snapshot
        msg = asyncio.run(probe(admin_token))
        assert msg.get("type") == "snapshot"


def test_12b_websocket_strict_4401_guard_when_auth_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Always verify the 4401 regression guard in-process even when the live stack runs AUTH_DISABLED=true."""
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from app.config import settings
    from app.main import create_app

    monkeypatch.setattr(settings, "auth_disabled", False)
    monkeypatch.setattr(settings, "api_prefix", "/api")
    app = create_app()
    with TestClient(app) as tc:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with tc.websocket_connect("/api/projects/1/ws") as ws:
                ws.receive_text()
        assert exc_info.value.code == 4401


def test_13_project_deletion_after_use(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]

    del_resp = api_client.delete(f"/projects/{pid}")
    assert del_resp.status_code in (200, 204), del_resp.text

    after = api_client.get(f"/projects/{pid}")
    assert after.status_code == 404


def test_14_stale_upload_ttl_cleanup() -> None:
    """Verify cleanup_stale_uploads aborts expired sessions and unlinks orphaned .part files."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.api.uploads import cleanup_stale_uploads
    from app.db.models import Base, Project, UploadSession, User

    with tempfile.TemporaryDirectory() as tmp:
        proj_dir = Path(tmp) / "proj"
        staging = proj_dir / ".uploading"
        staging.mkdir(parents=True)
        part = staging / "expired_sess.part"
        part.write_bytes(b"orphaned-data")

        engine = create_engine(f"sqlite:///{Path(tmp) / 'ttl.db'}")
        try:
            Base.metadata.create_all(engine)
            Session = sessionmaker(bind=engine)
            with Session() as db:
                u = User(username="u1", password_hash="x", role="researcher", is_active=True)
                db.add(u)
                db.flush()
                p = Project(user_id=u.id, name="p1", analysis_mode="somatic_paired", directory=str(proj_dir))
                db.add(p)
                db.flush()
                sess = UploadSession(
                    id="expired_sess",
                    project_id=p.id,
                    filename="a.fastq.gz",
                    total_size=100,
                    chunk_size=100,
                    received_chunks=[],
                    status="active",
                    created_at=datetime.now(timezone.utc) - timedelta(hours=48),
                )
                db.add(sess)
                db.commit()

                cleaned = cleanup_stale_uploads(db, ttl_hours=24)
                assert cleaned == 1
                db.refresh(sess)
                assert sess.status == "aborted"
                assert not part.exists()
        finally:
            engine.dispose()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Gate xfail runner test to Linux leg")
@pytest.mark.xfail(
    strict=True,
    reason="known bug — Popen not wrapped in runner; FileNotFoundError leaves project stuck running",
)
def test_15_missing_snakemake_binary_finalizes_as_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin known bug: missing snakemake binary raises FileNotFoundError in runner without finalizing job."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db.models import Base, JobRun, Project, User
    from app.services import runner as runner_mod

    with tempfile.TemporaryDirectory() as tmp:
        proj_dir = Path(tmp) / "proj"
        proj_dir.mkdir(parents=True)
        engine = create_engine(f"sqlite:///{Path(tmp) / 'runner.db'}")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)

        with Session() as db:
            u = User(username="u_run", password_hash="x", role="researcher", is_active=True)
            db.add(u)
            db.flush()
            p = Project(user_id=u.id, name="p_run", analysis_mode="somatic_paired", directory=str(proj_dir))
            db.add(p)
            db.flush()
            r = JobRun(project_id=p.id, snakemake_mode="fresh", threads=1, status="queued")
            db.add(r)
            db.commit()
            pid, rid = p.id, r.id

        from app.config import settings

        monkeypatch.setattr(settings, "runner_mode", "local")
        monkeypatch.setattr(runner_mod, "SessionLocal", Session)
        monkeypatch.setattr(
            runner_mod,
            "build_snakemake_command",
            lambda *a, **kw: ["/nonexistent/snakemake-binary-e2e"],
        )

        try:
            runner_mod.execute_snakemake_job(pid, rid, mode="fresh")
        except FileNotFoundError:
            # Expected today because Popen is not wrapped; fall through to assert DB state
            pass

        with Session() as db:
            p_after = db.get(Project, pid)
            r_after = db.get(JobRun, rid)
            assert p_after is not None and r_after is not None
            assert p_after.status == "error"
            assert r_after.status == "error"
            assert r_after.finished_at is not None
