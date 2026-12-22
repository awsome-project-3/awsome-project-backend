# 콘텐츠 RAG 로컬 실행·검증 절차

새 환경에서 처음부터 재현하는 순서다. AWS 자격 증명 없이 로컬 PostgreSQL + pgvector, 로컬 저장소, 해시 임베딩으로 실행한다. 규칙과 근거는 [decisions.md](decisions.md)에 있다.

## 0. 처리 흐름

```mermaid
flowchart TD
    A["관리자 업로드 API / CLI ingest<br/>(manifest: 단원·섹션·출처)"] --> B["등록<br/>documents, document_versions<br/>status=PENDING, stage=UPLOAD"]
    B -->|"같은 SHA-256"| B0["기존 버전 반환 (UNCHANGED)"]
    B --> C["원본 저장<br/>local: .local-storage/ · s3: raw/{course}/{common|chapter-N}/{doc}/v{n}/{file}"]
    C -->|"RAG_PROCESSING_MODE=inline"| D
    C -->|"event: S3 ObjectCreated"| L["Lambda handler"] --> D
    D["실행 선점<br/>버전 FOR UPDATE, processing_runs 생성<br/>중복 이벤트는 SKIPPED"] --> E["EXTRACT<br/>HTML: BeautifulSoup · PDF: pypdf"]
    E --> F["CHUNK<br/>chunker_v2 (목표 400 / 최대 500 / 중첩 50)"]
    F --> G["EMBED<br/>Bedrock amazon.titan-embed-text-v2:0<br/>1024차원, normalize"]
    G --> H["INDEX<br/>document_chunks + chunk_embeddings(vector 1024, HNSW)<br/>개수·모델·차원 검증"]
    H --> I["활성화<br/>기존 버전 비활성 → 새 버전 is_active<br/>status=SEARCHABLE"]
    E & F & G & H -->|"실패"| X["FAILED + error_stage/error_summary<br/>processing_runs에 기록"]
    X -->|"관리자 재처리 API / CLI reprocess"| D
```

이 흐름의 책임은 `SEARCHABLE` 활성 버전의 청크와 벡터를 제공하는 데까지다. 질문 검색은 이 흐름 밖이며 별도 PR([search-proposal.md](search-proposal.md), 담당 협의 중)로 다룬다. 답변 생성은 최재우 담당이다.

## 1. 준비

```bash
docker run -d --name awsome-pgvector -e POSTGRES_USER=awsome -e POSTGRES_PASSWORD=awsome \
  -e POSTGRES_DB=awsome -p 5433:5432 pgvector/pgvector:pg17
docker exec awsome-pgvector psql -U awsome -c "CREATE DATABASE awsome_test;"

python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # macOS/Linux: .venv/bin/pip

export DATABASE_URL=postgresql+psycopg://awsome:awsome@localhost:5433/awsome
export PYTHONUTF8=1                                 # Windows: 한글 소스·출력 인코딩
```

공통 PDF 두 건을 `data/rag/upload/`에 둔다. 이 디렉터리는 커밋하지 않는다.
- `solutions-architect-associate-03.pdf`
- `AWS-Certified-Solutions-Architect-Associate_Sample-Questions.pdf`

## 2. 시드·수집

아래 명령은 팀 ERD 스키마가 적용된 DB를 전제로 한다. 스키마 관리 방식(Alembic 또는 SQL 파일)은 팀 협의 전이라 migration은 저장소에 없다(decisions.md 7절). migration 폴더(`alembic.ini`, `migrations/`)를 받은 경우 다음처럼 적용한다.

```bash
export RAG_MIGRATION_DIR=<migration 폴더>
.venv/Scripts/alembic -c $RAG_MIGRATION_DIR/alembic.ini upgrade head   # 0001 팀 DDL → 0002 RAG 무결성
```

manifest의 모든 항목에 `task`(단원.섹션)가 있어야 한다. 가이드·샘플은 `1.1`이다(decisions.md 2절).

