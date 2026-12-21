# 콘텐츠·RAG 도메인 설계 결정

담당: 김규연 · 브랜치 `feature/rag-pipeline` · 기준 ERD: 팀 ERD DDL(46개 테이블, 2026-12-21)

처리 흐름도와 실행 절차는 [runbook.md](runbook.md)에 있다.

확정 현황(2026-12-21):

| 항목 | 상태 | 위치 |
| --- | --- | --- |
| 문서·버전·단원 ID와 청크 번호, 활성 버전 규칙 | 확정(최재우 합의) | 1절, 3절 |
| 청크 `metadata` 스키마 | 확정(최재우 합의) | 5절 |
| 임베딩 모델·차원(H-2) | 확정(최재우 합의) | 6절 |
| 자료 이용 조건(R-3) | 확인 완료 | 3절 |
| S3 키 규칙 | 한지연 협의 대기 | 3절, 7절 |
| 마이그레이션 방식 | Alembic으로 결정. 스키마 관리는 이 도메인 담당이 아님 | 7절 |

## 1. 저장 계약 (확정)

- S3에는 원본 파일만 둔다. 검색 텍스트, 벡터, 버전 상태, 인용 관계는 PostgreSQL에 둔다. 검색할 때 S3를 읽지 않는다.
- 활성 버전은 자료당 하나다(부분 유니크 인덱스 `uq_document_versions_active`).
- 활성 버전은 반드시 `SEARCHABLE`이다(CHECK `ck_document_versions_active_requires_searchable`).
- 청크 번호는 버전 안에서 유일하다: `UQ(document_version_id, chunk_no)`.
- 청크 하나에 벡터 하나다. `chunk_embeddings.chunk_id`가 PK다.

## 2. 공통 자료 저장 위치

- 팀 DDL상 documents의 `chapter_id`, `section_id`는 NOT NULL이고 `course_id`는 없다. 강의는 `chapters.course_id`로 찾는다.
- 그래서 강의 공통 자료인 시험 가이드(`EXAM_GUIDE`)와 샘플 문항(`SAMPLE_QUESTION`)을 1단원 1.1 섹션에 저장한다. 저장용 위치일 뿐이다.
- 검색 쪽은 이 두 유형을 `document_type`으로 구분해 강의 전체 자료로 다뤄야 한다. 단원·섹션 필터로 찾거나 1.1 섹션 자료로 보여 주면 안 된다(5절).
- S3 키의 범위 이름은 `common`이다.

## 3. 수집·처리 규칙 (확정. S3 키 규칙만 한지연 협의 대기)

- 자료 출처: AWS 공식 문서, 공식 시험 안내서, 공식 샘플 문항만 쓴다. 이용 조건(R-3)을 확인했다. 유료 교재와 유출 문항은 넣지 않는다.
- 자료 식별: URL이 있으면 같은 강의 안에서 `source_url`로, 없으면 `(document_type, chapter_id, section_id, file_name)`으로 찾는다. 제목만으로 병합하지 않는다.
- 같은 SHA-256이면 기존 버전을 돌려준다. 바뀐 원본만 다음 `version_no`를 만든다.
- 버전 행을 커밋한 뒤 S3에 업로드한다. S3 이벤트가 DB 행보다 먼저 도착하지 않게 하려는 것이다. 업로드 실패도 `FAILED/UPLOAD`로 남긴다.
- S3 키: `raw/{course_id}/{common|chapter-N}/{document_id}/v{version_no}/{file_name}`. 키 문자열을 권한 판단에 사용하지 않는다.
- 중복 이벤트는 버전 행 `FOR UPDATE` 잠금으로 `SKIPPED` 처리한다. `RAG_RUN_TIMEOUT_SECONDS`를 넘긴 RUNNING 실행은 FAILED(TIMEOUT)로 바꾼다.
- 실패하면 `FAILED`, `error_stage`, `error_summary`를 남긴다. 활성 버전 재처리가 실패하면 실행 이력에만 남기고 검색은 유지한다.
- 활성화는 자료 행 잠금 아래 한 트랜잭션에서 한다. 청크·벡터의 개수·모델·차원을 검증한 뒤 활성 버전을 교체한다. 늦게 끝난 구버전은 활성화하지 않는다.
- 재처리: 청크 경계가 같으면 `chunk_id`를 보존하고 벡터만 갱신한다. 경계가 바뀌면 INDEX 단계에서 실패시킨다. 과거 인용 ID를 지키려는 것이다. 인덱싱 버전 정책은 아직 없다.

## 4. 청킹

