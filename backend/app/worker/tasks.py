"""Celery task executing the shared Snakemake workflow on Server B."""
from __future__ import annotations

from app.services.runner import execute_snakemake_job
from app.worker.celery_app import celery_app


@celery_app.task(name="oraraksha.run_project_pipeline")
def run_project_pipeline(project_id: int, job_run_id: int, mode: str = "fresh") -> dict[str, object]:
    final_state = execute_snakemake_job(project_id=project_id, job_run_id=job_run_id, mode=mode)
    return {"project_id": project_id, "job_run_id": job_run_id, "status": final_state}
