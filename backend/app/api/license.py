"""Public license endpoints used by the desktop app."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import DbDep
from app.db.models import AccessKey, Activation
from app.services import license as lic

router = APIRouter(prefix="/license", tags=["license"])


class ActivateIn(BaseModel):
    key: str = Field(min_length=4, max_length=100)
    fingerprint: str = Field(min_length=8, max_length=128)
    app_version: str = ""


class BrowserActivateIn(BaseModel):
    key: str = Field(min_length=4, max_length=100)
    fingerprint: str = Field(min_length=8, max_length=128)


class BrowserStatusIn(BaseModel):
    fingerprint: str = Field(min_length=8, max_length=128)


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


def _browser_state(key: AccessKey | None) -> dict[str, Any]:
    if key is None:
        return {
            "state": "none",
            "remaining": None,
            "expires_at": None,
            "label": "",
            "message": "No access key activated.",
        }

    try:
        lic.check_usable(key)
        remaining = lic.remaining(key)
        if remaining == 0:
            state, message = "exhausted", "No analyses remaining."
        else:
            state, message = "valid", "Access key activated."
    except HTTPException as error:
        detail = error.detail
        message = detail.get("message", "Access key is invalid.") if isinstance(detail, dict) else str(detail)
        state, remaining = "invalid", lic.remaining(key)

    expires_at = lic.as_utc(key.expires_at)
    return {
        "state": state,
        "remaining": remaining,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "label": key.label,
        "message": message,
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


@router.post("/browser/activate")
def activate_in_browser(body: BrowserActivateIn, db: DbDep) -> dict[str, Any]:
    """Activate for browser-based development without returning lease or bucket credentials."""
    key = lic.activate(db, body.key, body.fingerprint)
    return _browser_state(key)


@router.post("/browser/status")
def browser_status(body: BrowserStatusIn, db: DbDep) -> dict[str, Any]:
    activation = db.execute(
        select(Activation)
        .where(Activation.machine_fingerprint == body.fingerprint)
        .order_by(Activation.last_seen.desc())
        .limit(1)
    ).scalar_one_or_none()
    key = db.get(AccessKey, activation.key_id) if activation else None
    return _browser_state(key)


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
