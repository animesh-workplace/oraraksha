"""Administrator endpoints (user management and pipeline log inspection)."""
from __future__ import annotations

import os
import shutil

from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.auth.deps import AdminUserDep, DbDep, _extract_token
from app.auth.security import decode_access_token
from app.config import settings
from app.db.models import AccessKey, Activation, AnalysisConsumption, Project, User
from app.services import license as lic
from app.services.storage import BUSY_STATES, sanitize_filename

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users")
def list_users(admin: AdminUserDep, db: DbDep) -> list[dict[str, object]]:
    users = db.execute(select(User).order_by(User.created_at)).scalars().all()
    out: list[dict[str, object]] = []
    for u in users:
        projs = db.execute(select(Project).where(Project.user_id == u.id)).scalars().all()
        out.append(
            {
                "id": u.id,
                "username": u.username,
                "role": u.role,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat(),
                "project_count": len(projs),
                "active_jobs": sum(1 for p in projs if p.status in BUSY_STATES),
            }
        )
    return out


@router.post("/users/{uid}/toggle-active")
def toggle_user_active(uid: int, admin: AdminUserDep, db: DbDep) -> dict[str, object]:
    user = db.get(User, uid)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = not user.is_active
    db.commit()
    return {"id": user.id, "is_active": user.is_active}


@router.delete("/users/{uid}")
def delete_user(uid: int, admin: AdminUserDep, db: DbDep) -> dict[str, str]:
    user = db.get(User, uid)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    projs = db.execute(select(Project).where(Project.user_id == uid)).scalars().all()
    if any(p.status in BUSY_STATES for p in projs):
        raise HTTPException(status_code=409, detail="Stop active jobs before deleting user")
    user_dir = settings.resolved_projects_dir() / (sanitize_filename(user.username) or "user")
    shutil.rmtree(user_dir, ignore_errors=True)
    db.delete(user)
    db.commit()
    return {"status": "deleted"}


@router.get("/logs")
def list_logs(admin: AdminUserDep, db: DbDep) -> list[dict[str, object]]:
    projs = db.execute(select(Project).order_by(Project.created_at.desc())).scalars().all()
    out: list[dict[str, object]] = []
    for p in projs:
        lp = os.path.join(p.directory or "", "pipeline.log")
        if p.directory and os.path.exists(lp):
            owner = db.get(User, p.user_id)
            out.append(
                {
                    "project_id": p.id,
                    "project_name": p.name,
                    "username": owner.username if owner else "?",
                    "analysis_mode": p.analysis_mode,
                    "status": p.status,
                    "created_at": p.created_at.isoformat(),
                    "size_kb": round(os.path.getsize(lp) / 1024.0, 1),
                }
            )
    return out


@router.get("/projects/{pid}/log")
def get_project_log(
    pid: int,
    admin: AdminUserDep,
    db: DbDep,
    download: int = Query(default=0),
) -> Response:
    proj = db.get(Project, pid)
    if not proj or not proj.directory:
        raise HTTPException(status_code=404, detail="Project not found")
    lp = os.path.join(proj.directory, "pipeline.log")
    if not os.path.exists(lp):
        raise HTTPException(status_code=404, detail="Log not found")
    if download:
        return FileResponse(lp, media_type="text/plain", filename=f"project_{pid}_pipeline.log")
    size = os.path.getsize(lp)
    with open(lp, "rb") as fh:
        if size > 2 * 1024 * 1024:
            fh.seek(size - 2 * 1024 * 1024)
        data = fh.read()
    return Response(content=data, media_type="text/plain; charset=utf-8")


# ---------------- Access keys (desktop licensing) ----------------
def _require_key_admin(principal: AdminUserDep, request: Request) -> AdminUserDep:
    """Require the configured admin login even when standalone skips ordinary app auth."""
    if settings.auth_disabled:
        token = _extract_token(request)
        if not token:
            raise HTTPException(status_code=403, detail="Sign in with the administrator account to manage access keys.")
        try:
            payload = decode_access_token(token)
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=401, detail="Invalid or expired administrator session.") from exc
        if payload.get("sub") != "env-admin" or payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Administrator access required.")
    return principal


