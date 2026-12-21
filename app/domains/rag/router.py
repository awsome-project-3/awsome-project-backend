"""콘텐츠/RAG HTTP API: 관리자 문서 등록·상태 조회·재처리."""

from functools import lru_cache
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Query,
    UploadFile,
    status,
)
from fastapi import Path as PathParam
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_admin
from app.core.exceptions import AppException, error_responses
from app.core.rag_config import Settings, get_settings
from app.db.session import get_db, get_session_factory
from app.domains.auth.errors import AuthErrorCode
from app.domains.rag import repository as repo
from app.domains.rag.errors import RagErrorCode
from app.domains.rag.models import DocumentChunk, DocumentVersion
from app.domains.rag.pipeline.embedding import Embedder, build_embedder
from app.domains.rag.pipeline.storage import ObjectStorage, build_storage
from app.domains.rag.schemas import (
    DocumentRegistered,
    DocumentSummary,
    DocumentVersionOut,
    ProcessingRunOut,
    ReprocessAccepted,
)
from app.domains.rag.service import DocumentInput, IngestionService

admin_router = APIRouter(
    prefix="/admin",
    tags=["RAG 관리자"],
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
)


def get_admin_user_id(user: Annotated[CurrentUser, Depends(require_admin)]) -> int:
    """공통 역할 검사(require_admin)를 통과한 ADMIN의 users.id. 자료 등록자(created_by)로 기록한다.

    로그인하지 않으면 401 AUTH_REQUIRED, ADMIN이 아니면 403 AUTH_ADMIN_REQUIRED다.
    """
    return user.id


AdminId = Annotated[int, Depends(get_admin_user_id)]


@lru_cache
def _embedder() -> Embedder:
    return build_embedder(get_settings())


@lru_cache
def _storage() -> ObjectStorage:
    return build_storage(get_settings())


def get_ingestion_service() -> IngestionService:
    return IngestionService(get_session_factory(), _storage(), _embedder(), get_settings())


@admin_router.post(
    "/documents",
    status_code=status.HTTP_201_CREATED,
    response_model=DocumentRegistered,
    summary="학습 자료 등록",
    description=(
        "원본 파일(HTML·PDF)을 업로드해 자료 버전을 등록하고 저장소(로컬·S3)에 저장. "
        "같은 SHA-256 파일이면 기존 버전을 반환(`created=false`). "
        "처리 방식이 inline이면 추출·청킹·임베딩·인덱싱을 백그라운드에서 실행. 관리자만 호출 가능."
    ),
    responses=error_responses(
        RagErrorCode.RAG_INVALID_DOCUMENT_TYPE,
        RagErrorCode.RAG_INVALID_SOURCE_TYPE,
        RagErrorCode.RAG_TITLE_REQUIRED,
        RagErrorCode.RAG_INVALID_SCOPE,
        RagErrorCode.RAG_INVALID_SOURCE_URL,
        RagErrorCode.RAG_FILE_EMPTY,
        RagErrorCode.RAG_COURSE_NOT_FOUND,
        RagErrorCode.RAG_DOCUMENT_SCOPE_CONFLICT,
        RagErrorCode.RAG_FILE_TOO_LARGE,
        RagErrorCode.RAG_UPLOAD_FAILED,
    ),
)
async def register_document(
    admin_id: AdminId,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File(description="원본 파일(HTML 또는 PDF)")],
    document_type: Annotated[str, Form(description="LEARNING_MATERIAL · EXAM_GUIDE · SAMPLE_QUESTION")],
    title: Annotated[str, Form(description="자료 제목")],
    chapter_id: Annotated[int, Form(description="단원 ID")],
    section_id: Annotated[int, Form(description="섹션 ID. 공통 자료(가이드·샘플)는 1단원 1.1 섹션")],
    source_type: Annotated[str, Form(description="UPLOAD · AWS_DOC")] = "UPLOAD",
    course_id: Annotated[int | None, Form(description="강의 ID. 생략하면 RAG_COURSE_CODE 강의")] = None,
    source_url: Annotated[str | None, Form(description="원문 주소(https). 같은 강의 안에서 자료 식별에 사용")] = None,
    service: IngestionService = Depends(get_ingestion_service),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> DocumentRegistered:
    if course_id is None:
        course_id = repo.get_course_id(db, settings.rag_course_code)
        if course_id is None:
            raise AppException(RagErrorCode.RAG_COURSE_NOT_FOUND)
    data = await file.read(settings.rag_max_upload_bytes + 1)
    doc = DocumentInput(
        course_id=course_id,
        document_type=document_type,
        title=title,
        source_type=source_type,
        source_url=source_url or None,
        chapter_id=chapter_id,
        section_id=section_id,
    )
    # IngestionError는 AppException이라 공통 핸들러가 {"code", "message"}로 응답한다.
    result = service.register_and_upload(
        doc, data, file.filename or "upload.bin", admin_id, file.content_type or "application/octet-stream"
    )
    if result.created and settings.rag_processing_mode == "inline":
        background.add_task(service.process_object, result.s3_key)
    return DocumentRegistered(
        document_id=result.document_id,
        version_id=result.version_id,
        version_no=result.version_no,
        status=result.status,
        created=result.created,
    )


