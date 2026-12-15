"""Resumable chunked file upload endpoints (25 MB chunks -> sshfs/rclone or local storage)."""
from __future__ import annotations

import hashlib
import math
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Header, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep
from app.config import settings
from app.db.models import Project, UploadSession
from app.schemas.upload import (
    UploadChunkResponse,
    UploadCompleteResponse,
    UploadInitRequest,
    UploadInitResponse,
)
from app.services.storage import (
    BUSY_STATES,
    is_allowed_upload,
    samplesheet_status,
    sanitize_filename,
    validate_and_normalize_tsv,
)

router = APIRouter(prefix="/projects/{pid}/uploads", tags=["uploads"])


class PairRow(BaseModel):
    col1: str
    col2: str


class SheetJsonPayload(BaseModel):
    kind: str
    rows: list[PairRow]


def cleanup_stale_uploads(db: Session, ttl_hours: int | None = None) -> int:
    """Abort expired upload sessions and delete orphaned .part files."""
    hours = settings.upload_session_ttl_hours if ttl_hours is None else ttl_hours
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    stale = (
        db.execute(
            select(UploadSession).where(
                UploadSession.status == "active",
                UploadSession.created_at < cutoff,
            )
        )
        .scalars()
        .all()
    )
    if not stale:
        return 0
    for sess in stale:
        proj = db.get(Project, sess.project_id)
        if proj and proj.directory:
            part = Path(proj.directory) / ".uploading" / f"{sess.id}.part"
            part.unlink(missing_ok=True)
        sess.status = "aborted"
    db.commit()
    return len(stale)


@router.post("/init", response_model=UploadInitResponse, status_code=status.HTTP_201_CREATED)
def init_upload(
    pid: int,
    payload: UploadInitRequest,
    principal: CurrentUserDep,
    db: DbDep,
) -> UploadInitResponse:
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Uploads disabled while analysis is active")

    cleanup_stale_uploads(db)
    active_count = db.execute(
        select(func.count())
        .select_from(UploadSession)
        .where(UploadSession.project_id == proj.id, UploadSession.status == "active")
    ).scalar_one()
    if active_count >= settings.max_active_uploads_per_project:
        raise HTTPException(status_code=429, detail="Too many active upload sessions for this project")

    fn = sanitize_filename(payload.filename)
    if not fn or not is_allowed_upload(fn):
        raise HTTPException(status_code=400, detail=f"File type not allowed: {payload.filename}")
    if payload.total_size > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File exceeds 50 GB maximum limit")

    chunk_size = settings.upload_chunk_size
    total_chunks = max(1, math.ceil(payload.total_size / chunk_size)) if payload.total_size > 0 else 1
    upload_id = uuid.uuid4().hex
    staging_dir = Path(proj.directory) / ".uploading"
    staging_dir.mkdir(parents=True, exist_ok=True)
    part_path = staging_dir / f"{upload_id}.part"
    part_path.write_bytes(b"")

    sess = UploadSession(
        id=upload_id,
        project_id=proj.id,
        filename=fn,
        total_size=payload.total_size,
        chunk_size=chunk_size,
        received_chunks=[],
        status="active",
    )
    db.add(sess)
    db.commit()
    return UploadInitResponse(
        upload_id=upload_id,
        filename=fn,
        chunk_size=chunk_size,
        total_chunks=total_chunks,
        received_chunks=[],
    )


