"""Authenticated downloads and variant CSV preview endpoints."""
from __future__ import annotations

import csv
import os
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep
from app.services.storage import safe_project_file

router = APIRouter(prefix="/projects/{pid}", tags=["downloads"])


@router.get("/files/{file_path:path}")
def download_project_file(
    pid: int,
    file_path: str,
    principal: CurrentUserDep,
    db: DbDep,
    inline: Annotated[int, Query()] = 0,
) -> FileResponse:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, file_path)
    if target is None:
        raise HTTPException(status_code=404, detail="File not found")
    if target.name == "pipeline.log" and not principal.is_admin:
        raise HTTPException(status_code=403, detail="Administrator role required for pipeline.log")
    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=str(target),
        filename=target.name,
        content_disposition_type=disposition,
    )


@router.get("/csv/{file_path:path}")
def preview_variant_csv(
    pid: int,
    file_path: str,
    principal: CurrentUserDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, object]:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, file_path)
    if target is None or not target.name.lower().endswith(".csv"):
        raise HTTPException(status_code=404, detail="CSV file not found")
    with open(target, newline="", encoding="utf-8", errors="replace") as fh:
        rd = csv.DictReader(fh)
        cols = rd.fieldnames or []
        rows = []
        for idx, row in enumerate(rd):
            if idx >= limit:
                break
            rows.append(row)
    return {"filename": target.name, "columns": cols, "rows": rows, "truncated": len(rows) >= limit}


@router.get("/log-tail")
def get_own_log_tail(
    pid: int,
    principal: CurrentUserDep,
    db: DbDep,
    lines: Annotated[int, Query(ge=10, le=500)] = 100,
) -> dict[str, object]:
    proj = get_owned_project(db, principal, pid)
    lp = os.path.join(proj.directory, "pipeline.log")
    if not os.path.exists(lp):
        return {"lines": []}
    with open(lp, encoding="utf-8", errors="replace") as fh:
        all_lines = fh.readlines()
    return {"lines": [ln.rstrip("\n") for ln in all_lines[-lines:]]}
