"""Sequential E2E license, quota enforcement, and STS edge-case tests."""
from __future__ import annotations

import base64
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.config import settings
from app.services.license import sign_token

from conftest import LICENSE_ENFORCE, STS_CONFIGURED, make_fastq_gz, upload_chunked


def _create_key(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
    *,
    label: str | None = None,
    max_analyses: int | None = 2,
    max_activations: int = 1,
    days: int | None = 30,
) -> dict[str, Any]:
    resp = api_client.post(
        "/admin/keys",
        headers=admin_headers,
        json={
            "label": label or f"e2e-{uuid.uuid4().hex[:8]}",
            "max_analyses": max_analyses,
            "max_activations": max_activations,
            "days": days,
        },
    )
    assert resp.status_code == 201, f"Create key failed: {resp.status_code} {resp.text}"
    return resp.json()


def _error_code(resp: httpx.Response) -> str:
    detail = resp.json().get("detail")
    if isinstance(detail, dict):
        return str(detail.get("code", ""))
    return str(detail or "")


def _mint_lease(kid: int, fp: str, remaining: int | None = 1) -> str:
    now_ts = int(time.time())
    return sign_token(
        {
            "kid": kid,
            "fp": fp,
            "iat": now_ts,
            "exp": now_ts + 3600,
            "remaining": remaining,
            "key_expires": None,
        }
    )


def test_01_admin_routes_refuse_anonymous(api_client: httpx.Client) -> None:
    r_list = api_client.get("/admin/keys")
    assert r_list.status_code in (401, 403), f"Expected 401/403, got {r_list.status_code}: {r_list.text}"

    r_create = api_client.post("/admin/keys", json={"label": "anon-attempt", "max_analyses": 1})
    assert r_create.status_code in (401, 403), f"Expected 401/403, got {r_create.status_code}: {r_create.text}"


@pytest.mark.skipif(not STS_CONFIGURED, reason="Requires RUSTFS_STS_ACCESS_KEY (RustFS STS overlay)")
def test_02_headline_quota_exhaustion_at_exactly_n(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    created = _create_key(api_client, admin_headers, max_analyses=2, max_activations=1)
    kid = created["id"]
    raw_key = created["key"]
    fp = f"fp-quota-{uuid.uuid4().hex[:12]}"

    act = api_client.post("/license/activate", json={"key": raw_key, "fingerprint": fp, "app_version": "0.5.0"})
    assert act.status_code == 200, act.text
    act_body = act.json()
    lease = act_body["lease"]
    assert act_body["remaining"] == 2
    assert "credentials" in act_body and act_body["credentials"].get("access_key_id")

    p1 = f"proj-p1-{uuid.uuid4().hex[:8]}"
    p2 = f"proj-p2-{uuid.uuid4().hex[:8]}"
    p3 = f"proj-p3-{uuid.uuid4().hex[:8]}"

    # Consume p1 -> remaining 1
    c1 = api_client.post("/license/consume", json={"lease": lease, "project_ref": p1})
    assert c1.status_code == 200, c1.text
    assert c1.json()["remaining"] == 1
    lease = c1.json()["lease"]

    # Re-consume SAME project p1 (idempotent) -> still 1
    c1_dup = api_client.post("/license/consume", json={"lease": lease, "project_ref": p1})
    assert c1_dup.status_code == 200, c1_dup.text
    assert c1_dup.json()["remaining"] == 1
    lease = c1_dup.json()["lease"]

    # Consume p2 -> remaining 0
    c2 = api_client.post("/license/consume", json={"lease": lease, "project_ref": p2})
    assert c2.status_code == 200, c2.text
    assert c2.json()["remaining"] == 0
    lease = c2.json()["lease"]

    # Consume p3 -> 403 quota_exhausted
    c3 = api_client.post("/license/consume", json={"lease": lease, "project_ref": p3})
    assert c3.status_code == 403, c3.text
    assert _error_code(c3) == "quota_exhausted"

    # Refresh still works at 0 remaining
    ref = api_client.post("/license/refresh", json={"lease": lease})
    assert ref.status_code == 200, ref.text
    assert ref.json()["remaining"] == 0

    # Admin usage ledger shows exactly the two charged projects
    usage = api_client.get(f"/admin/keys/{kid}/usage", headers=admin_headers)
    assert usage.status_code == 200, usage.text
    refs = {c["project_ref"] for c in usage.json()["consumptions"]}
    assert refs == {p1, p2}


@pytest.mark.skipif(not STS_CONFIGURED, reason="Requires RUSTFS_STS_ACCESS_KEY (RustFS STS overlay)")
def test_03_extension_restores_quota(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    created = _create_key(api_client, admin_headers, max_analyses=1, max_activations=1)
    kid = created["id"]
    fp = f"fp-ext-{uuid.uuid4().hex[:12]}"

    act = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp})
    assert act.status_code == 200, act.text
    lease = act.json()["lease"]

    assert api_client.post("/license/consume", json={"lease": lease, "project_ref": "ext-p1"}).status_code == 200
    c2 = api_client.post("/license/consume", json={"lease": lease, "project_ref": "ext-p2"})
    assert c2.status_code == 403 and _error_code(c2) == "quota_exhausted"

    # Admin extends by +1 analysis
    ext = api_client.post(f"/admin/keys/{kid}/extend", headers=admin_headers, json={"add_analyses": 1})
    assert ext.status_code == 200, ext.text
    assert ext.json()["max_analyses"] == 2

    # Previously rejected project now succeeds
    c2_ok = api_client.post("/license/consume", json={"lease": lease, "project_ref": "ext-p2"})
    assert c2_ok.status_code == 200, c2_ok.text
    assert c2_ok.json()["remaining"] == 0


