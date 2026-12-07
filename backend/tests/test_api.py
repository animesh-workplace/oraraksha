"""Backend integration tests: auth, cookies, projects, chunked uploads, SSE, security."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_capabilities(client: TestClient) -> None:
    r = client.get("/oraraksha/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    cap = client.get("/oraraksha/api/system/capabilities")
    assert cap.status_code == 200
    assert "os" in cap.json()
    assert "compute_mode" in cap.json()


def test_auth_cookie_scoping_and_admin(client: TestClient) -> None:
    r_reg = client.post("/oraraksha/api/auth/register", json={"username": "researcher1", "password": "password123"})
    assert r_reg.status_code == 201

    r_login = client.post("/oraraksha/api/auth/login", json={"username": "researcher1", "password": "password123"})
    assert r_login.status_code == 200
    cookie_headers = r_login.headers.get_list("set-cookie")
    assert any("oraraksha_token=" in h and "Path=/oraraksha/" in h and "HttpOnly" in h for h in cookie_headers)
    token = r_login.json()["access_token"]

    r_me = client.get("/oraraksha/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200
    assert r_me.json()["username"] == "researcher1"

    r_adm = client.post("/oraraksha/api/auth/login", json={"username": "Admin", "password": "admin-secret-pw"})
    assert r_adm.status_code == 200
    adm_token = r_adm.json()["access_token"]
    r_users = client.get("/oraraksha/api/admin/users", headers={"Authorization": f"Bearer {adm_token}"})
    assert r_users.status_code == 200
    assert len(r_users.json()) == 1


def test_project_chunked_upload_and_sse(client: TestClient) -> None:
    client.post("/oraraksha/api/auth/register", json={"username": "bio_user", "password": "password123"})
    token = client.post("/oraraksha/api/auth/login", json={"username": "bio_user", "password": "password123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    pr = client.post("/oraraksha/api/projects", json={"name": "Oral Panel 1", "analysis_mode": "germline"}, headers=headers)
    assert pr.status_code == 201
    pid = pr.json()["id"]

    payload = b"@read1\nACGTACGTACGT\n+\nIIIIIIIIIIII\n"
    init = client.post(
        f"/oraraksha/api/projects/{pid}/uploads/init",
        json={"filename": "S1_R1.fastq", "total_size": len(payload)},
        headers=headers,
    )
    assert init.status_code == 201
    uid = init.json()["upload_id"]
    csize = init.json()["chunk_size"]
    assert csize == 16

    for idx in range(0, len(payload), csize):
        chunk = payload[idx : idx + csize]
        ch = client.patch(
            f"/oraraksha/api/projects/{pid}/uploads/{uid}?chunk_index={idx // csize}",
            content=chunk,
            headers=headers,
        )
        assert ch.status_code == 200

    comp = client.post(f"/oraraksha/api/projects/{pid}/uploads/{uid}/complete", headers=headers)
    assert comp.status_code == 200
    assert comp.json()["filename"] == "S1_R1.fastq"
    assert comp.json()["size_bytes"] == len(payload)

    det = client.get(f"/oraraksha/api/projects/{pid}", headers=headers)
    assert det.status_code == 200
    assert any(f["name"] == "S1_R1.fastq" for f in det.json()["files"])

    # Path traversal blocked
    bad_dl = client.get(f"/oraraksha/api/projects/{pid}/files/../../etc/passwd", headers=headers)
    assert bad_dl.status_code in (400, 404)

    # SSE snapshot stream for non-running project completes cleanly
    sse = client.get(f"/oraraksha/api/projects/{pid}/events", headers=headers)
    assert sse.status_code == 200
    assert "event: snapshot" in sse.text

    # Staging summary, interactive sheets-json, worker status, and staged file delete
    ws = client.get("/oraraksha/api/system/worker-status")
    assert ws.status_code == 200 and ws.json()["online"] is True

    ss_save = client.post(
        f"/oraraksha/api/projects/{pid}/uploads/sheets-json",
        json={"kind": "patients", "rows": [{"col1": "S1", "col2": "Patient Alpha"}]},
        headers=headers,
    )
    assert ss_save.status_code == 200

    summary = client.get(f"/oraraksha/api/projects/{pid}/staging-summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["patient_rows"] == [{"sample_id": "S1", "patient_name": "Patient Alpha"}]

    del_res = client.delete(f"/oraraksha/api/projects/{pid}/uploads/staged/S1_R1.fastq", headers=headers)
    assert del_res.status_code == 200
