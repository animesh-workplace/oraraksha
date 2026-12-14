"""Pydantic v2 job run and SSE event schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class StartJobRequest(BaseModel):
    mode: Literal["fresh", "resume"] = "fresh"
    retention_policy: Literal["keep_all", "keep_final_and_bams", "final_only"] = "keep_final_and_bams"


class JobRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    celery_task_id: str | None = None
    snakemake_mode: str
    threads: int
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_run_id: int
    stage: str
    sample_id: str
    rule_name: str
    state: str
    message: str
    created_at: datetime
