"""Job start/stop/resume endpoints and SSE live progress stream."""
from __future__ import annotations

from collections.abc import AsyncIterable

from fastapi import APIRouter, HTTPException
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import select

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep
from app.config import settings
from app.db.models import JobEvent, JobRun
from app.schemas.job import JobEventOut, JobRunSummary, StartJobRequest
from app.services.events import event_bus
from app.services.runner import enqueue_project_pipeline, request_stop_project
from app.services.storage import BUSY_STATES, project_has_fastqs, samplesheet_status

router = APIRouter(prefix="/projects/{pid}", tags=["jobs"])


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

    run = JobRun(
        project_id=proj.id,
        snakemake_mode=payload.mode,
        threads=settings.threads,
        status="queued",
    )
    db.add(run)
    proj.status = "queued"
    proj.current_stage = "queued"
    proj.retention_policy = payload.retention_policy
    proj.error_message = None
    if payload.mode == "fresh":
        proj.progress_pct = 0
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


@router.get("/events", response_class=EventSourceResponse)
async def stream_events(pid: int, principal: CurrentUserDep, db: DbDep) -> AsyncIterable[ServerSentEvent]:
    proj = get_owned_project(db, principal, pid)
    latest_run = (
        db.execute(select(JobRun).where(JobRun.project_id == proj.id).order_by(JobRun.id.desc()))
        .scalars()
        .first()
    )
    if latest_run is not None:
        past = (
            db.execute(
                select(JobEvent).where(JobEvent.job_run_id == latest_run.id).order_by(JobEvent.id.asc())
            )
            .scalars()
            .all()
        )
        for ev in past:
            yield ServerSentEvent(
                data=JobEventOut.model_validate(ev).model_dump(mode="json"),
                event="job_event",
                id=str(ev.id),
            )

    yield ServerSentEvent(
        data={
            "project_id": proj.id,
            "status": proj.status,
            "current_stage": proj.current_stage,
            "progress_pct": proj.progress_pct,
        },
        event="snapshot",
    )

    if proj.status in ("finished", "error", "stopped", "created"):
        return

    async for msg in event_bus.subscribe(proj.id):
        if msg.get("type") == "heartbeat":
            yield ServerSentEvent(comment="keepalive")
        elif msg.get("type") == "log":
            yield ServerSentEvent(data=msg, event="job_log")
        else:
            yield ServerSentEvent(data=msg, event="job_event", id=str(msg.get("id", "")))
            if msg.get("state") in ("finished", "error", "stopped"):
                break
