"""Job start/stop/resume endpoints and SSE live progress stream."""
from __future__ import annotations

import shutil
from collections.abc import AsyncIterable
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep, authenticate_websocket
from app.config import settings
from app.db.models import JobRun, Project
from app.schemas.job import JobEventOut, JobRunSummary, StartJobRequest
from app.services.events import event_bus
from app.services.license_gate import enforce as enforce_license
from app.services.runner import enqueue_project_pipeline, request_stop_project
from app.services.standalone import compute_workflow_state, load_run_chain_events
from app.services.storage import BUSY_STATES, project_has_fastqs, samplesheet_status

router = APIRouter(prefix="/projects/{pid}", tags=["jobs"])


def _check_disk_space_for_start(project_dir: str) -> None:
    min_gb = settings.min_free_gb_to_start
    if min_gb <= 0:
        return
    probe = Path(project_dir)
    if not probe.exists():
        probe = settings.resolved_projects_dir()
    probe.mkdir(parents=True, exist_ok=True)
    free_gb = shutil.disk_usage(probe).free / (1024**3)
    if free_gb < min_gb:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient disk space: {free_gb:.1f} GB free, at least {min_gb} GB required.",
        )


@router.post("/start", response_model=JobRunSummary)
def start_project(
    pid: int,
    payload: StartJobRequest,
    principal: CurrentUserDep,
    db: DbDep,
) -> JobRunSummary:
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Analysis is already running or queued")
    if not project_has_fastqs(proj.directory):
        raise HTTPException(status_code=400, detail="Please upload FASTQ files before starting")
    if proj.analysis_mode == "somatic_paired":
        st, msg = samplesheet_status(proj.analysis_mode, proj.directory)
        if st != "ok":
            raise HTTPException(status_code=400, detail=msg)
    _check_disk_space_for_start(proj.directory)

    prev_status = proj.status
    prev_stage = proj.current_stage
    prev_progress = proj.progress_pct
    prev_retention = proj.retention_policy
    prev_error = proj.error_message

    # Atomic conditional state transition closes concurrent /start TOCTOU race
    new_vals: dict[str, object] = {
        "status": "queued",
        "current_stage": "queued",
        "retention_policy": payload.retention_policy,
        "error_message": None,
    }
    if payload.mode == "fresh":
        new_vals["progress_pct"] = 0
    updated = db.execute(
        update(Project)
        .where(Project.id == proj.id, Project.status.notin_(BUSY_STATES))
        .values(**new_vals)
    )
    if getattr(updated, "rowcount", 0) != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Analysis is already running or queued")
    db.commit()
    db.refresh(proj)

    # Desktop licensing: consume one analysis (no-op unless LICENSE_ENFORCE=true).
    # Only a fresh run consumes quota; resuming a previously started project is idempotent per ref.
    fresh_runs = db.execute(
        select(func.count()).select_from(JobRun).where(JobRun.project_id == proj.id, JobRun.snakemake_mode == "fresh")
    ).scalar_one()
    n = fresh_runs + 1 if payload.mode == "fresh" else max(fresh_runs, 1)
    try:
        enforce_license(f"project-{proj.id}-{proj.created_at.isoformat()}-fresh{n}")
    except Exception:
        proj.status = prev_status
        proj.current_stage = prev_stage
        proj.progress_pct = prev_progress
        proj.retention_policy = prev_retention
        proj.error_message = prev_error
        db.commit()
        raise

    run = JobRun(
        project_id=proj.id,
        snakemake_mode=payload.mode,
        threads=settings.threads,
        status="queued",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        task_id = enqueue_project_pipeline(proj.id, run.id, mode=payload.mode)
        run.celery_task_id = task_id
        db.commit()
        db.refresh(run)
    except Exception as exc:
        proj.status = "error"
        proj.error_message = f"Could not queue analysis: {exc}"
        run.status = "error"
        db.commit()
        raise HTTPException(status_code=503, detail=proj.error_message) from exc

    return JobRunSummary.model_validate(run)


@router.post("/stop")
def stop_project(pid: int, principal: CurrentUserDep, db: DbDep) -> dict[str, str]:
    proj = get_owned_project(db, principal, pid)
    if proj.status not in ("queued", "running"):
        raise HTTPException(status_code=409, detail="No running or queued analysis to stop")
    latest = (
        db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc()))
        .scalars()
        .first()
    )
    proj.status = "stopping"
    if latest:
        latest.status = "stopping"
    db.commit()
    request_stop_project(proj.directory, latest.celery_task_id if latest else None)
    return {"status": "stopping"}