| 유형 | 분할 | 활성화 전 검증 |
| --- | --- | --- |
| LEARNING_MATERIAL(HTML) | `#main-col-body`만 사용. 제목 경로별 절 → 4.1 크기 규칙. 표는 조각마다 열 제목 반복 | 빈 본문 거부 |
| EXAM_GUIDE(PDF) | 목차·머리말·꼬리말 제거, 도메인 > 작업 경로로 분할 | 도메인 4개·작업 14개 |
| SAMPLE_QUESTION(PDF) | 문항당 1청크. 정답·해설은 metadata | 10문항, 단일 7·복수 3, 정답이 선택지에 존재 |

- 토큰 수는 `approx_v1`(한글 2음절 = 1, 영숫자 단어 = 1, 기호 = 1)로 센다.
- 임베딩 입력: 학습 자료·가이드는 제목 + 소제목 경로 + 본문이다. 샘플은 상황 + 질문만 넣는다.

### 4.1 크기 설정과 근거

| 설정 | 값 | 환경 변수 |
| --- | --- | --- |
| 목표 크기 | 400 | `RAG_CHUNK_TARGET_TOKENS` |
| 분할 시작(이 크기를 넘는 절만 분할) | 500 | `RAG_CHUNK_MAX_TOKENS` |
| 중첩 | 최대 50, 앞 조각의 끝 문장 | `RAG_CHUNK_OVERLAP_TOKENS` |
| 짧은 절 병합 기준 | 50 미만 | `RAG_CHUNK_MIN_SECTION_TOKENS` |

LEARNING_MATERIAL과 EXAM_GUIDE의 긴 절에 적용한다. EXAM_GUIDE에는 짧은 절 병합을 적용하지 않는다(도메인·작업 경계 유지). 적용한 값은 `metadata.sizing`에 남는다.

근거:
1. **제목 경로로 먼저 나눈다.** 작성자가 나눈 의미 단위를 쓰고, 크기 규칙은 그 안에서만 작동한다.
2. **목표 400.** AWS 문서는 문단 2~4개(약 300~500토큰)가 개념 하나를 설명한다. 300 이하는 설명이 끊기고, 600 이상은 개념이 섞여 벡터와 인용 범위가 흐려진다.
3. **분할 시작 500.** 목표를 조금 넘는 절까지 자르면 작은 꼬리 조각이 생긴다.
4. **중첩 50, 끝 문장 단위.** 중첩은 긴 절 안쪽 경계에만 필요하고 1~2문장이면 충분하다. 문단 통째로는 50을 넘기 쉬워서 끝 문장만 넘긴다.
5. **50 미만 절 병합.** 제목뿐인 절은 쓸모 있는 벡터가 되지 않는다. 다음 절 앞에 `[제목]`으로 합친다.
6. **근사 토큰은 작게 잡았다.** Titan 토크나이저는 한글을 더 잘게 셀 수 있다(측정 안 함). Titan v2 입력 한도(8,192)는 제약이 아니다.

결과(로컬 16개 문서): 118청크, 최대 478토큰. 확인 방법은 runbook 2절 `cli chunks`.

## 5. 검색 연동 데이터 계약 (확정: 최재우 합의, 검색 구현: 최재우)

이 도메인의 범위는 pgvector 적재까지다. 질문 임베딩, 벡터 검색, 권한·목적 판단, 검색 임계값, 답변 생성은 최재우 담당이다. 검색 쪽이 적재 데이터를 쓸 때 지켜야 할 조건만 여기에 둔다.

검색 대상 청크:

```sql
SELECT c.id AS chunk_id, c.content, c.heading, c.metadata, d.id AS document_id, d.title, d.source_url,
       COALESCE(d.document_type, 'LEARNING_MATERIAL') AS document_type, d.chapter_id, d.section_id,
       1 - (e.embedding <=> :query_vector) AS score
FROM chunk_embeddings e
JOIN document_chunks c ON c.id = e.chunk_id
JOIN document_versions v ON v.id = c.document_version_id AND v.is_active
JOIN documents d ON d.id = v.document_id
JOIN chapters ch ON ch.id = d.chapter_id
WHERE ch.course_id = :course_id
  AND e.model = 'amazon.titan-embed-text-v2:0' AND e.dim = 1024
ORDER BY e.embedding <=> :query_vector
LIMIT :k;
```

