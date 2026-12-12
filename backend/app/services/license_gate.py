"""Desktop analysis gate: consume one analysis from the license server before a run starts.

The desktop shell writes ``license.json`` (lease, server URL, public key) into the data dir.
Server-authoritative when online. When the server is unreachable, an unexpired, correctly signed
lease with remaining quota allows work (offline grace); those consumptions are queued and
reported at the next successful call (idempotent per project_ref on the server).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

from app.config import settings


def _deny(code: str, message: str, status: int = 403) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _path() -> Path:
    return Path(settings.license_file or Path(settings.data_dir) / ".tmp" / "license.json")


def _load() -> dict[str, Any]:
    try:
        return json.loads(_path().read_text())
    except (OSError, ValueError):
        raise _deny("license_required", "No active access key. Open OraRaksha and enter your access key.") from None


def _save(d: dict[str, Any]) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp2")
    tmp.write_text(json.dumps(d))
    os.replace(tmp, p)


def _verify_offline(d: dict[str, Any]) -> dict[str, Any]:
    """Verify signature + expiry locally (Ed25519). Returns the lease payload."""
    import base64

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    def dec(s: str) -> bytes:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

    try:
        body, sig = d["lease"].split(".", 1)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(d["public_key"])).verify(dec(sig), body.encode())
        payload = json.loads(dec(body))
    except (KeyError, ValueError, InvalidSignature):
        raise _deny("invalid_lease", "License lease is invalid. Re-enter your access key.") from None
    if payload["exp"] <= time.time():
        raise _deny("lease_expired", "License lease expired. Connect to the internet to renew it.")
    return payload


def enforce(project_ref: str) -> None:
    """Raise 403 unless this analysis may start; consumes one unit of quota."""
    if not settings.license_enforce:
        return
    d = _load()
    pending: list[str] = d.get("pending", [])
    refs = [*pending, project_ref] if project_ref not in pending else pending
    try:
        last: dict[str, Any] | None = None
        for ref in refs:
            r = httpx.post(
                f"{d['server']}/license/consume",
                json={"lease": d["lease"], "project_ref": ref},
                timeout=settings.license_gate_timeout,
            )
            if r.status_code == 200:
                last = r.json()
                d["lease"] = last["lease"]
                d["remaining"] = last.get("remaining")
                continue
            detail = (r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None) or {}
            if isinstance(detail, dict) and detail.get("code"):
                raise _deny(detail["code"], detail.get("message", "License check failed."))
            raise _deny("license_error", f"License server error ({r.status_code}).", 503)
        d["pending"] = []
        _save(d)
        return
    except (httpx.TransportError, httpx.TimeoutException):
        pass  # offline grace below

    payload = _verify_offline(d)
    remaining = d.get("remaining")
    if remaining is not None and remaining - len(pending) - (0 if project_ref in pending else 1) < 0:
        raise _deny("quota_exhausted", "No analyses remaining (offline).")
    if project_ref not in pending:
        pending.append(project_ref)
    d["pending"] = pending
    _save(d)
    _ = payload
