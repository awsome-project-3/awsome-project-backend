"""콘텐츠/RAG API 요청·응답 스키마."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentRegistered(BaseModel):
    document_id: int = Field(description="자료 ID")
    version_id: int = Field(description="자료 버전 ID. 처리 상태 조회에 사용")
    version_no: int = Field(description="자료 안의 버전 번호(1부터)")
    status: str = Field(description="버전 상태: PENDING · PROCESSING · SEARCHABLE · FAILED")
    created: bool = Field(description="새 버전 생성 여부. 같은 파일이면 false이고 기존 버전 반환")


class ProcessingRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_no: int = Field(description="버전 안의 실행 번호")
    trigger_type: str = Field(description="실행 계기: UPLOAD · REPROCESS")
    triggered_by: int | None = Field(description="재처리를 요청한 관리자 ID. 업로드 이벤트면 null")
    stage: str = Field(description="마지막 단계: UPLOAD · EXTRACT · CHUNK · EMBED · INDEX")
    result: str = Field(description="실행 결과: RUNNING · SUCCEEDED · FAILED · SKIPPED")
    error_summary: str | None = Field(description="실패 사유 요약")
    started_at: datetime = Field(description="시작 시각")
    finished_at: datetime | None = Field(description="종료 시각. 실행 중이면 null")


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="자료 버전 ID")
    document_id: int = Field(description="자료 ID")
    version_no: int = Field(description="버전 번호")
    file_name: str = Field(description="원본 파일 이름")
    file_size: int = Field(description="원본 파일 크기(바이트)")
    checksum: str = Field(description="원본 SHA-256")
    status: str = Field(description="버전 상태: PENDING · PROCESSING · SEARCHABLE · FAILED")
    current_stage: str = Field(description="현재 단계: UPLOAD · EXTRACT · CHUNK · EMBED · INDEX")
    error_stage: str | None = Field(description="실패한 단계")
    error_summary: str | None = Field(description="실패 사유 요약")
    is_active: bool = Field(description="검색에 쓰는 활성 버전 여부")
    activated_at: datetime | None = Field(description="활성화 시각")
    updated_at: datetime = Field(description="마지막 변경 시각")
    chunk_count: int = Field(default=0, description="청크 수")
    runs: list[ProcessingRunOut] = Field(default=[], description="처리 실행 이력")


class DocumentSummary(BaseModel):
    id: int = Field(description="자료 ID")
    course_id: int = Field(description="강의 ID")
    chapter_id: int | None = Field(description="단원 ID")
    section_id: int | None = Field(description="섹션 ID")
    document_type: str = Field(description="자료 유형: LEARNING_MATERIAL · EXAM_GUIDE · SAMPLE_QUESTION")
    title: str = Field(description="자료 제목")
    source_type: str = Field(description="출처 유형: UPLOAD · AWS_DOC")
    source_url: str | None = Field(description="원문 주소")
    active_version_id: int | None = Field(description="활성 버전 ID. 없으면 null")
    active_version_no: int | None = Field(description="활성 버전 번호. 없으면 null")


class ReprocessAccepted(BaseModel):
    version_id: int = Field(description="자료 버전 ID")
    run_no: int = Field(description="새 실행 번호")
    result: str = Field(description="접수 결과. 항상 RUNNING")