```bash
.venv/Scripts/python -m app.domains.rag.cli seed-dev          # 로컬 전용 커리큘럼·사용자(admin@example.com / instructor@example.com)
.venv/Scripts/python -m app.domains.rag.cli ingest --only aws-01   # IAM 한 건으로 먼저 검증
.venv/Scripts/python -m app.domains.rag.cli ingest            # 16건 전체. 같은 파일은 UNCHANGED
.venv/Scripts/python -m app.domains.rag.cli reprocess --version-id 3
.venv/Scripts/python -m app.domains.rag.cli verify            # 적재 검증: 벡터 무결성 + probe Hit@5(학습 자료)
.venv/Scripts/python -m app.domains.rag.cli verify --types     # probe를 전체 문서 유형 대상으로 조회
```

보고서는 `reports/ingest-*.json`과 `reports/verify-*.json`에 저장된다.

분할 결과 확인:

```bash
.venv/Scripts/python -m app.domains.rag.cli chunks                 # 문서별 청크 수·토큰 통계 + reports/chunks-*.md
.venv/Scripts/python -m app.domains.rag.cli chunks --only aws-01 guide
```

강의 본문 적재: 학습하기 화면 본문(`content/aws-saa/`)도 LEARNING_MATERIAL로 넣는다. 작성 규칙은 [content/README.md](../../../content/README.md)에 있다.

```bash
.venv/Scripts/python -m app.domains.rag.cli build-content     # 14개 섹션 → data/rag/upload/content/ (HTML, manifest.jsonl, toc.json)
.venv/Scripts/python -m app.domains.rag.cli ingest --manifest data/rag/upload/content/manifest.jsonl --input-dir data/rag/upload/content
.venv/Scripts/python -m app.domains.rag.cli verify --manifest data/rag/upload/content/manifest.jsonl
```

## 3. API 서버

```bash
.venv/Scripts/uvicorn app.main:app --reload
```

관리자 API는 공통 인증이 연동되기 전까지 401 `AUTH_NOT_CONFIGURED`를 반환한다(decisions.md 5.1절). 로컬에서 업로드를 시험하려면 CLI `ingest`를 쓴다. 연동 후 업로드 예시다. `chapter_id`와 `section_id`는 필수이고, 가이드·샘플은 1단원 1.1 섹션 ID를 넣는다.

```bash
curl -X POST localhost:8000/api/admin/documents -H "Authorization: <공통 인증 방식>" \
  -F file=@guide.pdf -F document_type=EXAM_GUIDE -F title=시험안내서 -F source_type=AWS_DOC \
  -F chapter_id=1 -F section_id=1
```

## 4. 테스트

```bash
RAG_MIGRATION_DIR=<migration 폴더> .venv/Scripts/python -m pytest tests   # TEST_DATABASE_URL 기본값: localhost:5433/awsome_test
```

테스트 DB에 연결할 수 없거나 `RAG_MIGRATION_DIR`가 없으면 통합 테스트는 skip된다. PDF가 없으면 PDF 테스트만 skip된다. 테스트는 `hash` 임베딩을 쓰므로 파이프라인과 관리자 API 동작만 검증하고, 임베딩 품질은 검증하지 않는다.

## 5. 실서비스(AWS) 전환

```bash
RAG_STORAGE_BACKEND=s3 RAG_S3_BUCKET=<bucket> RAG_EMBEDDING_BACKEND=bedrock
RAG_PROCESSING_MODE=event      # 업로드만 하고 S3 이벤트 → Lambda가 처리
```

- 해시 벡터에서 Bedrock 벡터로 바꾸면 모델명이 달라서 기존 벡터는 검색에서 빠진다. 전체 버전을 `reprocess`해 다시 임베딩한다. 청크 ID는 보존된다.
- 재임베딩 뒤 `verify`로 무결성(청크 수 = 벡터 수)과 probe Hit@5를 확인한다. `verify`도 `RAG_EMBEDDING_BACKEND=bedrock`으로 실행해야 한다. 빠뜨리면 해시 모델 기준으로 검사해 무결성이 모두 실패로 나온다.
- 로컬에서 `aws login` 자격 증명으로 Bedrock을 호출하면 `botocore[crt]`가 필요하다(`.venv/Scripts/pip install "botocore[crt]"`). Lambda는 IAM 역할을 쓰므로 필요 없다.
- Bedrock 호출은 AWS 계정에 비용이 든다. 16개 문서 118청크 전체 재임베딩은 소량이다.
