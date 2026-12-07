"""Administrator endpoints (user management and pipeline log inspection)."""
from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.auth.deps import AdminUserDep, DbDep
from app.config import settings
from app.db.models import Project, User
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
