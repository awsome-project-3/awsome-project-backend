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
| T-28 | LiteLLM 설정 (Bedrock 운영 모델 + OpenAI 비교 모델), 호출 로그 | H-2, C-8 |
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
| PII-01 | PRE_CALL | 학습자 이름·연락처 마스킹 |
| INJ-02 | PRE_CALL | 프롬프트 인젝션 차단 |
| EXAM-01 | POST_CALL | 시험 중(`exam_session_id` 있음) 정답 공개 금지 |
| SEC-03 | POST_CALL | 공격 기법 답변 차단 |
| LIM-01 | EXEC_LIMIT | 요청당 토큰 상한 4,000 |

- 규칙 코드는 Figma 표기 사용 (ERD 설명의 `R-03`은 `EXAM-01`과 같은 규칙)
- 차단 시 `harness_events`에 규칙, 당시 설정 버전, 메시지, 사용자, 강의, 응시 세션, `request_id`, `trace_id` 기록
- 오탐 판정은 이벤트마다 `harness_verdicts`에 기록, 최신 행 사용

## 연동 규격 (초안, 백엔드·tutor 확인 필요)

### LLM 호출 관문

```python
async def guarded_completion(
    feature: str, messages: list[dict], context: HarnessContext,
) -> GuardedResult: ...
```

| 인자·필드 | 설명 |
| --- | --- |
| `feature` | `TUTOR`, `GRADING`, `JUDGE` (`model_settings.feature`) |
| `HarnessContext` | `user_id`, `course_id`, `exam_session_id`, `message_id`, `request_id`, `trace_id` |
| `GuardedResult.passed` | 통과 여부 |
| `GuardedResult.content` | 통과 시 응답, 차단 시 안내 문구 |
| `GuardedResult.event_id` | 차단 시 `harness_events.id` |
| `GuardedResult.rule_code` | 차단 규칙 코드 |

### 차단 신고 HITL

AI 튜터에 보낸 질문이 하네스 규칙에 걸려 차단되면, 수강생은 해당 차단이 오탐이라고 판단한 이유를 적어 강사 검토를 요청할 수 있다. 신고 대상은 튜터 요청에서 기록된 하네스 이벤트다. 로그인은 신고 요청이 그 질문을 보낸 수강생의 것인지 확인하는 데 사용한다. [인증·인가 설계](../auth/decisions.md)

| API | 요청과 권한 | 결과 |
| --- | --- | --- |
| `POST /api/block-reports` | 수강생이 본인의 하네스 차단 이벤트 ID(`event_id`)와 사유(`reason`) 제출 | `201` 신고 생성, `409` 중복 신고 |
| `GET /api/block-reports/{report_id}` | 수강생이 본인이 제출한 신고 조회 | `200` 신고 상태와 처리 결과 |

두 API는 Bearer 인증이 필요하다. 인증 실패는 `401`, 역할 또는 소유권 불일치는 `403`, 이벤트 또는 신고가 없으면 `404`, 요청 형식 오류는 `422`를 반환한다. 강사의 역할은 들어온 신고의 차단 유지·오탐 확정 여부를 검토하는 것이다.

```python
async def start_block_report(report_id: int, request_id: str) -> ReportStatus: ...
async def resume_block_report(report_id: int, decision: str, reason: str) -> ReportStatus: ...
```

- `start_block_report`: `interrupt()`, 상태 `WAITING_INSTRUCTOR` (강사 결정 대기)
- `resume_block_report`: 강사 결정으로 재개. `CONFIRM_FALSE_POSITIVE`면 신고 ID에 묶인 1회 예외로 답변 재생성, 시험 중이었으면 `reveal_after_exam`. `KEEP_BLOCK`이면 재생성 없음

## 확인 필요

- 트레이스 저장 도구: Figma Langfuse, ERD LangSmith, README OpenTelemetry
- `harness_events`·`harness_verdicts` 쓰기를 harness가 직접 할지, 백엔드 리포지토리를 호출할지