@router.get("/runs", response_model=list[JobRunSummary])
def list_runs(pid: int, principal: CurrentUserDep, db: DbDep) -> list[JobRunSummary]:
    proj = get_owned_project(db, principal, pid)
    runs = db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc())).scalars().all()
    return [JobRunSummary.model_validate(r) for r in runs]


def _load_snapshot_from_db(db: Session, pid: int) -> dict | None:
    proj = db.get(Project, pid)
    if proj is None:
        return None
    latest_run = (
        db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc()))
        .scalars()
        .first()
    )
    events = load_run_chain_events(db, proj.id, latest_run)
    wf_state = compute_workflow_state(
        project_dir=proj.directory,
        analysis_mode=proj.analysis_mode,
        project_status=proj.status,
        retention_policy=proj.retention_policy,
        events=events,
        active_run_id=latest_run.id if latest_run else None,
        run_started_at=latest_run.started_at if latest_run else None,
        run_finished_at=latest_run.finished_at if latest_run else None,
    )
    log_path = Path(proj.directory) / "pipeline.log"
    recent_logs = (
        log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
        if log_path.is_file()
        else []
    )
    return {
        "project": {
            "id": proj.id,
            "name": proj.name,
            "status": proj.status,
            "analysis_mode": proj.analysis_mode,
            "progress_pct": proj.progress_pct,
            "current_stage": proj.current_stage,
            "error_message": proj.error_message,
        },
        "workflow_state": wf_state,
        "logs": recent_logs,
        "past_events": [JobEventOut.model_validate(ev).model_dump(mode="json") for ev in events],
    }


@router.websocket("/ws")
async def websocket_events(websocket: WebSocket, pid: int, db: DbDep) -> None:
    principal = authenticate_websocket(websocket, db)
    if principal is None:
        db.close()
        await websocket.close(code=4401)
        return
    proj = db.get(Project, pid)
    if proj is None:
        db.close()
        await websocket.close(code=4404)
        return
    if proj.user_id != principal.id and not principal.is_admin:
        db.close()
        await websocket.close(code=4403)
        return

    snap = _load_snapshot_from_db(db, pid)
    db.close()
    if snap is None:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    try:
        await websocket.send_json(
            {
                "type": "snapshot",
                "project": snap["project"],
                "workflow_state": snap["workflow_state"],
                "logs": snap["logs"],
            }
        )
        async for msg in event_bus.subscribe(pid):
            if msg.get("type") == "heartbeat":
                await websocket.send_json({"type": "heartbeat"})
                continue
            await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        return


@router.get("/events", response_class=EventSourceResponse)
async def stream_events(pid: int, principal: CurrentUserDep, db: DbDep) -> AsyncIterable[ServerSentEvent]:
    snap = _load_snapshot_from_db(db, pid)
    db.close()
    if snap is None:
        raise HTTPException(status_code=404, detail="Project not found")
    for ev in snap["past_events"]:
        yield ServerSentEvent(data=ev, event="job_event", id=str(ev["id"]))
    p = snap["project"]
    yield ServerSentEvent(
        data={
            "project_id": p["id"],
            "status": p["status"],
            "current_stage": p["current_stage"],
            "progress_pct": p["progress_pct"],
        },
        event="snapshot",
    )
    if p["status"] in ("finished", "error", "stopped", "created"):
        return

    async for msg in event_bus.subscribe(pid):
        if msg.get("type") == "heartbeat":
            yield ServerSentEvent(comment="keepalive")
        elif msg.get("type") == "log":
            yield ServerSentEvent(data=msg, event="job_log")
        else:
            yield ServerSentEvent(data=msg, event="job_event", id=str(msg.get("id", "")))
            if msg.get("state") in ("finished", "error", "stopped"):
                break
