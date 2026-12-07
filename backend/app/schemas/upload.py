"""Pydantic v2 resumable chunked upload schemas."""
from __future__ import annotations

from pydantic import BaseModel, Field


class UploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    total_size: int = Field(ge=0)


class UploadInitResponse(BaseModel):
    upload_id: str
    filename: str
    chunk_size: int
    total_chunks: int
    received_chunks: list[int]


class UploadChunkResponse(BaseModel):
    upload_id: str
    chunk_index: int
    received_chunks: list[int]


class UploadCompleteResponse(BaseModel):
    upload_id: str
    filename: str
    size_bytes: int
    samplesheet_state: str | None = None
    samplesheet_message: str | None = None