- 질문도 같은 모델·차원(`amazon.titan-embed-text-v2:0`, 1024, `normalize=true`)으로 임베딩한다. `model/dim` 조건을 빼면 다른 모델 벡터가 섞일 수 있다.
- `is_active` 버전만 본다. 활성 버전은 항상 `SEARCHABLE`이다(1절).
- `document_type`이 NULL이면 `LEARNING_MATERIAL`로 본다(팀 DDL nullable).
- `EXAM_GUIDE`, `SAMPLE_QUESTION`은 1.1 섹션에 저장되어 있지만 강의 공통 자료다(2절).
- `chunk_id`는 같은 청크 경계의 재처리에서 바뀌지 않는다(3절). 인용 테이블에서 참조해도 된다.

`metadata` 필드:

| 유형 | 필드 |
| --- | --- |
| 공통 | `chunker`, `token_method`, `page` |
| LEARNING_MATERIAL | `heading_path`, `source_url`, `part`/`parts`(긴 절 분할 순번), `merged_headings`(합쳐진 짧은 절 제목), `sizing` |
| EXAM_GUIDE | `heading_path`, `source_url`, `domain_no`, `task_no`, `page_end`, `part`/`parts`, `sizing` |
| SAMPLE_QUESTION | `question_no`, `question_type`, `option_count`, `correct_answers`, `correct_count`, `explanation`, `question_page`, `answer_page`, `source_year`, `usage` |

샘플 문항의 정답·해설은 `content`가 아니라 `metadata`에만 있다. 학생에게 그대로 노출할지는 검색·답변 쪽이 정한다.

청크 크기(`approx_v1` 근사 토큰): 최대 478, 평균 210, 상위 5개 합 2,104. 실제 LLM 토크나이저는 한글을 더 잘게 셀 수 있어 실측이 필요하다.

참고 자료: 이 데이터를 쓰는 검색 서비스 구현은 [search-proposal.md](search-proposal.md)에 있다(별도 PR, 최재우 검토용). 적재 PR에는 포함하지 않는다. 시험 응시 중 여부는 exam 도메인이 판단한다([exam/decisions.md](../exam/decisions.md) 1.4절).

### 5.1 관리자 문서 API

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| `POST` | `/api/admin/documents` | multipart 업로드: `file`, `document_type`, `title`, `chapter_id`, `section_id`, `source_type?`, `course_id?`, `source_url?` |
| `GET` | `/api/admin/documents?course_id=` | 자료 목록과 활성 버전 |
| `GET` | `/api/admin/document-versions/{version_id}` | 단계, 오류, 청크 수, 실행 이력. S3 키는 반환하지 않음 |
| `POST` | `/api/admin/document-versions/{version_id}/reprocess` | 202. 실행 중이면 409 `RUN_IN_PROGRESS` |

- 관리자 인증은 공통 인증 담당(한지연) 영역이다. 라우터의 `get_admin_user_id`가 연동 지점이며, 연동 전에는 모든 요청을 401 `RAG_AUTH_NOT_CONFIGURED`로 거부한다. develop 병합 후 `get_current_user`로 사용자를 받아 ADMIN이 아니면 403으로 거부하도록 바꾼다.
- 오류는 팀 공통 예외 처리를 따른다([architecture.md](../architecture.md) "오류 정의와 공통 예외 처리"). `app/domains/rag/errors.py`의 `RagErrorCode`로 `AppException`을 던지면 공통 핸들러가 `{"code","message"}`로 응답한다.
- 수집 예외(`IngestionError`)는 `AppException`을 상속한다. 응답에는 오류 코드의 고정 메시지만 나간다. 버전 번호, 파일 크기 같은 요청별 사유는 예외 문자열(`detail`)에 담아 CLI 출력과 로그에만 남긴다.
- 입력 형식 검증(422)은 FastAPI 기본 응답을 쓴다.

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `RAG_AUTH_NOT_CONFIGURED` | 401 | 관리자 인증 연동 전 모든 관리자 API 요청(임시) |
| `RAG_INVALID_DOCUMENT_TYPE` | 400 | `document_type`이 허용 값이 아님 |
| `RAG_INVALID_SOURCE_TYPE` | 400 | `source_type`이 허용 값이 아님 |
| `RAG_TITLE_REQUIRED` | 400 | 제목이 비어 있음 |
| `RAG_INVALID_SCOPE` | 400 | 단원·섹션이 없거나, 단원이 강의에 또는 섹션이 단원에 속하지 않음 |
| `RAG_INVALID_SOURCE_URL` | 400 | `source_url`이 https가 아님 |
| `RAG_FILE_EMPTY` | 400 | 빈 파일 |
| `RAG_FILE_TOO_LARGE` | 413 | `RAG_MAX_UPLOAD_BYTES` 초과 |
| `RAG_DOCUMENT_SCOPE_CONFLICT` | 409 | 같은 문서가 다른 유형이나 범위로 이미 등록됨 |
| `RAG_COURSE_NOT_FOUND` | 404 | 강의가 없음(`course_id` 또는 `RAG_COURSE_CODE`) |
| `RAG_VERSION_NOT_FOUND` | 404 | 문서 버전이 없음 |
| `RAG_RUN_IN_PROGRESS` | 409 | 같은 버전의 처리가 실행 중인데 재처리 요청 |
| `RAG_UPLOAD_FAILED` | 502 | S3(또는 로컬 저장소) 업로드 실패. 버전은 `FAILED/UPLOAD`로 남음 |
| `RAG_INVALID_MANIFEST` | - | CLI 전용. manifest 항목 오류 |

