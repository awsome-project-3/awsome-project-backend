# 튜터(에이전트) 도메인 설계 결정

담당 최재우. LangGraph 플랫폼 에이전트의 그래프·노드·HITL 담당.

## 책임 경계

기준: **LangGraph 그래프와 튜터·문제 풀이·이의신청 API는 tutor, DB 스키마·공통 권한·화면·MCP 서버는 백엔드.**

| 구분 | tutor (최재우) | 백엔드 (한지연) | RAG (김규연) |
| --- | --- | --- | --- |
| 튜터 질의응답 | 그래프, 노드, 프롬프트, 체크포인터, 대화·메시지 API | 학습하기 화면 | 청크 검색 함수 |
| 문제 출제 (객관식) | 출제 노드 (근거 청크로 문제·선택지 4개 생성), 출제·풀이·채점 API | AI가 질문하기 화면 | 출제 근거 청크 |
| 이의신청 | AI 재검토 노드, `interrupt()`·재개, 승인 시 정정 도구 1회 호출, 이의신청·강사 결정·문항 정정 API | 강사 승인함과 관리자 정정 화면, 성적 정정 MCP 도구 | - |
| 내가 설명해 보기 | 빠진 개념 판정 노드 | 화면, 약점 단원 표시 | 근거 청크 |
| MCP 도구 | AWS 공식 문서 검색 연결, 그래프에서 도구 호출 | 학습 이력 조회·성적 정정 MCP 서버 | - |

