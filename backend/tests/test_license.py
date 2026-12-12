"""Licensing: activation, quota, expiry, revocation, binding, credentials."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.services import license as lic

P = "/oraraksha/api"
FP = "f" * 32
FP2 = "e" * 32


@pytest.fixture(autouse=True)
def fake_creds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        lic,
        "mint_bucket_credentials",
        lambda: {"endpoint": "http://x", "bucket": "b", "access_key_id": "A", "secret_access_key": "S", "session_token": "T", "expires_at": "2099-01-01T00:00:00+00:00"},
    )


def _admin(client: TestClient) -> dict[str, str]:
    t = client.post(f"{P}/auth/login", json={"username": "Admin", "password": "admin-secret-pw"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def _mk(client: TestClient, **body) -> dict:
    r = client.post(f"{P}/admin/keys", json=body, headers=_admin(client))
    assert r.status_code == 201, r.text
    return r.json()


def _activate(client: TestClient, key: str, fp: str = FP):
    return client.post(f"{P}/license/activate", json={"key": key, "fingerprint": fp})


def _code(r) -> str:
    return r.json()["detail"]["code"]


def test_admin_requires_auth(client: TestClient) -> None:
    assert client.get(f"{P}/admin/keys").status_code in (401, 403)


def test_activate_and_credentials(client: TestClient) -> None:
    k = _mk(client, label="t", max_analyses=3, days=30)
    r = _activate(client, k["key"])
    assert r.status_code == 200
    j = r.json()
    assert j["remaining"] == 3 and j["credentials"]["session_token"] == "T" and j["lease"]
    assert client.get(f"{P}/license/public-key").json()["algorithm"] == "ed25519"
    # plaintext key is never stored or listed
    listing = client.get(f"{P}/admin/keys", headers=_admin(client)).json()
    assert "key" not in listing[0] and listing[0]["activations"] == 1


def test_invalid_key(client: TestClient) -> None:
    r = _activate(client, "ORK-NOPE-NOPE")
    assert r.status_code == 403 and _code(r) == "invalid_key"


def test_machine_binding_and_reset(client: TestClient) -> None:
    k = _mk(client, max_activations=1)
    assert _activate(client, k["key"], FP).status_code == 200
    assert _activate(client, k["key"], FP).status_code == 200  # same machine ok
    r = _activate(client, k["key"], FP2)
    assert r.status_code == 403 and _code(r) == "activation_limit"
    assert client.post(f"{P}/admin/keys/{k['id']}/reset-activations", headers=_admin(client)).status_code == 200
    assert _activate(client, k["key"], FP2).status_code == 200


def test_quota_consumption_and_idempotency(client: TestClient) -> None:
    k = _mk(client, max_analyses=2)
    lease = _activate(client, k["key"]).json()["lease"]
    c1 = client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "p1"})
    assert c1.status_code == 200 and c1.json()["remaining"] == 1 and c1.json()["receipt"]
    # retry of the same project does not consume again
    c1b = client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "p1"})
    assert c1b.json()["remaining"] == 1
    assert client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "p2"}).json()["remaining"] == 0
    r = client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "p3"})
    assert r.status_code == 403 and _code(r) == "quota_exhausted"
    # exhausted key still allows refresh (past results stay accessible / app can show status)
    assert client.post(f"{P}/license/refresh", json={"lease": lease}).status_code == 200


def test_unlimited_quota(client: TestClient) -> None:
    k = _mk(client)
    lease = _activate(client, k["key"]).json()["lease"]
    for i in range(5):
        r = client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": f"p{i}"})
        assert r.status_code == 200 and r.json()["remaining"] is None


def test_quota_race(client: TestClient) -> None:
    k = _mk(client, max_analyses=3)
    lease = _activate(client, k["key"]).json()["lease"]

    def go(i: int) -> int:
        return client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": f"r{i}"}).status_code

    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(go, range(8)))
    assert codes.count(200) == 3 and codes.count(403) == 5


def test_expiry_blocks(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    k = _mk(client, days=30, max_analyses=10)
    lease = _activate(client, k["key"]).json()["lease"]
    future = datetime.now(timezone.utc) + timedelta(days=31)
    monkeypatch.setattr(lic, "now", lambda: future)
    r = client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "late"})
    assert r.status_code == 403 and _code(r) == "expired"
    r2 = client.post(f"{P}/license/refresh", json={"lease": lease})
    assert r2.status_code == 403 and _code(r2) == "expired"


def test_revoke_and_extend(client: TestClient) -> None:
    h = _admin(client)
    k = _mk(client, max_analyses=1)
    lease = _activate(client, k["key"]).json()["lease"]
    client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "a"})
    ext = client.post(f"{P}/admin/keys/{k['id']}/extend", json={"add_analyses": 2, "add_days": 30}, headers=h).json()
    assert ext["max_analyses"] == 3 and ext["expires_at"]
    assert client.post(f"{P}/license/consume", json={"lease": lease, "project_ref": "b"}).status_code == 200
    client.post(f"{P}/admin/keys/{k['id']}/revoke", headers=h)
    r = client.post(f"{P}/license/refresh", json={"lease": lease})
    assert r.status_code == 403 and _code(r) == "revoked"
    assert _activate(client, k["key"]).status_code == 403


def test_tampered_or_foreign_lease_rejected(client: TestClient) -> None:
    k = _mk(client)
    lease = _activate(client, k["key"]).json()["lease"]
    body, sig = lease.split(".")
    bad = body + "." + sig[:-2] + ("AA" if not sig.endswith("AA") else "BB")
    r = client.post(f"{P}/license/refresh", json={"lease": bad})
    assert r.status_code == 403 and _code(r) == "invalid_lease"
    r = client.post(f"{P}/license/refresh", json={"lease": "garbage"})
    assert _code(r) == "invalid_lease"


def test_lease_expiry_capped_by_key_expiry(client: TestClient) -> None:
    k = _mk(client, days=1)
    j = _activate(client, k["key"]).json()
    exp = datetime.fromisoformat(j["lease_expires_at"])
    assert exp <= datetime.now(timezone.utc) + timedelta(days=1, minutes=1)


# ---------- desktop gate ----------
import json  # noqa: E402

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.services import license_gate  # noqa: E402


def _gate_setup(client, tmp_path, monkeypatch, **keyargs):
    k = _mk(client, **keyargs)
    j = _activate(client, k["key"]).json()
    f = tmp_path / "license.json"
    f.write_text(json.dumps({"server": "http://lic/oraraksha/api", "public_key": lic.public_key_b64(), "lease": j["lease"], "remaining": j["remaining"]}))
    monkeypatch.setattr(settings, "license_enforce", True)
    monkeypatch.setattr(settings, "license_file", str(f))
    return k, f


def _route_to_testclient(client, monkeypatch, offline=False):
    def fake_post(url, json=None, timeout=None):  # noqa: A002
        if offline:
            raise httpx.ConnectError("down")
        return client.post(url.replace("http://lic", ""), json=json)

    monkeypatch.setattr(license_gate.httpx, "post", fake_post)


def test_gate_disabled_by_default() -> None:
    license_gate.enforce("x")  # must not raise or touch files


def test_gate_requires_license_file(client, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "license_enforce", True)
    monkeypatch.setattr(settings, "license_file", str(tmp_path / "missing.json"))
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        license_gate.enforce("p")
    assert e.value.detail["code"] == "license_required"


def test_gate_online_consumes_and_blocks(client, tmp_path, monkeypatch) -> None:
    from fastapi import HTTPException

    k, f = _gate_setup(client, tmp_path, monkeypatch, max_analyses=1)
    _route_to_testclient(client, monkeypatch)
    license_gate.enforce("p1")
    assert json.loads(f.read_text())["remaining"] == 0
    license_gate.enforce("p1")  # idempotent retry
    with pytest.raises(HTTPException) as e:
        license_gate.enforce("p2")
    assert e.value.detail["code"] == "quota_exhausted"


def test_gate_offline_grace_and_flush(client, tmp_path, monkeypatch) -> None:
    from fastapi import HTTPException

    k, f = _gate_setup(client, tmp_path, monkeypatch, max_analyses=2)
    _route_to_testclient(client, monkeypatch, offline=True)
    license_gate.enforce("a")
    license_gate.enforce("b")
    assert json.loads(f.read_text())["pending"] == ["a", "b"]
    with pytest.raises(HTTPException) as e:
        license_gate.enforce("c")  # offline quota guard
    assert e.value.detail["code"] == "quota_exhausted"
    _route_to_testclient(client, monkeypatch)  # back online: queued ones are reported
    keys = client.get(f"{P}/admin/keys", headers=_admin(client)).json()
    assert keys[0]["used_analyses"] == 0
    with pytest.raises(HTTPException):
        license_gate.enforce("c")  # quota fully consumed by a, b
    keys = client.get(f"{P}/admin/keys", headers=_admin(client)).json()
    assert keys[0]["used_analyses"] == 2


def test_gate_offline_expired_lease_blocks(client, tmp_path, monkeypatch) -> None:
    from fastapi import HTTPException

    k, f = _gate_setup(client, tmp_path, monkeypatch)
    _route_to_testclient(client, monkeypatch, offline=True)
    future = datetime.now(timezone.utc) + timedelta(days=30)
    monkeypatch.setattr(license_gate.time, "time", lambda: future.timestamp())
    with pytest.raises(HTTPException) as e:
        license_gate.enforce("p")
    assert e.value.detail["code"] == "lease_expired"


def test_gate_revoked_blocks_online(client, tmp_path, monkeypatch) -> None:
    from fastapi import HTTPException

    k, f = _gate_setup(client, tmp_path, monkeypatch)
    _route_to_testclient(client, monkeypatch)
    client.post(f"{P}/admin/keys/{k['id']}/revoke", headers=_admin(client))
    with pytest.raises(HTTPException) as e:
        license_gate.enforce("p")
    assert e.value.detail["code"] == "revoked"


def test_start_endpoint_is_gated(client, tmp_path, monkeypatch) -> None:
    """End-to-end: POST /projects/{id}/start consumes quota; exhausted key returns 403."""
    k, f = _gate_setup(client, tmp_path, monkeypatch, max_analyses=1)
    _route_to_testclient(client, monkeypatch)
    from app.api import jobs

    monkeypatch.setattr(jobs, "enqueue_project_pipeline", lambda *a, **kw: "task-1")
    monkeypatch.setattr(jobs, "project_has_fastqs", lambda d: True)
    client.post(f"{P}/auth/register", json={"username": "researcher1", "password": "password123"})
    lr = client.post(f"{P}/auth/login", json={"username": "researcher1", "password": "password123"})
    assert lr.status_code == 200, lr.text
    t = lr.json()["access_token"]
    h = {"Authorization": f"Bearer {t}"}
    pid = client.post(f"{P}/projects", json={"name": "A", "analysis_mode": "germline"}, headers=h).json()["id"]
    pid2 = client.post(f"{P}/projects", json={"name": "B", "analysis_mode": "germline"}, headers=h).json()["id"]
    r1 = client.post(f"{P}/projects/{pid}/start", json={"mode": "fresh", "retention_policy": "keep_final_and_bams"}, headers=h)
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"{P}/projects/{pid2}/start", json={"mode": "fresh", "retention_policy": "keep_final_and_bams"}, headers=h)
    assert r2.status_code == 403 and r2.json()["detail"]["code"] == "quota_exhausted"


def test_key_admin_refused_when_auth_disabled(client, monkeypatch) -> None:
    """Standalone (AUTH_DISABLED) makes every caller an admin; key endpoints must stay closed."""
    monkeypatch.setattr(settings, "auth_disabled", True)
    assert client.get(f"{P}/admin/keys").status_code == 403
    assert client.post(f"{P}/admin/keys", json={}).status_code == 403
    # the public license API keeps working
    assert client.get(f"{P}/license/public-key").status_code == 200
