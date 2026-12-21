"""콘텐츠/RAG API 요청·응답 스키마."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict


class DocumentRegistered(BaseModel):
    document_id: int
    version_id: int
    version_no: int
    status: str
    created: bool


class ProcessingRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_no: int
    trigger_type: str
    triggered_by: int | None
    stage: str
    result: str
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    version_no: int
    file_name: str
    file_size: int
    checksum: str
    status: str
    current_stage: str
    error_stage: str | None
    error_summary: str | None
    is_active: bool
    activated_at: datetime | None
    updated_at: datetime
    chunk_count: int = 0
    runs: list[ProcessingRunOut] = []


class DocumentSummary(BaseModel):
    id: int
    course_id: int
    chapter_id: int | None
    section_id: int | None
    document_type: str
    title: str
    source_type: str
    source_url: str | None
    active_version_id: int | None
    active_version_no: int | None


class ReprocessAccepted(BaseModel):
    version_id: int
    run_no: int
    result: str
