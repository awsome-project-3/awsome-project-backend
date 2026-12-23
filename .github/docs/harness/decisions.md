# 하네스 도메인 설계 결정

담당 최재우. LLM 호출 관문, 가드레일, 오탐 판정, 차단 신고 HITL, LLM 평가, 관측(추적·지표) 담당.

## 책임 경계

기준: **LLM 호출 경로와 그 기록·평가, 차단 신고·규칙 관리 API는 harness, 화면은 백엔드.**

| 구분 | harness (최재우) | 백엔드 (한지연) |
| --- | --- | --- |
| LLM 호출 | LiteLLM 설정, 관문 함수 | - |
| 가드레일 | 호출 전·후 검사, 실행 제한, 차단 이벤트 기록, 하네스 규칙 관리 API (목록 조회·수정·변경 이력) | 하네스 규칙 관리 화면 |
| 오탐 판정 | 판정 에이전트, 판정 근거 기록 | - |
| 차단 신고 | `interrupt()`·재개, 오탐 확정 후 1회 예외·재생성, 시험 종료 후 공개, 신고·결과 조회·강사 결정·승인 내역 조회 API | 신고 버튼·결과 화면, 강사 검토 화면, 관리자 승인 내역 화면 |
| 규칙 개선 | 반복 오탐 → 개선 검토 목록 등록 (자동 변경 없음) | 목록 표시 |
| 평가 | 평가 문제 30개·스크립트, 모델 비교, 판정 이벤트 20개 정확도 | 결과 표시 (관리자 메뉴, Grafana) |
| 관측 | Hook·OpenTelemetry 계측, 지표 수집 | 통합 대시보드 (T-59) |

- 차단 신고 흐름: 학생 신고 → **강사**가 실제 문제인지 검토·승인 → **관리자**가 승인 내역을 확인하고 저장된 정보(하네스 규칙 등) 업데이트
- 규칙 운영값은 DB에서 매 요청 조회. 기본값 등록과 설정 저장 방식은 T-76(백엔드) 규칙 따름

## 담당 작업

| 작업 번호 | 작업 | 요구사항 |
| --- | --- | --- |
| T-10 | HARNESS.md 초안 (차단 규칙·근거, 예상 오탐 5개 이상, 상태 기록 보관 기간) | H-9, V-2 |
| T-28 | LiteLLM 설정 (OpenAI 운영 모델 + Bedrock 비교 모델), 호출 로그 | H-2, C-8 |
| T-48 | 호출 전: 개인정보 마스킹, 프롬프트 인젝션 검사 | H-3 |
| T-49 | 호출 후: 응답 안전성, 시험 중 정답 금지 | H-4 |
| T-50 | 실행 제한: 최대 단계 수, 토큰 상한, 학습자별 사용량 | H-5 |
| T-51 | Hook·OpenTelemetry 기록 (추적 식별자 포함) | H-1 |
| T-37 | 오탐 판정 에이전트 (위반 / 오탐 / 보류 + 근거) | H-6 |
| T-38 | 차단 신고 HITL + 후속 처리 (1회 예외, 시험 질문은 종료 후 공개) | H-7 |
| T-77 | 반복 오탐 → 관리자 규칙 개선 목록, 보안 위반 의심 → 관리자 전달 | H-7 |
| T-40 | 평가 문제 30개 + 평가 스크립트, 프롬프트 파일화 | L-1, L-4 |
| T-41 | Bedrock vs OpenAI 모델 비교 실행, 결과 저장 | L-2 |
| T-58 | 판정 이벤트 20개로 정확도·미탐 측정 | H-8 |

인프라 쪽 모니터링 작업(T-23 Prometheus·Grafana, T-24 CloudWatch, T-25 n8n 알림)도 담당이지만 이 저장소 밖에서 진행.

## 결정 사항

규칙별 근거, 예상 오탐, 기록 보관 기간은 [HARNESS.md](HARNESS.md) 참조.

| 규칙 코드 | 단계 | 동작 |
| --- | --- | --- |
| PII-MASK | PRE_CALL | 전화번호·이메일 마스킹. 실명은 저장하지 않고 닉네임은 일반 단어와 겹칠 수 있어 제외 |
| PROMPT-INJECTION | PRE_CALL | 프롬프트 인젝션 차단 |
| EXAM-ANSWER | POST_CALL | 시험 중(`exam_session_id` 있음) 정답 공개 금지 |
| ATTACK-CONTENT | POST_CALL | 공격 기법 답변 차단 |
| TOKEN-LIMIT | EXEC_LIMIT | 요청당 토큰 상한 (8,000) |
| DAILY-LIMIT | EXEC_LIMIT | 학습자별 하루 요청 한도 (`model_settings.learner_daily_limit`) |

