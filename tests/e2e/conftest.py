"""Shared fixtures and helpers for OraRaksha sequential E2E test suites."""
from __future__ import annotations

import gzip
import hashlib
import os
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

# Isolate any in-process `app.*` imports from the Docker bind-mounted `./data` dir
# (which `api-init` chowns to UID 1000, while GitHub Actions `runner` is UID 1001).
_E2E_CLIENT_TMP = Path(tempfile.gettempdir()) / f"oraraksha-e2e-client-{os.getuid() if hasattr(os, 'getuid') else 'win'}"
(_E2E_CLIENT_TMP / "db").mkdir(parents=True, exist_ok=True)
(_E2E_CLIENT_TMP / "projects").mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DATA_DIR", str(_E2E_CLIENT_TMP))
os.environ.setdefault("PROJECTS_DIR", str(_E2E_CLIENT_TMP / "projects"))
_client_db = (_E2E_CLIENT_TMP / "db" / "client.db").resolve().as_posix()
os.environ.setdefault(
    "DATABASE_URL",
    f"sqlite:///{_client_db}" if sys.platform.startswith("win") else f"sqlite:////{_client_db.lstrip('/')}",
)

# Ensure `backend` and `oraraksha-workflow-core` are importable even without editable install.
REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT / "backend", REPO_ROOT / "packages" / "oraraksha-workflow-core" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BASE_URL = os.environ.get("E2E_API_BASE", "http://127.0.0.1:8004/api").rstrip("/")
WS_BASE = BASE_URL.replace("https://", "wss://", 1).replace("http://", "ws://", 1)

SKIP_RUN = os.environ.get("E2E_SKIP_RUN", "").strip() == "1"
STS_CONFIGURED = bool(os.environ.get("RUSTFS_STS_ACCESS_KEY", "").strip())
AUTH_DISABLED = os.environ.get("E2E_AUTH_DISABLED", "0").strip() == "1"
LICENSE_ENFORCE = os.environ.get("E2E_LICENSE_ENFORCE", "0").strip() == "1"

E2E_ADMIN_USER = os.environ.get("E2E_ADMIN_USER", "e2e-admin")
E2E_ADMIN_PASS = os.environ.get("E2E_ADMIN_PASS", "e2e-secret-pass-2026")


def make_fastq_gz(sample_name: str, reads: int = 4, read_len: int = 60) -> bytes:
    """Return deterministic gzipped FASTQ bytes for a sample."""
    seq = ("ACGT" * ((read_len // 4) + 1))[:read_len]
    qual = "I" * read_len
    lines: list[str] = []
    for idx in range(1, reads + 1):
        lines.append(f"@{sample_name}_read_{idx}/1")
        lines.append(seq)
        lines.append("+")
        lines.append(qual)
    payload = ("\n".join(lines) + "\n").encode("ascii")
    return gzip.compress(payload, mtime=0)


def upload_chunked(
    client: httpx.Client,
    pid: int,
    filename: str,
    data: bytes,
    *,
    kind: str = "auto",
    send_sha256: bool = True,
    resend_chunk_index: int | None = None,
    bad_sha256_chunk_index: int | None = None,
    slice_size: int | None = None,
    complete: bool = True,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Drive init -> PATCH ?chunk_index= -> complete ?kind= chunked upload flow."""
    req_headers = dict(headers or {})
    init_resp = client.post(
        f"/projects/{pid}/uploads/init",
        json={"filename": filename, "total_size": len(data)},
        headers=req_headers,
    )
    if init_resp.status_code != 201:
        return {"stage": "init", "response": init_resp}

    init_data = init_resp.json()
    upload_id = init_data["upload_id"]
    step = slice_size or int(init_data["chunk_size"])
    chunks = [data[i : i + step] for i in range(0, len(data), step)] if data else [b""]

    patch_responses: list[httpx.Response] = []
    for idx, chunk in enumerate(chunks):
        patch_headers = dict(req_headers)
        if send_sha256:
            digest = hashlib.sha256(chunk).hexdigest()
            if bad_sha256_chunk_index == idx:
                digest = "0" * 64
            patch_headers["X-Chunk-SHA256"] = digest

        resp = client.patch(
            f"/projects/{pid}/uploads/{upload_id}",
            params={"chunk_index": idx},
            content=chunk,
            headers=patch_headers,
        )
        patch_responses.append(resp)
        if resp.status_code != 200:
            return {"stage": "patch", "upload_id": upload_id, "response": resp, "patch_responses": patch_responses}

        if resend_chunk_index == idx:
            resend_resp = client.patch(
                f"/projects/{pid}/uploads/{upload_id}",
                params={"chunk_index": idx},
                content=chunk,
                headers=patch_headers,
            )
            patch_responses.append(resend_resp)
            if resend_resp.status_code != 200:
                return {
                    "stage": "patch_resend",
                    "upload_id": upload_id,
                    "response": resend_resp,
                    "patch_responses": patch_responses,
                }

    if not complete:
        return {"stage": "uploaded", "upload_id": upload_id, "patch_responses": patch_responses}

    comp_resp = client.post(
        f"/projects/{pid}/uploads/{upload_id}/complete",
        params={"kind": kind},
        headers=req_headers,
    )
    return {
        "stage": "complete",
        "upload_id": upload_id,
        "response": comp_resp,
        "patch_responses": patch_responses,
    }


@pytest.fixture(scope="session")
def api_client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=BASE_URL, timeout=30.0) as client:
        yield client


@pytest.fixture(scope="session")
def admin_token(api_client: httpx.Client) -> str:
    resp = api_client.post(
        "/auth/login",
        json={"username": E2E_ADMIN_USER, "password": E2E_ADMIN_PASS},
    )
    assert resp.status_code == 200, (
        f"Admin login failed ({resp.status_code}): {resp.text}. "
        "Ensure ADMIN_USERNAME and ADMIN_PASSWORD_HASH match E2E_ADMIN_USER/E2E_ADMIN_PASS."
    )
    token = resp.json().get("access_token")
    assert token, "Admin login response missing access_token"
    return str(token)


@pytest.fixture(scope="session")
def admin_headers(admin_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture()
def project_factory(api_client: httpx.Client) -> Iterator[Callable[..., dict[str, Any]]]:
    created_ids: list[int] = []

    def _create(
        name: str | None = None,
        analysis_mode: str = "somatic_paired",
    ) -> dict[str, Any]:
        proj_name = name or f"e2e_{uuid.uuid4().hex[:8]}"
        resp = api_client.post(
            "/projects",
            json={"name": proj_name, "analysis_mode": analysis_mode},
        )
        assert resp.status_code == 201, f"Failed to create project: {resp.status_code} {resp.text}"
        proj = resp.json()
        created_ids.append(int(proj["id"]))
        return proj

    yield _create

    for pid in reversed(created_ids):
        try:
            # Stop if active so DELETE doesn't hit 409
            api_client.post(f"/projects/{pid}/stop")
        except Exception:
            pass
        try:
            api_client.delete(f"/projects/{pid}")
        except Exception:
            pass
