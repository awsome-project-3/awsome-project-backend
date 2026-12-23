# 이의신청 설계 결정

AI가 질문하기에서 제출한 답의 채점 결과에 이의를 신청하고, 강사가 결정하고, 관리자가 문항을 정정하는 기능.

| 항목 | 내용 |
| --- | --- |
| 담당 | 최재우 |
| 코드 위치 | `app/domains/appeal/` |
| 테이블 | `appeals`, `appeal_decisions`, `ai_question_revisions`, `audit_logs` (변경 없음) |
| 상위 이슈 | #2 (T-36) |

## 처리 순서

1. 학생이 사유를 적어 신청
2. AI가 문제와 사유를 다시 평가해 강사용 의견 작성
3. LangGraph `interrupt()`로 중단하고 강사 결정 대기. 서버를 다시 켜도 이어서 처리 가능
4. 강사가 정정 승인 또는 기존 점수 유지 결정
5. 관리자가 강사의 승인을 확인하고 최종 결정
   - 정정 승인: 문항의 정답과 해설, 신청한 학생의 점수를 함께 정정. 이력 저장
   - 정정 거절: 사유를 남기고 문항과 점수 모두 유지

## 결정 사항

- 신청은 답 하나에 한 번. 결정 후에는 변경 불가
- 관리자가 정정하기 전까지 기존 점수 유지. AI 의견이나 강사 승인만으로는 점수가 바뀌지 않음. 올랐다가 거절로 내려가는 혼란 방지
- AI 의견은 강사에게만 제공. 강사 결정과 다를 수 있어 학생에게는 강사의 사유만 표시
- AI 호출에 실패해도 신청은 접수. 의견 없이 강사가 결정
- AI 평가는 `model_settings`의 `JUDGE` 모델 사용. 사유의 전화번호와 이메일은 항상 가린 뒤 전송
- 정정은 틀린 답을 맞힌 답으로 바꾸는 경우만 가능. 이미 맞힌 답의 점수는 낮추지 않음
- 결과 알림은 따로 저장하지 않음. 화면이 내 신청 목록을 조회해 새 결과를 표시
- 담당 강의가 아닌 신청은 강사에게 보이지 않음
- 점수 정정은 `practice.service.correct_answer`를 직접 호출. `tutor/decisions.md`의 성적 정정 MCP 도구가 생기면 이 함수를 호출하는 두 곳 교체
- 판단은 강사, 문항 수정은 관리자 담당. 문항은 모든 학생이 함께 사용하므로 강사의 결정이 바로 반영되지 않도록 분리
- 관리자는 강사가 승인한 신청으로만 문항 정정 가능. 정답은 강사가 정한 선택지로 고정하고 해설만 입력
- 최종 권한은 관리자. 강사가 승인한 정정을 사유와 함께 거절 가능. 거절한 뒤에는 변경 불가
- 거절 사유는 기존 `audit_logs`에 저장 (`action_type` = `APPEAL_CORRECTION_REJECT`, `target_type` = `APPEAL`). 강사 결정은 덮어쓰지 않고 함께 표시
- 정답이 바뀌면 기존 해설과 어긋나므로 모든 선택지의 해설을 함께 저장
- 문항을 정정해도 이미 푼 다른 학생의 점수는 유지. 이의신청한 학생만 정정
- 같은 문항을 여러 학생이 신청한 경우 문항은 한 번만 정정. 같은 정답으로 대기 중인 신청은 함께 완료하거나 거절하고, 정정 후 승인한 신청은 관리자가 이미 확인한 내용이므로 바로 `RESOLVED`로 바꾸고 점수 정정
- 정정 전후의 정답과 해설은 `ai_question_revisions`에 저장하고 `ai_questions.revision_no` 증가

## 모의시험 확장

`appeals.answer_id`는 `practice_answers`만 가리킴. 모의시험 답안에도 신청하려면 테이블 변경이 필요하며 결정 후 진행.

## 상태

| `appeals.status` | 의미 |
| --- | --- |
| `WAITING_INSTRUCTOR` | 강사 결정 대기 |
| `WAITING_ADMIN_FIX` | 정정 승인, 관리자의 문항 정정 대기 |
| `RESOLVED` | 문항 정정 완료 |
| `REJECTED` | 기존 점수 유지 |
| `ADMIN_REJECTED` | 강사가 승인한 정정을 관리자가 거절 |

## API

| 메서드와 경로 | 권한 | 용도 |
| --- | --- | --- |
| `POST /api/appeals` | 수강생 | 신청. `answer_id`, `reason` |
| `GET /api/appeals/me` | 수강생 | 내 신청과 결과. 문제로 이동할 `set_id`, `question_id`, `stem` 포함 |
| `GET /api/appeals` | 강사 | 담당 강의의 신청 목록과 상세 |
| `POST /api/appeals/{appeal_id}/decisions` | 강사 | 결정. `decision`, `reason`, 승인 시 `corrected_option_id` |
| `GET /api/appeals/corrections` | 관리자 | 강사가 결정한 모든 이의신청과 상세. 문항 정정 대기 먼저 |
| `POST /api/appeals/{appeal_id}/correction` | 관리자 | 문항 정정. 모든 선택지의 `explanations` |
| `POST /api/appeals/{appeal_id}/correction/rejection` | 관리자 | 문항 정정 거절. `reason` 500자 이내 |

## 오류 코드

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `APPEAL_INVALID_REQUEST` | 422 | 입력 검증 실패 |
| `APPEAL_INVALID_CORRECTION` | 422 | 현재 정답이거나 이 문제에 없는 선택지로 정정 |
| `APPEAL_INVALID_EXPLANATIONS` | 422 | 일부 선택지의 해설 누락 |
| `APPEAL_ANSWER_NOT_FOUND` | 404 | 없거나 다른 학생의 답 |
| `APPEAL_NOT_FOUND` | 404 | 없거나 담당하지 않는 강의의 신청 |
| `APPEAL_ALREADY_EXISTS` | 409 | 이미 신청한 답 |
| `APPEAL_ALREADY_DECIDED` | 409 | 이미 결정한 신청 |
| `APPEAL_NOT_WAITING_FIX` | 409 | 강사 승인 전이거나 이미 정정 또는 거절한 신청 |

## 배포 전 확인

- 체크포인트 테이블 필요: `python -m app.domains.harness.review` (차단 신고와 공용, 한 번만 실행)
