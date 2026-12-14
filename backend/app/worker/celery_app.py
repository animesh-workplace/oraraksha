"""Celery application factory for Server B heavy worker."""
from __future__ import annotations

from celery import Celery
from celery.signals import worker_ready

from app.config import settings

celery_app = Celery(
    "oraraksha",
    broker=settings.resolved_broker_url(),
    backend=settings.resolved_backend_url(),
    include=["app.worker.tasks"],
)
celery_app.conf.task_track_started = True
celery_app.conf.task_acks_late = True
celery_app.conf.worker_prefetch_multiplier = 1


@worker_ready.connect
def _recover_orphaned_jobs(**_kwargs: object) -> None:
    from sqlalchemy import update

    from app.db.models import JobRun, Project
    from app.db.session import SessionLocal

    try:
        with SessionLocal() as db:
            db.execute(
                update(Project)
                .where(Project.status.in_(["running", "queued", "stopping"]))
                .values(status="error", error_message="Interrupted by worker restart")
            )
            db.execute(
                update(JobRun)
                .where(JobRun.status.in_(["running", "queued", "stopping"]))
                .values(status="error")
            )
            db.commit()
    except Exception:
        pass