@router.patch("/{upload_id}", response_model=UploadChunkResponse)
async def upload_chunk(
    pid: int,
    upload_id: str,
    request: Request,
    principal: CurrentUserDep,
    db: DbDep,
    chunk_index: Annotated[int, Query(ge=0)],
    x_chunk_sha256: Annotated[str | None, Header(alias="X-Chunk-SHA256")] = None,
) -> UploadChunkResponse:
    proj = get_owned_project(db, principal, pid)
    sess = (
        db.execute(
            select(UploadSession)
            .where(UploadSession.id == upload_id, UploadSession.project_id == proj.id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if sess is None or sess.status != "active":
        raise HTTPException(status_code=404, detail="Upload session not found")

    body = await request.body()
    if len(body) > sess.chunk_size + 1024:
        raise HTTPException(status_code=413, detail="Chunk exceeds configured chunk_size")
    if x_chunk_sha256 is not None:
        digest = hashlib.sha256(body).hexdigest()
        if digest != x_chunk_sha256.strip().lower():
            raise HTTPException(status_code=400, detail="Chunk checksum mismatch")

    part_path = Path(proj.directory) / ".uploading" / f"{upload_id}.part"
    part_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "r+b" if part_path.exists() else "wb"
    with open(part_path, mode) as fh:
        fh.seek(chunk_index * sess.chunk_size)
        fh.write(body)

    chunks = set(sess.received_chunks or [])
    chunks.add(chunk_index)
    sess.received_chunks = sorted(chunks)
    db.commit()
    return UploadChunkResponse(
        upload_id=upload_id,
        chunk_index=chunk_index,
        received_chunks=sess.received_chunks,
    )


@router.post("/{upload_id}/complete", response_model=UploadCompleteResponse)
def complete_upload(
    pid: int,
    upload_id: str,
    principal: CurrentUserDep,
    db: DbDep,
    kind: Annotated[str, Query()] = "auto",
) -> UploadCompleteResponse:
    proj = get_owned_project(db, principal, pid)
    sess = db.get(UploadSession, upload_id)
    if sess is None or sess.project_id != proj.id or sess.status != "active":
        raise HTTPException(status_code=404, detail="Upload session not found")

    part_path = Path(proj.directory) / ".uploading" / f"{upload_id}.part"
    if not part_path.exists():
        raise HTTPException(status_code=404, detail="Uploaded partial file missing")

    actual_size = part_path.stat().st_size
    if actual_size != sess.total_size:
        raise HTTPException(
            status_code=400,
            detail=f"Upload incomplete: expected {sess.total_size} bytes, got {actual_size}",
        )

    target_name = sess.filename
    if kind == "samplesheet":
        target_name = "samplesheet.tsv"
    elif kind == "patients":
        target_name = "patients.tsv"

    if target_name in ("samplesheet.tsv", "patients.tsv"):
        raw_text = part_path.read_text(encoding="utf-8", errors="replace")
        tsv_kind = "samplesheet" if target_name == "samplesheet.tsv" else "patients"
        normalized, err = validate_and_normalize_tsv(tsv_kind, raw_text)
        if err or normalized is None:
            part_path.unlink(missing_ok=True)
            sess.status = "aborted"
            db.commit()
            raise HTTPException(status_code=400, detail=f"Improper {tsv_kind}: {err}")
        (Path(proj.directory) / target_name).write_text(normalized, encoding="utf-8")
        part_path.unlink(missing_ok=True)
    else:
        dest = Path(proj.directory) / target_name
        os.replace(part_path, dest)
        if target_name.lower().endswith(".bed"):
            proj.bed_file = target_name

    sess.status = "completed"
    db.commit()

    ss_state, ss_msg = samplesheet_status(proj.analysis_mode, proj.directory)
    return UploadCompleteResponse(
        upload_id=upload_id,
        filename=target_name,
        size_bytes=actual_size,
        samplesheet_state=ss_state,
        samplesheet_message=ss_msg,
    )


@router.post("/sheet/{kind}")
async def upload_tsv_direct(
    pid: int,
    kind: str,
    file: Annotated[UploadFile, File()],
    principal: CurrentUserDep,
    db: DbDep,
) -> dict[str, object]:
    if kind not in ("samplesheet", "patients"):
        raise HTTPException(status_code=400, detail="Sheet kind must be 'samplesheet' or 'patients'")
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Uploads disabled while analysis is active")

    raw = (await file.read()).decode("utf-8", errors="replace")
    normalized, err = validate_and_normalize_tsv(kind, raw)
    if err or normalized is None:
        raise HTTPException(status_code=400, detail=f"Improper {kind}: {err}")
    dest_name = "samplesheet.tsv" if kind == "samplesheet" else "patients.tsv"
    Path(proj.directory).mkdir(parents=True, exist_ok=True)
    (Path(proj.directory) / dest_name).write_text(normalized, encoding="utf-8")
    ss_state, ss_msg = samplesheet_status(proj.analysis_mode, proj.directory)
    return {"filename": dest_name, "samplesheet_state": ss_state, "samplesheet_message": ss_msg}


@router.post("/sheets-json")
def save_tsv_from_pairs(
    pid: int,
    payload: SheetJsonPayload,
    principal: CurrentUserDep,
    db: DbDep,
) -> dict[str, object]:
    if payload.kind not in ("samplesheet", "patients"):
        raise HTTPException(status_code=400, detail="Sheet kind must be 'samplesheet' or 'patients'")
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Edits disabled while analysis is active")

    header = "tumor_id\tnormal_id" if payload.kind == "samplesheet" else "sample_id\tpatient_name"
    lines = [header] + [f"{r.col1.strip()}\t{r.col2.strip()}" for r in payload.rows if r.col1.strip() and r.col2.strip()]
    normalized, err = validate_and_normalize_tsv(payload.kind, "\n".join(lines) + "\n")
    if err or normalized is None:
        raise HTTPException(status_code=400, detail=f"Improper {payload.kind}: {err}")

    dest_name = "samplesheet.tsv" if payload.kind == "samplesheet" else "patients.tsv"
    Path(proj.directory).mkdir(parents=True, exist_ok=True)
    (Path(proj.directory) / dest_name).write_text(normalized, encoding="utf-8")
    ss_state, ss_msg = samplesheet_status(proj.analysis_mode, proj.directory)
    return {"filename": dest_name, "samplesheet_state": ss_state, "samplesheet_message": ss_msg}


@router.delete("/staged/{filename}")
def delete_staged_file(
    pid: int,
    filename: str,
    principal: CurrentUserDep,
    db: DbDep,
) -> dict[str, object]:
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Cannot delete files while analysis is active")
    clean = sanitize_filename(filename)
    if not clean:
        raise HTTPException(status_code=400, detail="Invalid filename")
    target = Path(proj.directory) / clean
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    target.unlink()
    if proj.bed_file == clean:
        proj.bed_file = None
        db.commit()
    ss_state, ss_msg = samplesheet_status(proj.analysis_mode, proj.directory)
    return {"deleted": clean, "samplesheet_state": ss_state, "samplesheet_message": ss_msg}
