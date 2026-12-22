"""콘텐츠/RAG 도메인 DB 접근.

공통 도메인 테이블(users, roles, courses, chapters, sections)은
다른 담당의 ORM 모델을 import하지 않고, 읽기 전용 경량 테이블 참조로만 조회한다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Row, and_, column, func, select, table, update
from sqlalchemy.orm import Session

from app.domains.rag.models import ChunkEmbedding, Document, DocumentChunk, DocumentVersion, ProcessingRun

users_t = table("users", column("id"), column("role_id"), column("email"), column("status"))
roles_t = table("roles", column("id"), column("code"))
courses_t = table("courses", column("id"), column("code"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"))
sections_t = table("sections", column("id"), column("chapter_id"), column("sort_order"))


# --------------------------------------------------------------------------- 공통 도메인 조회


@dataclass(frozen=True)
class UserInfo:
    id: int
    role: str
    status: str


def get_user_by_email(session: Session, email: str) -> UserInfo | None:
    row = session.execute(
        select(users_t.c.id, roles_t.c.code, users_t.c.status)
        .join(roles_t, roles_t.c.id == users_t.c.role_id)
        .where(users_t.c.email == email.strip().lower())
    ).first()
    return UserInfo(row[0], row[1], row[2]) if row else None


def get_course_id(session: Session, code: str) -> int | None:
    return session.execute(select(courses_t.c.id).where(courses_t.c.code == code)).scalar()


def course_exists(session: Session, course_id: int) -> bool:
    return session.execute(select(courses_t.c.id).where(courses_t.c.id == course_id)).first() is not None


def chapter_in_course(session: Session, course_id: int, chapter_id: int) -> bool:
    stmt = select(chapters_t.c.id).where(chapters_t.c.id == chapter_id, chapters_t.c.course_id == course_id)
    return session.execute(stmt).first() is not None


def section_in_chapter(session: Session, chapter_id: int, section_id: int) -> bool:
    stmt = select(sections_t.c.id).where(sections_t.c.id == section_id, sections_t.c.chapter_id == chapter_id)
    return session.execute(stmt).first() is not None


def resolve_task(session: Session, course_id: int, chapter_no: int, sort_order: int) -> tuple[int, int] | None:
    """manifest task(예: '3.2')를 실제 커리큘럼의 (chapter_id, section_id)로 매핑한다."""
    row = session.execute(
        select(chapters_t.c.id, sections_t.c.id)
        .join(sections_t, sections_t.c.chapter_id == chapters_t.c.id)
        .where(
            chapters_t.c.course_id == course_id,
            chapters_t.c.chapter_no == chapter_no,
            sections_t.c.sort_order == sort_order,
        )
    ).all()
    if len(row) != 1:
        return None
    return int(row[0][0]), int(row[0][1])


# --------------------------------------------------------------------------- 자료·버전


def find_document_by_url(session: Session, course_id: int, source_url: str) -> Document | None:
    """같은 강의(단원 → 강의) 안에서 같은 출처 URL로 등록된 자료."""
    found = session.execute(
        select(Document)
        .join(chapters_t, chapters_t.c.id == Document.chapter_id)
        .where(chapters_t.c.course_id == course_id, Document.source_url == source_url)
    ).scalars().all()
    return found[0] if len(found) == 1 else None


def find_document_by_file(
    session: Session,
    document_type: str,
    chapter_id: int,
    section_id: int,
    file_name: str,
) -> Document | None:
    """URL 없는 업로드 자료: 같은 유형·단원·섹션에서 같은 파일명으로 올린 버전이 있는 자료."""
    stmt = (
        select(Document)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(
            Document.document_type == document_type,
            Document.source_url.is_(None),
            Document.chapter_id == chapter_id,
            Document.section_id == section_id,
            DocumentVersion.file_name == file_name,
        )
        .distinct()
    )
    found = session.execute(stmt).scalars().all()
    return found[0] if len(found) == 1 else None


def chapter_course_and_no(session: Session, chapter_id: int) -> tuple[int, int]:
    row = session.execute(
        select(chapters_t.c.course_id, chapters_t.c.chapter_no).where(chapters_t.c.id == chapter_id)
    ).one()
    return int(row[0]), int(row[1])


def lock_document(session: Session, document_id: int) -> Document:
    return session.execute(select(Document).where(Document.id == document_id).with_for_update()).scalar_one()


def lock_version(session: Session, version_id: int) -> DocumentVersion | None:
    return session.execute(
        select(DocumentVersion).where(DocumentVersion.id == version_id).with_for_update()
    ).scalar_one_or_none()


def get_version_by_key(session: Session, s3_key: str) -> DocumentVersion | None:
    return session.execute(select(DocumentVersion).where(DocumentVersion.s3_key == s3_key)).scalar_one_or_none()


def get_version_with_checksum(session: Session, document_id: int, checksum: str) -> DocumentVersion | None:
    return session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id, DocumentVersion.checksum == checksum)
        .order_by(DocumentVersion.version_no.desc())
    ).scalars().first()


def next_version_no(session: Session, document_id: int) -> int:
    current = session.execute(
        select(func.max(DocumentVersion.version_no)).where(DocumentVersion.document_id == document_id)
    ).scalar()
    return int(current or 0) + 1


def get_active_version(session: Session, document_id: int) -> DocumentVersion | None:
    return session.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == document_id, DocumentVersion.is_active)
    ).scalar_one_or_none()


def list_runs(session: Session, version_id: int) -> Sequence[ProcessingRun]:
    return session.execute(
        select(ProcessingRun).where(ProcessingRun.document_version_id == version_id).order_by(ProcessingRun.run_no)
    ).scalars().all()


def next_run_no(session: Session, version_id: int) -> int:
    current = session.execute(
        select(func.max(ProcessingRun.run_no)).where(ProcessingRun.document_version_id == version_id)
    ).scalar()
    return int(current or 0) + 1


def list_documents(session: Session, course_id: int | None) -> Sequence[Row[Any]]:
    """(Document, 활성 DocumentVersion | None, course_id) 목록."""
    stmt = (
        select(Document, DocumentVersion, chapters_t.c.course_id)
        .join(chapters_t, chapters_t.c.id == Document.chapter_id)
        .outerjoin(DocumentVersion, and_(DocumentVersion.document_id == Document.id, DocumentVersion.is_active))
    )
    if course_id is not None:
        stmt = stmt.where(chapters_t.c.course_id == course_id)
    return session.execute(stmt.order_by(Document.id)).all()


# --------------------------------------------------------------------------- 청크·임베딩


def list_chunks(session: Session, version_id: int) -> Sequence[DocumentChunk]:
    return session.execute(
        select(DocumentChunk).where(DocumentChunk.document_version_id == version_id).order_by(DocumentChunk.chunk_no)
    ).scalars().all()


def count_embedded_chunks(session: Session, version_id: int, model: str, dim: int) -> tuple[int, int]:
    total = session.execute(
        select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_version_id == version_id)
    ).scalar_one()
    embedded = session.execute(
        select(func.count())
        .select_from(DocumentChunk)
        .join(ChunkEmbedding, ChunkEmbedding.chunk_id == DocumentChunk.id)
        .where(
            DocumentChunk.document_version_id == version_id,
            ChunkEmbedding.model == model,
            ChunkEmbedding.dim == dim,
        )
    ).scalar_one()
    return int(total), int(embedded)


def deactivate_other_versions(session: Session, document_id: int, keep_version_id: int) -> None:
    session.execute(
        update(DocumentVersion)
        .where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.id != keep_version_id,
            DocumentVersion.is_active,
        )
        .values(is_active=False)
    )
    session.flush()

