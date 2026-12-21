# 검색 서비스 (최재우 검토용)

작성: 김규연 · 상태: 구현(별도 PR), 담당·채택 여부는 최재우와 협의

적재 데이터를 권한·범위 검사 후 벡터로 찾는 검색 서비스다. 이슈 #5 범위(적재까지) 밖이므로 RAG 적재 PR과 분리했다. 검색을 RAG 쪽에서 제공할지, 최재우가 가져가 고칠지는 협의로 정한다. 적재 데이터를 쓸 때 지켜야 할 조건은 [decisions.md](decisions.md) 5절에 있다.

## 1. 호출 방식

같은 FastAPI 프로세스 안에서 파이썬 함수로 부른다. HTTP 내부 API(`/api/internal/*`)와 서비스 토큰은 없다.

```python
from app.domains.rag.search_service import SearchQuery, SearchService, SearchError

service = SearchService(get_session_factory(), build_embedder(get_settings()))
outcome = service.search(
    SearchQuery(course_id=1, purpose="LEARN", query="IAM에서 최소 권한을 적용하려면?", chapter_id=2),
    user_id=current_user_id,   # 호출 측이 인증을 마친 사용자
    caller="tutor-agent",      # 호출 서비스 이름. GENERATION_EXAMPLE은 question-generator만
)
```

- 호출 측은 인증된 사용자 id만 넘긴다. 역할·수강·진도·시험 응시 여부는 서비스가 DB에서 다시 확인한다.
- `top_k`를 생략하면 5, 최대 20이다.
- `section_id`를 주면 그 섹션으로 좁힌다. 이때 `chapter_id`도 필요하다.

반환값 `SearchOutcome`:

| 필드 | 내용 |
| --- | --- |
| `status` | `OK` 또는 `NO_EVIDENCE`(결과 없음 또는 모두 하한 미만) |
| `results` | `SearchHit` 목록: `document_id`, `document_version_id`, `chunk_id`, `chapter_id`, `section_id`, `document_type`, `title`, `heading`, `content`, `score`, `source_url`, `page`, `example` |
| `model` | 질문 임베딩 모델 |
| `latency_ms` | 처리 시간 |

시험 가이드·샘플 문항 결과는 `chapter_id`, `section_id`가 `None`이다(1.1은 저장 위치일 뿐). `example`(정답·해설)은 `GENERATION_EXAMPLE`에만 채운다.

## 2. 목적별 규칙

| purpose | 자료 | 학생 범위 | 관리자·담당 강사 | 시험 중 | 호출자 |
| --- | --- | --- | --- | --- | --- |
| EXAM_INFO | EXAM_GUIDE | 강의 공통 | 강의 공통 | 허용 | 제한 없음 |
| LEARN | LEARNING_MATERIAL | 완료 단원 + 현재 단원(`chapter_id`) | `chapter_id`를 주면 그 단원, 없으면 전체 | 허용(정답 차단은 하네스 EXAM-ANSWER) | 제한 없음 |
| PRACTICE_EVIDENCE | LEARNING_MATERIAL | 완료 단원만 | 제한 없음 | 거부 | 제한 없음 |
| GENERATION_EXAMPLE | SAMPLE_QUESTION | 강의 공통 | 강의 공통 | 거부 | `question-generator`만 |

- 접근 조건: 학생은 수강 등록 필수, 강사는 자기 강의만, 관리자는 전체.
- 시험 응시 중 판단은 exam 도메인의 `is_exam_in_progress(session, user_id)`를 쓴다(`exam_sessions.status = 'IN_PROGRESS'`이고 만료 전).
- 학생 LEARN에서 완료 단원이 없고 `chapter_id`도 없으면 `INVALID_SCOPE`다.

## 3. 오류

`SearchError.code`로 분기한다. HTTP로 노출할 때의 상태 코드는 호출 측이 정한다(팀 공통 오류 형식 협의 중).

| 코드 | 상황 |
| --- | --- |
| `INVALID_PURPOSE` | 없는 purpose |
| `INVALID_QUERY` | 빈 질문 |
| `PURPOSE_NOT_ALLOWED` | 허용되지 않은 호출자의 `GENERATION_EXAMPLE` |
| `USER_NOT_ALLOWED` | 사용자 없음, 비활성 계정, 허용되지 않은 역할 |
| `COURSE_NOT_FOUND` | 없는 강의 |
| `NOT_ENROLLED` | 수강 등록하지 않은 강의 |
| `NOT_COURSE_INSTRUCTOR` | 강사가 자기 강의가 아닌 강의를 검색 |
| `INVALID_SCOPE` | 강의·단원·섹션 소속 불일치, 학생 LEARN에 범위 없음 |
| `EXAM_IN_PROGRESS` | 시험 중 출제 근거·예시 요청 |
| `CHAPTER_NOT_COMPLETED` | 학생의 미완료 단원 출제 근거 요청 |
| `EMBEDDING_UNAVAILABLE` | 질문 임베딩 장애. 빈 결과로 숨기지 않는다 |

## 4. 설정

공통 설정과 분리된 `RAG_SEARCH_` 환경 변수다(`app/domains/rag/search_settings.py`).

| 변수 | 기본값 | 근거 |
| --- | --- | --- |
| `RAG_SEARCH_MIN_SCORE` | 0.25 | Titan v2 실측: 관련 질문 1위 0.33~0.71, 범위 밖 0.17~0.21(decisions.md 6절). 평가 문항이 14개라 확정값 아님 |
| `RAG_SEARCH_DEFAULT_TOP_K` | 5 | |
| `RAG_SEARCH_MAX_TOP_K` | 20 | |
| `RAG_SEARCH_HNSW_EF_SEARCH` | 100 | HNSW 탐색 후보 수. top_k보다 커야 한다 |

청크 크기(`approx_v1`): 최대 478, 평균 210, 상위 5개 합 2,104. 실제 LLM 토크나이저로는 더 클 수 있다. 프롬프트 예산(5개 합 2,500 이하)을 넘으면 `top_k`를 줄이거나 청크 목표 크기를 낮춰 재적재한다.

## 5. 파일과 검증

| 파일 | 역할 |
| --- | --- |
| `app/domains/rag/search_service.py` | 권한·범위 검사, 질문 임베딩, 벡터 조회, 결과 변환 |
| `app/domains/rag/search_policy.py` | 목적별 규칙 |
| `app/domains/rag/search_repository.py` | 사용자·수강·진도 조회 |
| `app/domains/rag/search_settings.py` | `RAG_SEARCH_*` 설정 |
| `app/domains/exam/service.py`, `repository.py` | `is_exam_in_progress` |
| `tests/rag/test_search.py` | 테스트 11개 |

- 테스트는 `hash` 임베딩으로 권한·범위·격리·임계값·장애 처리를 검증한다. 검색 품질은 검증하지 않는다.
- 로컬 Titan 데이터 수동 확인(2026-12-21): "DB 장애 시 대기 인스턴스로 전환하려면?"은 RDS Multi-AZ가 1위(0.32), "김치찌개 레시피"는 `NO_EVIDENCE`, "시험 영역별 비중은?"은 시험 가이드(0.28).
- 질문 원문은 로그에 남기지 않는다(길이만 기록).
