"""Pydantic v2 project schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalysisMode = Literal["somatic_paired", "somatic_tumoronly", "germline"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    analysis_mode: AnalysisMode


class ProjectFileItem(BaseModel):
    name: str
    size_mb: float


class SamplesheetStatus(BaseModel):
    state: str
    message: str


class ProjectSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    name: str
    analysis_mode: str
    bed_file: str | None = None
    status: str
    directory: str = ""
    current_stage: str | None = None
    progress_pct: int = 0
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ProjectDetail(BaseModel):
    project: ProjectSummary
    owner_username: str
    files: list[ProjectFileItem]
    fastq_ids: list[str]
    samplesheet: SamplesheetStatus
    outputs: dict[str, list[str]]