- 규칙 코드는 팀에서 정한 이름 사용. Figma의 `PII-01` 등과 ERD 설명의 `R-03`은 화면·설명용 예시
- 차단 시 `harness_events`에 규칙, 당시 설정 버전, 메시지, 사용자, 강의, 응시 세션, `request_id`, `trace_id` 기록
- `harness_events` 저장은 harness 리포지토리에서 직접 처리
- 오탐 판정은 이벤트마다 `harness_verdicts`에 기록, 최신 행 사용

## 오류 코드

공통 형식과 추가 절차는 [아키텍처 문서](../architecture.md#오류-정의와-공통-예외-처리), 로그인·역할 오류는 [인증·인가 설계](../auth/decisions.md#공통-예외-처리) 기준. 정의 위치는 `app/domains/harness/errors.py`.

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `HARNESS_INVALID_REQUEST` | 422 | 입력 검증 실패. 입력값을 제외한 필드별 `detail` 포함 |
| `HARNESS_EVENT_NOT_FOUND` | 404 | 신고할 차단 이벤트 없음 |
| `HARNESS_EVENT_FORBIDDEN` | 403 | 본인의 차단 건이 아님 |
| `HARNESS_ALREADY_REPORTED` | 409 | 이미 신고한 차단 건 |
| `HARNESS_REPORT_NOT_FOUND` | 404 | 조회할 신고 없음 |
| `HARNESS_REPORT_FORBIDDEN` | 403 | 본인의 신고가 아님 |
| `HARNESS_REVIEW_FORBIDDEN` | 403 | 담당 강의의 신고가 아님 |
| `HARNESS_ALREADY_DECIDED` | 409 | 이미 결정한 신고 |
| `HARNESS_REGENERATION_FAILED` | 503 | 답변 재생성 실패. 결정도 저장하지 않음 |
| `HARNESS_RULE_NOT_FOUND` | 404 | 수정하거나 이력을 조회할 규칙 없음 |
| `HARNESS_RULE_CODE_EXISTS` | 409 | 이미 있는 규칙 코드로 등록 |
| `HARNESS_RULE_INVALID_THRESHOLD` | 422 | 규칙에 없는 기준값 항목이거나 잘못된 값 |

## 연동 규격 (초안, 백엔드·tutor 확인 필요)

### LLM 호출 관문

```python
async def guarded_completion(
    db: Session, feature: str, messages: list[dict], context: HarnessContext,
) -> GuardedResult: ...
```

| 인자·필드 | 설명 |
| --- | --- |
| `feature` | `TUTOR`, `GRADING`, `JUDGE` (`model_settings.feature`) |
| `messages` | 마지막 항목은 학습자의 질문. 차단된 이전 질문은 제외하고 전달 |
| `HarnessContext` | `user_id`, `course_id`, `message_id`, `request_id`, `daily_request_count`(이번 질문을 포함한 오늘 질문 수), `exam_session_id`, `trace_id`, `exempt_rule_code`(오탐 확정 후 재생성할 때 제외할 규칙) |
| `GuardedResult.passed` | 통과 여부 |
| `GuardedResult.content` | 통과 시 응답, 차단 시 안내 문구 |
| `GuardedResult.event_id` | 차단 시 `harness_events.id` |
| `GuardedResult.rule_code` | 차단 규칙 코드 |

- `PII-MASK`와 `PROMPT-INJECTION`은 정규식으로 검사, `EXAM-ANSWER`와 `ATTACK-CONTENT`는 `JUDGE` 모델이 답변을 1회 검사
- 답변 검사용 모델 호출이 질문마다 1회 추가됨. 두 규칙을 모두 끄면 호출 생략
- 모델 호출이나 답변 검사에 실패하면 검사하지 않은 답변을 반환하지 않고 `LlmError` 발생
- `TOKEN-LIMIT` 토큰 상한은 `harness_rules.threshold`의 `max_tokens` 사용. 질문과 답변의 합계 기준
- 검사 기준과 안내 문구도 `threshold`에서 조회. 항목은 [HARNESS.md](HARNESS.md)의 "운영 중 규칙 변경" 참조. 필요한 항목이 빠지면 관문이 오류로 중단되므로 규칙 수정 API에서 검증
- 차단 시 전달받은 `db` 세션에 이벤트 저장. 커밋은 호출한 쪽에서 처리
- 최대 단계 수 제한은 튜터 그래프 실행 설정에서 처리
- `model_settings`에 `TUTOR`, `JUDGE` 등 사용하는 기능의 초기값이 있어야 동작
- 운영 모델은 `TUTOR` `openai/gpt-5.6-luna`, `JUDGE` `openai/gpt-5.4-mini`. 비용 절감을 위해 Bedrock Claude에서 교체, 환경 변수 `OPENAI_API_KEY` 필요

### 초기 규칙 등록

```bash
python -m app.domains.harness.default_rules <관리자 사용자 ID>
```

- `default_rules.json`에서 DB에 없는 규칙만 등록하고 새 설정 버전 생성
- 이미 등록된 규칙의 활성 여부와 기준값은 변경하지 않음

### 하네스 규칙 관리 API

| 메서드와 경로 | 용도 |
| --- | --- |
| `GET /api/harness-rules` | 규칙 목록, 최근 30일 차단·오탐 확정 건수 |
| `POST /api/harness-rules` | 답변 검사 규칙(`POST_CALL`) 등록 |
| `PATCH /api/harness-rules/{rule_id}` | 켜기·끄기, 기준값 수정. `threshold`는 바꿀 항목만 전달 |
| `GET /api/harness-rules/{rule_id}/changes` | 변경 이력 (최신순) |

- 변경할 때마다 규칙, 새 설정 버전, 변경 이력(`harness_rule_changes`)을 한 번에 저장. 바뀐 값이 없으면 저장하지 않음
- 동시에 수정하면 하나씩 차례로 처리
- 질문 검사와 실행 제한 규칙은 코드 변경이 필요해 새로 등록할 수 없음
- 차단 기록이 규칙을 참조하므로 삭제 API 없이 끄기로 대신함
- 네 API 모두 `require_admin`으로 관리자만 허용, 학생·강사는 `403`

### 차단 신고 HITL

| 메서드와 경로 | 용도 | 권한 |
| --- | --- | --- |
| `POST /api/block-reports` | 신고. 검토 그래프를 시작하고 강사 결정 대기 지점에서 중단 | 수강생, 본인의 차단 건 |
| `GET /api/block-reports` | 담당 강의의 신고 목록과 결정 대기 건수 | 강사 |
| `GET /api/block-reports/{report_id}` | 수강생은 신고 결과, 강사는 상세 정보 | 신고한 수강생, 담당 강사 |
| `POST /api/block-reports/{report_id}/decisions` | 결정 저장. 중단한 그래프를 같은 `thread_id`로 재개 | 담당 강사 |
| `GET /api/block-report-decisions` | 강사 결정 내역 (최신순) | 관리자 |

- 그래프 위치는 `app/domains/harness/review.py`. 순서는 강사 결정 대기(`interrupt()`) → 결정 저장 → 답변 재생성. `KEEP_BLOCK`이면 재생성 생략
- `block_reports.status`는 신고 시 `WAITING_INSTRUCTOR`, 결정 후 `DECIDED`. 그래프의 `thread_id`는 `hitl_thread_id`에 저장
- 담당 강사는 `courses.instructor_id`로 확인
- 같은 신고의 결정은 행 잠금으로 하나씩 처리하고 두 번째 요청은 `409`
- 체크포인트와 결정은 같은 트랜잭션에 저장. 모델 오류로 재생성에 실패하면 모두 되돌리므로 강사가 다시 결정 가능
- 재생성할 때 신고된 규칙 하나만 제외(`HarnessContext.exempt_rule_code`). 다른 규칙에 걸리면 답변 없이 `answer_status`가 `BLOCKED_AGAIN`
- 시험 중 차단된 질문의 답변은 수강생의 시험이 끝난 뒤 공개(`reveal_after_exam`). 그 전에는 `AFTER_EXAM`. 시험이 끝난 뒤 공개하므로 시험 전용 규칙은 적용하지 않음
- 질문 당시 단원을 저장하지 않으므로 결정 시점의 완료한 단원과 현재 단원에서 검색
- 다시 만든 답변은 신고 결과로만 제공하고 대화 기록과 다음 질문의 이전 대화에서는 제외
- 차단된 원래 답변은 저장하지 않으므로 강사에게는 질문만 제공

체크포인트 테이블은 LangGraph가 관리. 배포할 때 한 번 실행하며 다시 실행해도 안전

```bash
python -m app.domains.harness.review
```

## 확인 필요

- 트레이스 저장 도구: Figma Langfuse, ERD LangSmith, README OpenTelemetry
- `harness_verdicts` 쓰기를 harness가 직접 할지, 백엔드 리포지토리를 호출할지
