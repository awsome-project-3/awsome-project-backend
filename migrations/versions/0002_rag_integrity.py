"""[제안] 팀 ERD 위에 콘텐츠/RAG 무결성 제약을 추가한다. 컬럼 변경 없음.

ERD 컬럼·타입은 그대로 두고 제약과 인덱스만 추가한다.
- UQ(document_versions.document_id, version_no): 버전 번호는 자료 안에서 유일 (명세 3.2)
- UQ(processing_runs.document_version_id, run_no): 실행 회차는 버전 안에서 유일 (명세 3.2)
- UQ(document_versions.s3_key): S3 이벤트 키로 버전 하나를 찾는다
- 상태·단계·결과·출처·자료 유형 값 CHECK (ERD 주석의 값만 허용)
- documents (chapter_id, section_id) → sections (chapter_id, id) 복합 FK: 섹션이 그 단원 소속인지 검증.
  이를 위해 sections에 UNIQUE(chapter_id, id) 추가(공통 테이블, 데이터 영향 없음)
- chunk_embeddings.embedding HNSW(cosine) 인덱스

Revision ID: 0002_rag_integrity
Revises: 0001_initial_schema
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_rag_integrity"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE document_versions
            ADD CONSTRAINT uq_document_versions_document_id_version_no UNIQUE (document_id, version_no),
            ADD CONSTRAINT uq_document_versions_s3_key UNIQUE (s3_key),
            ADD CONSTRAINT ck_document_versions_status
                CHECK (status IN ('PENDING', 'PROCESSING', 'SEARCHABLE', 'FAILED')),
            ADD CONSTRAINT ck_document_versions_current_stage
                CHECK (current_stage IN ('UPLOAD', 'EXTRACT', 'CHUNK', 'EMBED', 'INDEX'));
        ALTER TABLE processing_runs
            ADD CONSTRAINT uq_processing_runs_document_version_id_run_no UNIQUE (document_version_id, run_no),
            ADD CONSTRAINT ck_processing_runs_trigger_type CHECK (trigger_type IN ('UPLOAD', 'REPROCESS')),
            ADD CONSTRAINT ck_processing_runs_result CHECK (result IN ('RUNNING', 'SUCCEEDED', 'FAILED'));
        ALTER TABLE documents
            ADD CONSTRAINT ck_documents_source_type CHECK (source_type IN ('UPLOAD', 'AWS_DOC')),
            ADD CONSTRAINT ck_documents_document_type
                CHECK (document_type IN ('EXAM_GUIDE', 'LEARNING_MATERIAL', 'SAMPLE_QUESTION'));

        ALTER TABLE sections ADD CONSTRAINT uq_sections_chapter_id_id UNIQUE (chapter_id, id);
        ALTER TABLE documents ADD CONSTRAINT fk_documents_chapter_section
            FOREIGN KEY (chapter_id, section_id) REFERENCES sections (chapter_id, id);

        CREATE INDEX ix_documents_document_type ON documents (document_type);
        CREATE INDEX ix_chunk_embeddings_embedding_hnsw
            ON chunk_embeddings USING hnsw (embedding vector_cosine_ops);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX ix_chunk_embeddings_embedding_hnsw;
        DROP INDEX ix_documents_document_type;
        ALTER TABLE documents DROP CONSTRAINT fk_documents_chapter_section;
        ALTER TABLE sections DROP CONSTRAINT uq_sections_chapter_id_id;
        ALTER TABLE documents
            DROP CONSTRAINT ck_documents_document_type,
            DROP CONSTRAINT ck_documents_source_type;
        ALTER TABLE processing_runs
            DROP CONSTRAINT ck_processing_runs_result,
            DROP CONSTRAINT ck_processing_runs_trigger_type,
            DROP CONSTRAINT uq_processing_runs_document_version_id_run_no;
        ALTER TABLE document_versions
            DROP CONSTRAINT ck_document_versions_current_stage,
            DROP CONSTRAINT ck_document_versions_status,
            DROP CONSTRAINT uq_document_versions_s3_key,
            DROP CONSTRAINT uq_document_versions_document_id_version_no;
        """
    )
