# 모의시험·비전 관제 설계 (초안, 미구현)

담당: 김규연. 
이 문서는 후속 구현과 다른 도메인 연동을 위한 계약 초안이다. 테이블은 ERD의 모의시험 5개와 비전 5개 테이블을 그대로 쓴다. ERD 변경 제안은 없다.

## 1. 모의시험 (예정)

### 1.1 응시 세션

- 시험을 시작하면 `exam_sessions.id`(UUID)를 발급한다. 이 ID는 로그인 세션, `tutor_threads.id`(LangGraph thread_id), request_id와 다른 값이다.
- 진행 중 세션은 학생·시험마다 하나만 허용한다. 다음 부분 유니크 인덱스로 강제한다.

  ```sql
  CREATE UNIQUE INDEX uq_exam_sessions_in_progress ON exam_sessions (exam_id, user_id) WHERE status = 'IN_PROGRESS';
  ```

- 상태는 `IN_PROGRESS` → `SUBMITTED` 또는 `TIMED_OUT`으로 바뀐다. 제출과 시간 초과가 겹쳐도 채점은 한 번만 한다. 다음 조건부 UPDATE가 1행을 바꿨을 때만 채점한다.

  ```sql
  UPDATE ... SET status = ... WHERE id = :id AND status = 'IN_PROGRESS'
  ```

### 1.2 임시 답안 (Redis)

- 키는 `exam:{session_id}:answers`(Hash, field = question_id, value = option_id)다. 답을 바꾸면 덮어쓰고, 새로고침하면 이 키에서 복원한다.
- 키 만료 시각은 `expires_at`보다 5분 늦게 잡는다. 제한 시간은 Redis TTL이 아니라 서버의 `expires_at`으로 판단한다.
- 답을 저장할 때 서버가 확인할 것:
  - 세션 소유자
  - 세션이 `IN_PROGRESS`이고 만료 전인지
  - 문항이 시험에 속하는지
  - 선택지가 문항에 속하는지
- 제출 순서:
  1. `exam_answers`에 일괄 INSERT한다. 미응답 문항은 `option_id = NULL`로 넣는다.
  2. 세션의 `score`, `correct_count`, `ended_at`, 상태를 같은 트랜잭션에서 커밋한다.
  3. 커밋한 뒤 Redis 키를 삭제한다.

### 1.3 API 초안

| 메서드 | 경로 | 비고 |
| --- | --- | --- |
| `GET` | `/api/exams` | 수강 강의의 시험 목록 |
| `GET` | `/api/exams/{exam_id}` | 시험 상세. 문항 정답·해설 제외 |
| `POST` | `/api/exams/{exam_id}/sessions` | 응시 시작. `session_id`, `expires_at` 반환 |
| `GET` | `/api/exam-sessions/{session_id}` | 남은 시간, 진행률, 저장된 답 |
| `PATCH` | `/api/exam-sessions/{session_id}/answers` | 문항별 답 저장(Redis) |
| `POST` | `/api/exam-sessions/{session_id}/submit` | 제출·채점 |
| `GET` | `/api/exam-sessions/{session_id}/result` | 종료 후 본인만. 정답·해설 포함 |
| `GET` | `/api/internal/exam-sessions/{session_id}/status` | 하네스·튜터용. 상태, `expires_at`, `reveal_allowed`. 정답 제외 |

강사는 학생의 응시, 제출, 관제 데이터에 접근할 수 없다.

### 1.4 다른 도메인과의 연동 계약

| 연동 | 계약 |
| --- | --- |
| 하네스 R-03(최재우) | 튜터 스레드가 `tutor_threads.exam_session_id`를 가지면 내부 상태 API로 IN_PROGRESS를 확인하고 정답 답변을 차단한다. 오탐 답변은 `reveal_allowed = true`일 때만 공개한다 |
| 검색(최재우) | exam 도메인이 `is_exam_in_progress(session, user_id) -> bool`을 제공한다. 기준은 `exam_sessions.status = 'IN_PROGRESS'`다. 만료 시각(`expires_at`)이 지난 세션은 응시 중으로 보지 않는다. 시험 중 어떤 검색·답변을 막을지는 검색 쪽이 정한다. 구현: `app/domains/exam/service.py`(검색 PR과 함께) |
| 튜터 연결 | 시험 화면의 튜터 버튼은 `mode = EXAM`, `exam_session_id`로 스레드를 만든다(스레드 생성은 튜터 담당) |

## 2. 비전 관제 (예정)

### 2.1 Heartbeat 상태 전송

응시 PC는 10초마다 아래 Heartbeat를 보낸다. 아직 정하지 않은 항목은 2.3절에 있다.

```http
POST /api/exam-sessions/{session_id}/vision-heartbeats
```

```json
{
  "seat_state": "SEATED",
  "health": "OK",
  "model_version": "yolo-int8-v1",
  "fps": 14.2,
  "confidence": 0.91,
  "last_inference_at": "...",
  "sent_at": "..."
}
```

- 서버가 확인할 것:
  - 세션 소유자
  - 세션이 `IN_PROGRESS`인지. 종료된 세션의 전송은 거부한다
  - 모델 버전 이름이 `vision_model_versions`에 있는지
- `vision_live_status`는 세션당 1행이며 upsert한다. `vision_events`에는 `seat_state`나 `health`가 바뀔 때만 행을 추가한다.
- 서버 판정 규칙:
  - 마지막 추론 후 15초가 지나면 `INFERENCE_DOWN`
  - Heartbeat 후 30초가 지나면 `DISCONNECTED`
  - 장치 이상이면 `seat_state = UNKNOWN`으로 둔다. AWAY(이탈)와 구분한다
- 원본 영상은 서버에 저장하지 않는다. 자동 감점도 하지 않는다.

### 2.2 관리자 관제

- 관제 화면은 5초마다 갱신한다(폴링). 종료된 세션은 제외한다.
- 상태 표시: SEATED 파랑, AWAY 빨강, UNKNOWN 회색. 색과 함께 상태 텍스트를 항상 표시한다.
- 이탈은 관제 화면과 `vision_events` 이력으로만 확인한다.
- 성능 비교: `vision_benchmarks`에 FP32와 INT8 ONNX 모델을 같은 장치·입력으로 측정해 기록한다(밝음·어두움·역광 × FPS, 지연, 메모리, TP/FP/TN/FN).

### 2.3 미확정 항목 (합의·결정 필요)

- 브라우저(onnxruntime-web)로 할지, 별도 PC 프로그램으로 할지
- 해상도, 신뢰도 기준, 이탈 지속 시간, 이력 보관 기간