- 그래프는 HTTP 요청을 직접 받지 않음. API 서비스 계층이 아래 진입 함수를 호출
- 단원·진도 API(#2)는 `learning` 도메인에 배치
- 그래프의 LLM 호출은 모두 [harness](../harness/decisions.md)의 관문 함수 경유. LiteLLM 직접 호출 금지
- 테이블 정의·마이그레이션은 백엔드 담당. 그래프는 MCP 도구 또는 담당 도메인의 공개 서비스로 데이터 접근

## 담당 작업

| 작업 번호 | 작업 | 요구사항 |
| --- | --- | --- |
| T-33 | 공개 MCP 연결 (AWS Documentation MCP) | A-3 |
| T-34 | LangGraph 그래프 골격 + PostgreSQL 체크포인터 | A-1, A-5 |
| T-35 | 출제 노드 (객관식, 근거 청크와 함께 저장) | 3장(4) |
| T-36 | 이의신청 HITL: 재평가 → `interrupt()` → 승인 시에만 정정 도구 1회 | A-4 |
| T-39 | "내가 설명해 보기" 노드 (빠진 개념 + 근거, 약점 단원 반영) | A-1 |
| T-62 | 파드 교체 후 HITL 재개 검증 (이의신청, 차단 신고) | A-5 |

## 결정 사항

- 문제 형식은 **객관식 4지선다** (ERD 확정본 기준). 채점은 정답 선택지 비교라 LLM 불필요, 답안 제출 API에서 처리
- 이의신청 흐름: 학생 신청 → AI 재검토 → **강사**가 검토·승인 → **관리자**가 승인 내역을 확인하고 저장된 문항의 정답·해설 정정
- `thread_id`는 `tutor_threads.id`(uuid)와 동일. 이의신청·차단 신고 HITL은 각 행의 `hitl_thread_id` 사용
- 체크포인터는 PostgreSQL (파드 재시작 후 같은 `thread_id`로 재개)
- 근거 청크가 없거나 유사도 기준 미달이면 "자료에서 찾지 못했다"로 응답
- 튜터 검색 범위는 완료한 단원과 현재 단원. 질문마다 `chapter_id`, `section_id`를 필수로 전달하며 검색에는 `chapter_id`만 사용
- 모의시험 중에는 학습 자료와 AWS 문서를 검색하지 않고 응시 방법만 답변. 안내 내용은 `exam_prompt.md`이며 [모의시험 설계](../exam/decisions.md)가 바뀌면 함께 수정. `EXAM-SCOPE` 규칙을 끄면 평소처럼 답변
- 잠긴 섹션에서는 질문 거부. 잠금 규칙은 [학습 진도 설계](../learning/decisions.md#진도-규칙) 기준. 모의시험 중에는 전 단원에서 출제되므로 확인 제외
- 완료한 단원은 RAG 검색 서비스가 `chapter_progress`의 `COMPLETED` 상태로 확인
- 체크포인터는 이의신청·차단 신고 HITL 구현 때 추가. 대화 기록은 `tutor_messages`에서 조회
- 수강 여부(`enrollments`)와 응시 상태(`exam_sessions`)는 담당 도메인의 공개 서비스가 없어 튜터 리포지토리에서 직접 조회. 서비스가 생기면 교체
- 임베딩은 Bedrock `amazon.titan-embed-text-v2:0`, 1024차원, 정규화 사용, 코사인 유사도. 학습 자료 저장과 질문 검색에 같은 값 사용

## 로컬 실행 준비

| 용도 | 서비스 | 필요한 설정 |
| --- | --- | --- |
| 학습 자료 검색 | Bedrock Titan | `aws login`, `RAG_EMBEDDING_BACKEND=bedrock` |
| 답변 작성·검사 | OpenAI | `OPENAI_API_KEY`, DB `model_settings`의 모델 |

- `RAG_EMBEDDING_BACKEND` 기본값 `hash`는 테스트용. Titan으로 적재한 학습 자료를 찾지 못해 AWS 공식 문서로 답변
- `.env`는 `uvicorn app.main:app --env-file .env`로 실행해야 적용
- `aws login` 인증을 읽으려면 `botocore[crt]` 필요. `requirements.txt`에 추가했으므로 다시 설치
- `model_settings`가 비어 있으면 튜터가 500 오류로 실패. DB를 새로 만들면 아래 초기값 등록

```sql
INSERT INTO model_settings (feature, primary_model, learner_daily_limit, daily_budget_usd, updated_by)
SELECT f.feature, f.model, 50, 10.00,
       (SELECT min(u.id) FROM users u JOIN roles r ON r.id = u.role_id WHERE r.code = 'ADMIN')
FROM (VALUES ('TUTOR', 'openai/gpt-5.6-luna'), ('JUDGE', 'openai/gpt-5.4-mini')) AS f(feature, model)
ON CONFLICT (feature) DO NOTHING;
```

| 화면 문구 | 확인할 것 |
| --- | --- |
| 요청을 처리하지 못했습니다 | AWS 로그인 만료, `botocore[crt]` 설치, `model_settings` 초기값, 백엔드 실행 여부 |
| 답변을 만들지 못했습니다 | `OPENAI_API_KEY` 입력 여부 |

## MCP 도구

MCP(Model Context Protocol)는 AI 에이전트가 외부 기능을 호출하는 표준 방식. 튜터 그래프에서 사용하는 도구는 3개.

| 도구 | 하는 일 | 사용 시점 | 서버 담당 |
| --- | --- | --- | --- |
| AWS 공식 문서 검색 (AWS Documentation MCP) | AWS 공식 문서를 검색해 제목·주소·요약 반환 | 학습 자료에 근거가 없거나, 답변이 학습 자료를 인용하지 못했거나, 검색이 실패했을 때 | AWS 공개 서버, 연결은 최재우 (T-33) |
| 학습 이력 조회 | 학생의 완료 단원, 풀이 결과 조회 | 튜터 검색 범위와 약점 단원 확인 | 한지연 (T-31) |
| 성적 정정 | 이의신청 신청자의 풀이 결과 수정 | 강사가 이의신청을 승인했을 때 1회 | 한지연 (T-32) |

- AWS 공식 문서 검색 결과는 제목과 한 줄 요약이라 보조 자료로 사용. 본문 앞부분을 읽는 방식은 시험 질문 6개 중 1~2개만 개선되고 질문마다 약 1,900토큰이 늘어 제외
- AWS 공식 문서 검색은 질문마다 약 3초가 걸려(2026-12-22 측정) 학습 자료로 답할 수 없을 때만 실행
- 질문과 조금만 관련된 학습 자료가 검색되면 답변이 "찾지 못했습니다"로 끝남. 인용한 자료가 없으면 AWS 공식 문서로 한 번만 다시 답변. 이때 모델을 두 번 호출
- AWS 공식 문서 검색은 `search_aws_docs(query, limit)`로 호출. AWS 계정과 키 불필요
- MCP 서버는 API 서버 안에서 하위 프로세스로 실행. 배포 환경에서 외부 HTTPS 통신 필요
- 검색어가 AWS로 전송되므로 개인정보 마스킹 후 호출
- 검색 실패 시 `AwsDocsError` 발생. 학습 자료 검색이 정상이었다면 근거 없음으로 응답

## 오류 코드

공통 형식과 추가 절차는 [아키텍처 문서](../architecture.md#오류-정의와-공통-예외-처리), 로그인·역할 오류는 [인증·인가 설계](../auth/decisions.md#공통-예외-처리) 기준. 정의 위치는 `app/domains/tutor/errors.py`.

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `TUTOR_INVALID_REQUEST` | 422 | 입력 검증 실패. 입력값을 제외한 필드별 `detail` 포함 |
| `TUTOR_NOT_ENROLLED` | 403 | 수강 중인 강의가 아님 |
| `TUTOR_CONVERSATION_NOT_FOUND` | 404 | 대화 없음 |
| `TUTOR_CONVERSATION_FORBIDDEN` | 403 | 본인의 대화가 아님 |
| `TUTOR_INVALID_SCOPE` | 400 | 단원에 속하지 않은 섹션이거나 검색 API가 강의·단원 조합을 거부 |
| `TUTOR_SECTION_LOCKED` | 403 | 학습 순서상 아직 열리지 않은 섹션에서 질문 |
| `TUTOR_UNAVAILABLE` | 503 | 모델 호출 실패 또는 두 검색 모두 실패 |

## 연동 규격 (초안, 백엔드 확인 필요)

### 튜터 질의응답

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| `POST` | `/api/tutor-conversations` | 대화 시작. 요청 `course_id` |
| `POST` | `/api/tutor-conversations/{conversation_id}/messages` | 질문 전송. 요청 `chapter_id`, `section_id`, `content`(1~2,000자) |
| `GET` | `/api/tutor-conversations/{conversation_id}/messages` | 대화 기록 조회 |

질문 처리 순서

1. `check_question`으로 하루 한도, 개인정보 마스킹, 인젝션 검사. 외부 검색 전에 실행
2. 지금 질문과 직전 질문을 붙인 질문으로 학습 자료 검색. 근거가 없거나 실패하면 AWS 공식 문서 검색. 모두 실패하면 `503`
3. 근거가 없으면 모델을 호출하지 않고 "학습 자료에서 찾지 못했습니다." 응답
4. `guarded_completion`으로 답변 생성과 검사. 직전 질문·답변 1회분을 함께 전달하고 차단된 메시지는 제외
5. 학습 자료를 인용하지 않은 답변이면 AWS 공식 문서를 검색해 4번을 한 번만 다시 실행. 검색 결과가 없으면 첫 답변 유지
6. 답변에 인용된 자료만 본문 끝에 "참고 자료"로 추가. 학습 자료 청크는 `message_citations`에 저장
7. `answer_source`로 인용 출처 제공. 학습 자료는 `MATERIAL`, AWS 공식 문서는 `AWS_DOCS`, 인용이 없으면 `null`. `message_citations`와 근거 목록으로 구분하므로 컬럼 추가 없음

- 차단된 질문도 `201` 응답. `harness_result`가 `BLOCKED`이고 `content`는 안내 문구, `harness_event_id`는 차단 신고에 사용
- 응시 상태는 질문마다 서버에서 다시 확인
- 답변 실패 시 질문도 저장하지 않음
- 질문의 전화번호와 이메일은 `PII-MASK` 규칙과 관계없이 가린 뒤 저장
- 대화 기록의 차단된 답변에도 `harness_event_id`, `rule_code` 제공. 이미 신고했으면 `block_report_id`로 결과 조회

### 학습 자료 검색

- RAG 검색 서비스(`SearchService`)를 같은 서버에서 파이썬으로 호출. `purpose="LEARN"`, 호출자 `tutor-agent`, 상위 5개
- 직전 질문이 있으면 지금 질문과 "직전 질문 + 지금 질문"으로 두 번 동시에 검색해 결과를 합침. "더 쉽게 설명해 줘"처럼 주제가 없는 질문은 단독으로 검색하면 자료를 찾지 못하고, 붙인 것만 검색하면 주제를 바꾼 질문이 이전 주제로 검색됨. AWS 공식 문서 검색도 같은 방식
- 질문 임베딩 호출이 끝날 때까지 기다리는 방식이라 별도 스레드에서 실행해 다른 요청을 막지 않음
- 임베딩 장애 등 검색 실패는 AWS 공식 문서만으로 답변. 둘 다 실패하면 `TUTOR_UNAVAILABLE`
- 검색 범위 거부는 `TUTOR_INVALID_SCOPE`로 응답

### 문제 출제

```python
async def generate_questions(chapter_id: int, count: int, request_id: str) -> list[GeneratedQuestion]: ...
```

`GeneratedQuestion`: `stem`, `explanation`, `options`(4개, `label`·`body`·`is_correct`), `source_chunk_ids`, `generated_model`. 저장은 출제 API에서 처리.

### 이의신청 HITL

```python
async def start_appeal(appeal_id: int, request_id: str) -> AppealStatus: ...
async def resume_appeal(appeal_id: int, decision: str, reason: str, corrected_answer: str | None) -> AppealStatus: ...
```

- `start_appeal`: AI 재검토 의견 기록 후 `interrupt()`, 상태 `WAITING_INSTRUCTOR`
- `resume_appeal`: 강사 결정으로 재개. `APPROVE`면 성적 정정 MCP 도구를 신청 ID로 1회 호출한 뒤 상태 `WAITING_ADMIN_FIX`, `REJECT`면 도구 호출 없이 상태 `REJECTED`
- 관리자의 문항 정정은 그래프 밖 문항 정정 API에서 처리. `ai_question_revisions`에 이력을 남기고 상태 `RESOLVED`

## 확인 필요

- 성적 정정 MCP 도구의 정정 범위: 신청자의 풀이 결과(`practice_answers`)만 정정하고 문항은 관리자가 정정하는 안