@pytest.mark.skipif(not STS_CONFIGURED, reason="Requires RUSTFS_STS_ACCESS_KEY (RustFS STS overlay)")
def test_04_activation_limit_and_admin_reset(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    created = _create_key(api_client, admin_headers, max_analyses=5, max_activations=1)
    kid = created["id"]
    fp1 = f"fp-m1-{uuid.uuid4().hex[:12]}"
    fp2 = f"fp-m2-{uuid.uuid4().hex[:12]}"

    assert api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp1}).status_code == 200

    # 2nd machine fingerprint hits activation_limit
    r2 = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp2})
    assert r2.status_code == 403, r2.text
    assert _error_code(r2) == "activation_limit"

    # Admin resets activations -> slot freed -> fp2 succeeds
    reset = api_client.post(f"/admin/keys/{kid}/reset-activations", headers=admin_headers)
    assert reset.status_code == 200, reset.text
    assert reset.json()["activations"] == 0

    r2_ok = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp2})
    assert r2_ok.status_code == 200, r2_ok.text


@pytest.mark.skipif(not STS_CONFIGURED, reason="Requires RUSTFS_STS_ACCESS_KEY (RustFS STS overlay)")
def test_05_revoked_key_denied(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    created = _create_key(api_client, admin_headers, max_analyses=5, max_activations=1)
    kid = created["id"]
    fp = f"fp-rev-{uuid.uuid4().hex[:12]}"

    act = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp})
    assert act.status_code == 200, act.text
    lease = act.json()["lease"]

    rev = api_client.post(f"/admin/keys/{kid}/revoke", headers=admin_headers)
    assert rev.status_code == 200 and rev.json()["status"] == "revoked"

    r_act = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp})
    assert r_act.status_code == 403 and _error_code(r_act) == "revoked"

    r_ref = api_client.post("/license/refresh", json={"lease": lease})
    assert r_ref.status_code == 403 and _error_code(r_ref) == "revoked"

    r_con = api_client.post("/license/consume", json={"lease": lease, "project_ref": "rev-p1"})
    assert r_con.status_code == 403 and _error_code(r_con) == "revoked"


def test_06_expired_key_denied() -> None:
    """Verify check_usable denies an expired AccessKey with 403 expired."""
    from fastapi import HTTPException

    from app.db.models import AccessKey
    from app.services.license import check_usable

    expired_key = AccessKey(
        key_hash="dummy",
        label="expired-test",
        status="active",
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
        max_analyses=5,
        used_analyses=0,
        max_activations=1,
    )
    with pytest.raises(HTTPException) as exc_info:
        check_usable(expired_key)
    assert exc_info.value.status_code == 403
    assert isinstance(exc_info.value.detail, dict)
    assert exc_info.value.detail.get("code") == "expired"


