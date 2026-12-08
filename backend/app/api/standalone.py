"""Standalone workflow verification, template download, live DAG state, and per-stage logs."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep
from app.db.models import JobEvent, JobRun
from app.services.standalone import (
    compute_project_stats,
    compute_workflow_state,
    sample_sheet_template,
    verify_and_stage_inputs,
)

router = APIRouter(tags=["standalone"])


@router.get("/templates/samplesheet", response_class=PlainTextResponse)
def download_samplesheet_template(mode: str = Query("somatic_paired")) -> PlainTextResponse:
    return PlainTextResponse(
        content=sample_sheet_template(mode),
        headers={"Content-Disposition": f'attachment; filename="samplesheet_{mode}.tsv"'},
    )


@router.post("/projects/{pid}/verify")
async def verify_project_inputs(
    pid: int,
    principal: CurrentUserDep,
    db: DbDep,
    analysis_mode: str = Form(...),
    samplesheet: UploadFile = File(...),
    bed_file: UploadFile | None = File(None),
) -> dict:
    proj = get_owned_project(db, principal, pid)
    sheet_bytes = await samplesheet.read()
    sheet_text = sheet_bytes.decode("utf-8", errors="replace")
    bed_bytes = await bed_file.read() if bed_file is not None else None
    bed_name = bed_file.filename if bed_file is not None else None

    result = verify_and_stage_inputs(
        project_dir=proj.directory,
        analysis_mode=analysis_mode,
        sheet_text=sheet_text,
        bed_bytes=bed_bytes,
        bed_filename=bed_name,
    )
    if result["ok"]:
        proj.analysis_mode = analysis_mode
        if bed_bytes:
            proj.bed_file = "target.bed"
        db.commit()
    return result


@router.get("/projects/{pid}/workflow-state")
def get_workflow_state(pid: int, principal: CurrentUserDep, db: DbDep) -> dict:
    proj = get_owned_project(db, principal, pid)
    latest_run = (
        db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc()))
        .scalars()
        .first()
    )
    events: list[JobEvent] = []
    if latest_run is not None:
        events = list(
            db.execute(
                select(JobEvent).where(JobEvent.job_run_id == latest_run.id).order_by(JobEvent.id.asc())
            )
            .scalars()
            .all()
        )
    return compute_workflow_state(
        project_dir=proj.directory,
        analysis_mode=proj.analysis_mode,
        project_status=proj.status,
        retention_policy=proj.retention_policy,
        events=events,
    )


@router.get("/projects/{pid}/stats")
def get_project_stats(pid: int, principal: CurrentUserDep, db: DbDep) -> dict:
    proj = get_owned_project(db, principal, pid)
    latest_run = (
        db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc()))
        .scalars()
        .first()
    )
    events: list[JobEvent] = []
    if latest_run is not None:
        events = list(
            db.execute(
                select(JobEvent).where(JobEvent.job_run_id == latest_run.id).order_by(JobEvent.id.asc())
            )
            .scalars()
            .all()
        )
    wf_state = compute_workflow_state(
        project_dir=proj.directory,
        analysis_mode=proj.analysis_mode,
        project_status=proj.status,
        retention_policy=proj.retention_policy,
        events=events,
    )
    return compute_project_stats(proj.directory, wf_state)


@router.get("/projects/{pid}/logs/{stage}")
def get_stage_log(
    pid: int,
    stage: str,
    principal: CurrentUserDep,
    db: DbDep,
    tail: int = Query(400, ge=20, le=5000),
) -> dict:
    proj = get_owned_project(db, principal, pid)
    safe_stage = "".join(c for c in stage if c.isalnum() or c in ("_", "-"))
    if not safe_stage:
        raise HTTPException(status_code=400, detail="Invalid stage name")
    pdir = Path(proj.directory)
    log_path = pdir / "pipeline.log" if safe_stage == "all" else pdir / "logs" / f"{safe_stage}.log"
    if not log_path.is_file():
        return {"stage": safe_stage, "lines": [], "total_lines": 0}
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    return {"stage": safe_stage, "lines": lines[-tail:], "total_lines": len(lines)}