## 6. 임베딩 (확정: 최재우 합의, H-2)

`amazon.titan-embed-text-v2:0`, 1024차원(`vector(1024)`), `normalize=true`(코사인 = 내적), ap-northeast-2.

선택 이유:
1. Bedrock 기본 모델이라 마켓플레이스 구독 없이 `bedrock:InvokeModel`만 있으면 된다.
2. 서울 리전에서 실제 호출해 1024차원, 노름 1.0 벡터를 확인했다(2026-12-21).
3. 입력 한도가 8,192토큰이다. 비교 후보 `cohere.embed-multilingual-v3`는 512토큰이라 근사 오차가 크면 긴 청크 끝이 잘릴 수 있다.
4. 차원을 256·512·1024 중 고를 수 있다. 품질을 우선해 1024를 택했다. 비용이 문제가 되면 512로 낮출 수 있다(전체 재임베딩 필요).
5. 다국어 모델이라 한국어 문서와 질문을 지원한다. 입력 단가도 Cohere보다 낮다(확정 전 요금표 재확인).

적재 검증(`cli verify`, 2026-12-21): 활성 16개 버전 모두 청크 수와 Titan 벡터 수가 일치했다(118/118). manifest probe 14개로 유사도 조회한 결과 학습 자료 안에서 Hit@5 13/14(1위 12건), 전체 유형 대상이면 12/14다(샘플 문항이 상위를 차지). 관련 질문의 1위 점수는 0.33~0.71, 범위 밖 질문은 0.17~0.21이었다. 임계값 후보 0.25는 검색 담당(최재우)에게 참고로 전달한다. 다른 모델과 비교하지 않았다(평가셋 확대 후 비교).

운영 규칙:
- 문서와 질문에 같은 모델·차원을 쓴다. 검색은 `chunk_embeddings.model/dim`이 현재 설정과 같은 행만 본다. 대체 모델로 자동 전환하지 않는다.
- 모델이나 차원을 바꾸면 전체 재임베딩이 필요하다. 차원이 바뀌면 컬럼 타입도 바꾼다.
- `hash` 백엔드(`local-hash-v1`)는 테스트용 어휘 해시 벡터다. 이 백엔드로 낸 평가 수치는 품질 지표가 아니다.

## 7. 합의 필요 항목

| 대상 | 사안 | 권장안 | 우선순위 |
| --- | --- | --- | --- |
| 최재우 | 검색 호출 방식과 데이터 전달 | 데이터 계약(5장)과 임베딩(6장)은 확정. 같은 서버이므로 HTTP 내부 API 대신 파이썬 호출. 데이터는 팀 공유 DB 적재 또는 RAG 4개 테이블 `pg_dump`로 전달 | 즉시 |
| 한지연 | 관리자 인증 연동 | `rag/router.py`의 `get_admin_user_id` 본문을 공통 ADMIN 역할 검사로 교체. 그 전까지 관리자 API는 401 | 개발 중 |
| 한지연 | S3 키 규칙 | 3절의 `raw/{course_id}/{common\|chapter-N}/{document_id}/v{version_no}/{file_name}` 채택 | 개발 중 |
| 한지연 | S3·Lambda·IAM·VPC·비밀 주입 | `raw/` ObjectCreated → `app.domains.rag.lambda_handler.handler`. 권한은 `s3:GetObject`(raw/*), `bedrock:InvokeModel`, RDS 보안 그룹 인바운드. 비밀은 Secrets Manager. 개인 AWS 계정에서 S3 → Lambda(VPC) → Bedrock(VPC 엔드포인트) → RDS 경로로 16건 처리를 확인했다(2026-12-21). 팀 계정 배포와 Secrets Manager 전환이 남았다. Terraform 초안은 별도로 전달한다 | 개발 중 |

## 8. 권장 개선 (미구현)

- 인덱싱 버전 정책(`index_version`): 과거 인용을 보존한 채 재청킹
- `processing_runs`에 단계별 소요 시간 기록
- 운영 업로드를 S3 presigned URL로 전환