def test_07_browser_flow_states(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    # Browser activation does not mint STS credentials, so this runs both with and without RustFS.
    fp = f"fp-browser-{uuid.uuid4().hex[:12]}"

    # 1. Unactivated fingerprint -> state: "none"
    s0 = api_client.post("/license/browser/status", json={"fingerprint": fp})
    assert s0.status_code == 200, s0.text
    assert s0.json()["state"] == "none"

    # 2. Activate a 1-analysis key -> state: "valid"
    created = _create_key(api_client, admin_headers, max_analyses=1, max_activations=1)
    act = api_client.post("/license/browser/activate", json={"key": created["key"], "fingerprint": fp})
    assert act.status_code == 200, act.text
    assert act.json()["state"] == "valid"
    assert act.json()["remaining"] == 1

    # 3. Exhaust via signed lease (using shared LICENSE_SIGNING_KEY) -> state: "exhausted"
    lease = _mint_lease(created["id"], fp, remaining=1)
    con = api_client.post("/license/consume", json={"lease": lease, "project_ref": f"br-{uuid.uuid4().hex[:8]}"})
    assert con.status_code == 200, con.text
    assert con.json()["remaining"] == 0

    s_ex = api_client.post("/license/browser/status", json={"fingerprint": fp})
    assert s_ex.status_code == 200, s_ex.text
    assert s_ex.json()["state"] == "exhausted"
    assert s_ex.json()["remaining"] == 0


def test_08_garbage_key_returns_invalid_key(api_client: httpx.Client) -> None:
    fp = f"fp-garb-{uuid.uuid4().hex[:12]}"
    resp = api_client.post("/license/browser/activate", json={"key": "ORK-00000-00000-00000-00000", "fingerprint": fp})
    assert resp.status_code == 403, resp.text
    assert _error_code(resp) == "invalid_key"


def test_09_forged_and_tampered_lease_rejected(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    # Completely malformed lease
    r1 = api_client.post("/license/refresh", json={"lease": "not-a-valid-lease"})
    assert r1.status_code == 403, r1.text
    assert _error_code(r1) == "invalid_lease"

    # Validly signed lease with tampered payload (signature mismatch)
    created = _create_key(api_client, admin_headers, max_analyses=2, max_activations=1)
    fp = f"fp-tamp-{uuid.uuid4().hex[:12]}"
    valid_lease = _mint_lease(created["id"], fp, remaining=2)
    body_b64, sig_b64 = valid_lease.split(".", 1)
    tampered_payload = json.dumps({"kid": created["id"], "fp": fp, "remaining": 999}, separators=(",", ":")).encode()
    tampered_b64 = base64.urlsafe_b64encode(tampered_payload).rstrip(b"=").decode()
    tampered_lease = f"{tampered_b64}.{sig_b64}"

    r2 = api_client.post("/license/consume", json={"lease": tampered_lease, "project_ref": "tamper-p1"})
    assert r2.status_code == 403, r2.text
    assert _error_code(r2) == "invalid_lease"


def test_10_consume_for_unactivated_machine_denied(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    created = _create_key(api_client, admin_headers, max_analyses=2, max_activations=1)
    unactivated_fp = f"fp-unact-{uuid.uuid4().hex[:12]}"
    # Even a validly signed lease cannot bypass machine activation
    lease = _mint_lease(created["id"], unactivated_fp, remaining=2)
    resp = api_client.post("/license/consume", json={"lease": lease, "project_ref": "unact-p1"})
    assert resp.status_code == 403, resp.text
    assert _error_code(resp) == "not_activated"


@pytest.mark.skipif(STS_CONFIGURED, reason="Runs only when RustFS STS is NOT configured")
def test_11_activate_without_sts_returns_503_and_pins_burned_slot(
    api_client: httpx.Client,
    admin_headers: dict[str, str],
) -> None:
    """Pin known behavior: /license/activate commits Activation before STS check, burning the slot on 503."""
    created = _create_key(api_client, admin_headers, max_analyses=2, max_activations=1)
    kid = created["id"]
    fp = f"fp-nosts-{uuid.uuid4().hex[:12]}"

    resp = api_client.post("/license/activate", json={"key": created["key"], "fingerprint": fp})
    assert resp.status_code == 503, resp.text
    assert _error_code(resp) == "storage_unconfigured"

    # Known bug pin: activation row was committed before mint_bucket_credentials() raised 503.
    # When fixed (roll back Activation or pre-check STS), update this assertion to `activations == 0`.
    usage = api_client.get(f"/admin/keys/{kid}/usage", headers=admin_headers)
    assert usage.status_code == 200, usage.text
    assert usage.json()["activations"] == 1


def test_12_signing_key_must_be_exactly_64_hex(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin that a 65-char LICENSE_SIGNING_KEY raises ValueError in sign_token."""
    monkeypatch.setattr(settings, "license_signing_key", "a" * 65)
    with pytest.raises(ValueError):
        sign_token({"kid": 1, "fp": "test-fp"})


@pytest.mark.skipif(not LICENSE_ENFORCE, reason="Requires E2E_LICENSE_ENFORCE=1")
def test_13_license_enforce_blocks_start_without_license(
    api_client: httpx.Client,
    project_factory,
) -> None:
    proj = project_factory(analysis_mode="somatic_paired")
    pid = proj["id"]
    for fname in ("L1T_R1.fastq.gz", "L1T_R2.fastq.gz", "L1N_R1.fastq.gz", "L1N_R2.fastq.gz"):
        assert upload_chunked(api_client, pid, fname, make_fastq_gz(fname))["response"].status_code == 200
    assert (
        api_client.post(
            f"/projects/{pid}/uploads/sheet/samplesheet",
            files={"file": ("samplesheet.tsv", b"tumor_id\tnormal_id\nL1T\tL1N\n", "text/tab-separated-values")},
        ).status_code
        == 200
    )
    start = api_client.post(f"/projects/{pid}/start", json={"mode": "fresh"})
    assert start.status_code in (402, 403), start.text
    assert _error_code(start) == "license_required"