@admin_router.get(
    "/documents",
    response_model=list[DocumentSummary],
    summary="학습 자료 목록 조회",
    description="등록된 자료와 활성 버전을 반환. `course_id`를 주면 그 강의 자료만 반환. 관리자만 호출 가능.",
)
def list_documents(
    _: AdminId,
    course_id: Annotated[int | None, Query(description="강의 ID. 생략하면 전체")] = None,
    db: Session = Depends(get_db),
) -> list[DocumentSummary]:
    return [
        DocumentSummary(
            id=d.id,
            course_id=course,
            chapter_id=d.chapter_id,
            section_id=d.section_id,
            document_type=d.document_type or "LEARNING_MATERIAL",
            title=d.title,
            source_type=d.source_type,
            source_url=d.source_url,
            active_version_id=v.id if v else None,
            active_version_no=v.version_no if v else None,
        )
        for d, v, course in repo.list_documents(db, course_id)
    ]


@admin_router.get(
    "/document-versions/{version_id}",
    response_model=DocumentVersionOut,
    summary="자료 버전 처리 상태 조회",
    description="버전의 처리 단계, 오류, 청크 수, 실행 이력을 반환. 저장소 키는 반환하지 않음. 관리자만 호출 가능.",
    responses=error_responses(RagErrorCode.RAG_VERSION_NOT_FOUND),
)
def get_document_version(
    version_id: Annotated[int, PathParam(description="자료 버전 ID")], _: AdminId, db: Session = Depends(get_db)
) -> DocumentVersionOut:
    version = db.get(DocumentVersion, version_id)
    if version is None:
        raise AppException(RagErrorCode.RAG_VERSION_NOT_FOUND)
    out = DocumentVersionOut.model_validate(version)
    out.chunk_count = db.execute(
        select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_version_id == version_id)
    ).scalar_one()
    out.runs = [ProcessingRunOut.model_validate(r) for r in repo.list_runs(db, version_id)]
    return out


@admin_router.post(
    "/document-versions/{version_id}/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ReprocessAccepted,
    summary="자료 버전 재처리",
    description=(
        "저장된 원본으로 추출부터 다시 처리. 요청은 바로 202로 응답하고 처리는 백그라운드에서 실행. "
        "청크 경계가 같으면 chunk_id를 유지하고 벡터만 갱신. 관리자만 호출 가능."
    ),
    responses=error_responses(RagErrorCode.RAG_VERSION_NOT_FOUND, RagErrorCode.RAG_RUN_IN_PROGRESS),
)
def reprocess_document_version(
    version_id: Annotated[int, PathParam(description="자료 버전 ID")],
    admin_id: AdminId,
    background: BackgroundTasks,
    service: IngestionService = Depends(get_ingestion_service),
) -> ReprocessAccepted:
    run_id, run_no = service.start_reprocess(version_id, admin_id)
    background.add_task(service.execute, version_id, run_id, run_no)
    return ReprocessAccepted(version_id=version_id, run_no=run_no, result="RUNNING")
