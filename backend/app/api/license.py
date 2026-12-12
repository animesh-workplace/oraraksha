"""Public license endpoints used by the desktop app."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.auth.deps import DbDep
from app.services import license as lic

router = APIRouter(prefix="/license", tags=["license"])


class ActivateIn(BaseModel):
    key: str = Field(min_length=4, max_length=100)
    fingerprint: str = Field(min_length=8, max_length=128)
    app_version: str = ""


class LeaseIn(BaseModel):
    lease: str


class ConsumeIn(LeaseIn):
    project_ref: str = Field(min_length=1, max_length=200)


def _state(key, fingerprint: str) -> dict[str, Any]:
    lease, lease_exp = lic.issue_lease(key, fingerprint)
    return {
        "lease": lease,
        "lease_expires_at": lease_exp.isoformat(),
        "remaining": lic.remaining(key),
        "expires_at": lic.as_utc(key.expires_at).isoformat() if key.expires_at else None,
        "label": key.label,
    }


@router.get("/public-key")
def public_key() -> dict[str, str]:
    return {"algorithm": "ed25519", "public_key": lic.public_key_b64()}


@router.post("/activate")
def activate(body: ActivateIn, db: DbDep) -> dict[str, Any]:
    key = lic.activate(db, body.key, body.fingerprint)
    out = _state(key, body.fingerprint)
    out["credentials"] = lic.mint_bucket_credentials()
    return out


@router.post("/refresh")
def refresh(body: LeaseIn, db: DbDep) -> dict[str, Any]:
    key, payload = lic.key_from_lease(db, body.lease)
    lic.check_usable(key)
    db.commit()
    out = _state(key, payload["fp"])
    out["credentials"] = lic.mint_bucket_credentials()
    return out


@router.post("/consume")
def consume(body: ConsumeIn, db: DbDep) -> dict[str, Any]:
    key, payload = lic.key_from_lease(db, body.lease)
    lic.consume(db, key, body.project_ref)
    out = _state(key, payload["fp"])
    out["receipt"] = lic.sign_token(
        {"kid": key.id, "project_ref": body.project_ref, "remaining": lic.remaining(key)}
    )
    return out