KeyAdminDep = Annotated[AdminUserDep, Depends(_require_key_admin)]


class KeyCreateIn(BaseModel):
    label: str = Field(default="", max_length=200)
    days: int | None = Field(default=None, ge=1, le=3650)
    max_analyses: int | None = Field(default=None, ge=1)
    max_activations: int = Field(default=1, ge=1, le=100)


class KeyExtendIn(BaseModel):
    add_days: int | None = Field(default=None, ge=1, le=3650)
    add_analyses: int | None = Field(default=None, ge=1)


def _key_dict(k: AccessKey) -> dict[str, object]:
    return {
        "id": k.id,
        "label": k.label,
        "status": k.status,
        "expires_at": lic.as_utc(k.expires_at).isoformat() if k.expires_at else None,
        "max_analyses": k.max_analyses,
        "used_analyses": k.used_analyses,
        "max_activations": k.max_activations,
        "activations": len(k.activations),
        "created_at": lic.as_utc(k.created_at).isoformat(),
    }


def _get_key(db, kid: int) -> AccessKey:
    k = db.get(AccessKey, kid)
    if k is None:
        raise HTTPException(status_code=404, detail="Key not found")
    return k


@router.get("/keys")
def list_keys(admin: KeyAdminDep, db: DbDep) -> list[dict[str, object]]:
    keys = db.execute(select(AccessKey).order_by(AccessKey.created_at.desc())).scalars().all()
    return [_key_dict(k) for k in keys]


@router.post("/keys", status_code=201)
def create_key(body: KeyCreateIn, admin: KeyAdminDep, db: DbDep) -> dict[str, object]:
    raw = lic.generate_key()
    k = AccessKey(
        key_hash=lic.hash_key(raw),
        label=body.label,
        expires_at=(lic.now() + timedelta(days=body.days)) if body.days else None,
        max_analyses=body.max_analyses,
        max_activations=body.max_activations,
    )
    db.add(k)
    db.commit()
    db.refresh(k)
    return {**_key_dict(k), "key": raw}  # plaintext shown exactly once


@router.post("/keys/{kid}/revoke")
def revoke_key(kid: int, admin: KeyAdminDep, db: DbDep) -> dict[str, object]:
    k = _get_key(db, kid)
    k.status = "revoked"
    db.commit()
    return _key_dict(k)


@router.post("/keys/{kid}/extend")
def extend_key(kid: int, body: KeyExtendIn, admin: KeyAdminDep, db: DbDep) -> dict[str, object]:
    k = _get_key(db, kid)
    if body.add_days:
        base = lic.as_utc(k.expires_at) if k.expires_at else lic.now()
        base = max(base, lic.now())
        k.expires_at = base + timedelta(days=body.add_days)
    if body.add_analyses and k.max_analyses is not None:
        k.max_analyses += body.add_analyses
    db.commit()
    return _key_dict(k)


@router.post("/keys/{kid}/reset-activations")
def reset_activations(kid: int, admin: KeyAdminDep, db: DbDep) -> dict[str, object]:
    k = _get_key(db, kid)
    for a in list(k.activations):
        db.delete(a)
    db.commit()
    db.refresh(k)
    return _key_dict(k)


@router.get("/keys/{kid}/usage")
def key_usage(kid: int, admin: KeyAdminDep, db: DbDep) -> dict[str, object]:
    k = _get_key(db, kid)
    cons = db.execute(
        select(AnalysisConsumption).where(AnalysisConsumption.key_id == kid).order_by(AnalysisConsumption.consumed_at.desc())
    ).scalars().all()
    return {
        **_key_dict(k),
        "machines": [
            {"fingerprint": a.machine_fingerprint[:12] + "…", "first_seen": lic.as_utc(a.first_seen).isoformat(), "last_seen": lic.as_utc(a.last_seen).isoformat()}
            for a in k.activations
        ],
        "consumptions": [{"project_ref": c.project_ref, "consumed_at": lic.as_utc(c.consumed_at).isoformat()} for c in cons],
    }
