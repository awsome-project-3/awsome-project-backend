"""콘텐츠/RAG HTTP API: 관리자 문서 등록·상태 조회·재처리."""

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.rag_config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.session import get_db, get_session_factory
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

admin_router = APIRouter(prefix="/admin", tags=["rag-admin"])


def get_admin_user_id() -> int:
    """관리자 인증 연동 지점. 반환값은 인증된 ADMIN 사용자의 users.id다.

    [연동 필요] 인증과 역할 검사는 공통 인증 담당(한지연)이 구현한다. 연동 전에는 모든 요청을
    401로 거부해 관리자 API가 인증 없이 열리지 않게 한다. 공통 인증이 생기면 이 함수 본문만
    공통 의존성(ADMIN 역할 검사) 호출로 바꾼다. 테스트는 app.dependency_overrides로 주입한다.
    """
    raise AppException(RagErrorCode.RAG_AUTH_NOT_CONFIGURED)


AdminId = Annotated[int, Depends(get_admin_user_id)]


@lru_cache
def _embedder() -> Embedder:
    return build_embedder(get_settings())


@lru_cache
def _storage() -> ObjectStorage:
    return build_storage(get_settings())


def get_ingestion_service() -> IngestionService:
    return IngestionService(get_session_factory(), _storage(), _embedder(), get_settings())


@admin_router.post("/documents", status_code=status.HTTP_201_CREATED, response_model=DocumentRegistered)
async def register_document(
    admin_id: AdminId,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    document_type: Annotated[str, Form()],
    title: Annotated[str, Form()],
    chapter_id: Annotated[int, Form()],
    section_id: Annotated[int, Form()],
    source_type: Annotated[str, Form()] = "UPLOAD",
    course_id: Annotated[int | None, Form()] = None,
    source_url: Annotated[str | None, Form()] = None,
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


@admin_router.get("/documents", response_model=list[DocumentSummary])
def list_documents(_: AdminId, course_id: int | None = None, db: Session = Depends(get_db)) -> list[DocumentSummary]:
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


@admin_router.get("/document-versions/{version_id}", response_model=DocumentVersionOut)
def get_document_version(version_id: int, _: AdminId, db: Session = Depends(get_db)) -> DocumentVersionOut:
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
)
def reprocess_document_version(
    version_id: int,
    admin_id: AdminId,
    background: BackgroundTasks,
    service: IngestionService = Depends(get_ingestion_service),
) -> ReprocessAccepted:
    run_id, run_no = service.start_reprocess(version_id, admin_id)
    background.add_task(service.execute, version_id, run_id, run_no)
    return ReprocessAccepted(version_id=version_id, run_no=run_no, result="RUNNING")
