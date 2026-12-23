# 이의신청 설계 결정

AI가 질문하기에서 제출한 답의 채점 결과에 이의를 신청하고 강사가 결정하는 기능.

| 항목 | 내용 |
| --- | --- |
| 담당 | 최재우 |
| 코드 위치 | `app/domains/appeal/` |
| 테이블 | `appeals`, `appeal_decisions` (변경 없음) |
| 상위 이슈 | #2 (T-36) |

## 처리 순서

1. 학생이 사유를 적어 신청
2. AI가 문제와 사유를 다시 평가해 강사용 의견 작성
3. LangGraph `interrupt()`로 중단하고 강사 결정 대기. 서버를 다시 켜도 이어서 처리 가능
4. 강사가 정정 승인 또는 기존 점수 유지 결정
5. 정정을 승인하면 신청한 학생의 점수만 1회 정정

## 결정 사항

- 신청은 답 하나에 한 번. 결정 후에는 변경 불가
- 강사가 결정하기 전까지 기존 점수 유지. AI 의견만으로는 점수가 바뀌지 않음
- AI 의견은 강사에게만 제공. 강사 결정과 다를 수 있어 학생에게는 강사의 사유만 표시
- AI 호출에 실패해도 신청은 접수. 의견 없이 강사가 결정
- AI 평가는 `model_settings`의 `JUDGE` 모델 사용. 사유의 전화번호와 이메일은 항상 가린 뒤 전송
- 정정은 틀린 답을 맞힌 답으로 바꾸는 경우만 가능. 이미 맞힌 답의 점수는 낮추지 않음
- 결과 알림은 따로 저장하지 않음. 화면이 내 신청 목록을 조회해 새 결과를 표시
- 담당 강의가 아닌 신청은 강사에게 보이지 않음
- 점수 정정은 `practice.service.correct_answer`를 직접 호출. `tutor/decisions.md`의 성적 정정 MCP 도구가 생기면 `correct_score` 노드만 교체
- 문제 자체의 정답과 해설 수정은 관리자 기능이며 이번 범위에서 제외. 승인된 신청은 `WAITING_ADMIN_FIX` 상태로 유지

## 모의시험 확장

`appeals.answer_id`는 `practice_answers`만 가리킴. 모의시험 답안에도 신청하려면 테이블 변경이 필요하며 결정 후 진행.

## 상태

| `appeals.status` | 의미 |
| --- | --- |
| `WAITING_INSTRUCTOR` | 강사 결정 대기 |
| `WAITING_ADMIN_FIX` | 정정 승인, 관리자의 문제 수정 대기 |
| `REJECTED` | 기존 점수 유지 |

## API

| 메서드와 경로 | 권한 | 용도 |
| --- | --- | --- |
| `POST /api/appeals` | 수강생 | 신청. `answer_id`, `reason` |
| `GET /api/appeals/me` | 수강생 | 내 신청과 결과. 문제로 이동할 `set_id`, `question_id`, `stem` 포함 |
| `GET /api/appeals` | 강사 | 담당 강의의 신청 목록과 상세 |
| `POST /api/appeals/{appeal_id}/decisions` | 강사 | 결정. `decision`, `reason`, 승인 시 `corrected_option_id` |

## 오류 코드

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `APPEAL_INVALID_REQUEST` | 422 | 입력 검증 실패 |
| `APPEAL_INVALID_CORRECTION` | 422 | 현재 정답이거나 이 문제에 없는 선택지로 정정 |
| `APPEAL_ANSWER_NOT_FOUND` | 404 | 없거나 다른 학생의 답 |
| `APPEAL_NOT_FOUND` | 404 | 없거나 담당하지 않는 강의의 신청 |
| `APPEAL_ALREADY_EXISTS` | 409 | 이미 신청한 답 |
| `APPEAL_ALREADY_DECIDED` | 409 | 이미 결정한 신청 |

## 배포 전 확인

- 체크포인트 테이블 필요: `python -m app.domains.harness.review` (차단 신고와 공용, 한 번만 실행)
