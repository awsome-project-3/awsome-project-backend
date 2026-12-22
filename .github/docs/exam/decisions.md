# 모의시험·비전 관제 설계 (초안, 미구현)

담당: 김규연. 
이 문서는 후속 구현과 다른 도메인 연동을 위한 계약 초안이다. 테이블은 ERD의 모의시험 5개와 비전 5개 테이블을 그대로 쓴다. ERD 변경 제안은 없다.

## 1. 모의시험 (예정)

### 1.0 시험 단위

- 모의시험은 강의 전체 문제를 한 번에 푸는 실전형 시험이다. 강의마다 시험을 두며(`exams.course_id`) 단원별 시험은 두지 않는다.

### 1.0.1 시험 구성 (AWS SAA-C03 기준)

AWS Certified Solutions Architect – Associate(SAA-C03) 실제 시험 형식을 따른다.

| 항목 | 실제 시험 | 모의시험 |
| --- | --- | --- |
| 시간 | 130분 | 130분 |
| 문항 수 | 65문항(채점 50 + 비채점 15, 비채점 문항은 표시 안 됨) | 같음. 비채점 15문항을 미리 지정 |
| 문항 유형 | 단일 선택(4지 1답), 복수 선택(5지 이상 중 2개 이상) | 같음 |
| 점수 | 100~1000점 환산 점수, 합격 720점 | 채점 문항 정답률, 72% 이상 합격 |
| 오답 감점 | 없음. 미응답은 오답 | 같음 |

채점 규칙:

- 용어: 비채점 문항은 공식 시험 안내서의 "채점되지 않는 문항"이다.
- 비채점 문항은 생성 문항에서만 고른다. 샘플 문항과 복수 선택 문항은 모두 채점한다. 응시 중에는 비채점 여부를 표시하지 않는다.
- 모든 채점 문항의 배점은 같다. AWS는 문항별 배점을 공개하지 않는다.
- 점수 = 채점 문항 정답 수 / 50 × 100(정답률). 72% 이상, 즉 정답 36개 이상이면 합격이다.
- 실제 시험의 720점은 환산 점수이고 AWS는 환산식을 공개하지 않는다. 시험지 난이도에 따라 720점에 필요한 정답 수가 다르다. 모의시험의 72%는 이를 근사한 자체 기준이며, 결과 화면에 "모의시험 기준이며 실제 합격을 보장하지 않음"을 표시한다.
- 복수 선택 문항은 고른 답이 정답 집합과 정확히 같을 때만 정답으로 본다. 부분 점수는 없다.
- `exam_sessions.score`에는 정답률(0~100 정수, 반올림)을, `correct_count`에는 채점 문항의 정답 수를 저장한다. 합격 판정은 반올림 전 값(`correct_count >= 36`)으로 한다.

도메인별 문항 수:

| 도메인 | 공식 비중 | 전체 | 채점 | 비채점 |
| --- | --- | --- | --- | --- |
| 1. 보안 아키텍처 설계 (Design Secure Architectures) | 30% | 20 | 15 | 5 |
| 2. 복원력 있는 아키텍처 설계 (Design Resilient Architectures) | 26% | 17 | 13 | 4 |
| 3. 고성능 아키텍처 설계 (Design High-Performing Architectures) | 24% | 15 | 12 | 3 |
| 4. 비용 최적화 아키텍처 설계 (Design Cost-Optimized Architectures) | 20% | 13 | 10 | 3 |
| 합계 | 100% | 65 | 50 | 15 |

- 공식 Exam Guide는 도메인 비중만 "채점 문항 대비 %"로 공개한다. 도메인별 문항 수는 공개하지 않는다.
- 위 문항 수는 공식 수치가 아니다. 비중을 65문항과 50문항에 곱해 반올림하고 합계를 맞춘 근사값이다. 공식 비중은 채점 50문항 기준으로 맞춘다.
- 수치는 공식 SAA-C03 Exam Guide 최신판과 대조한 뒤 확정한다.

문항 유형 수:

- 복수 선택 10문항(약 15%), 단일 선택 55문항이다. AWS는 복수 선택 비율을 공개하지 않으며, 10문항은 응시 후기 범위(10~20%)를 보고 정한 값이다.
- 단일 선택은 선택지 4개(A~D)에 정답 1개, 복수 선택은 선택지 5개(A~E)에 정답 2개다. 복수 선택 문항 지문에는 "(2개 선택)"을 붙인다.

### 1.0.2 문항 원본

- 원본은 `content/aws-saa/exam/exam-1.json`이다. 학습 본문처럼 git으로 관리한다.
- RAG에 적재하지 않는다. 적재하면 튜터 검색이 정답과 해설을 근거로 꺼낼 수 있다. `build-content`는 `chapter-*/*.md`만 읽으므로 이 폴더는 적재 대상이 아니다.
- 구성: AWS 공식 샘플 문항 10개(`origin = AWS_SAMPLE`, 지문·선택지·해설 원문 그대로) + 공식 문서 기반 생성 문항 55개(`origin = GENERATED`).
- 문항마다 `chapter`(도메인 번호 = 단원 번호), `task`(섹션), `type`(`SINGLE`/`MULTI`), `scored`(채점 여부), `sources`(근거 문서 URL, RAG manifest key)를 둔다. `chapter`는 `exam_questions.chapter_id`로 적재한다.
- `exam_questions`에는 채점 여부 열이 없다. `is_scored BOOLEAN NOT NULL DEFAULT TRUE` 추가가 필요하다(ERD 변경, 결정 필요). 이 값은 응시 중 API 응답에 넣지 않는다.
- 문항 순서는 도메인이 섞이도록 고정 시드로 섞어 `question_no`를 매겼다.
- 생성 문항은 사람이 정답과 근거 URL을 검수한 뒤 `exams.status`를 `DRAFT`에서 바꾼다.

### 1.0.3 복수 선택 답안 저장 (결정 필요)

- `exam_options.is_correct`는 문항당 여러 개가 참일 수 있으므로 복수 정답을 그대로 표현한다.
- `exam_answers`는 PK가 `(session_id, question_id)`이고 `option_id`가 하나라 복수 선택 답안을 저장할 수 없다. Redis Hash(1.2절)도 문항당 값이 하나다.
- 선택지: `exam_answers`의 PK를 `(session_id, question_id, option_id)`로 바꿔 고른 선택지마다 한 행을 넣거나, `option_ids BIGINT[]` 열로 바꾼다. Redis 값은 선택지 ID 목록(JSON)으로 바꾼다.

### 1.1 응시 세션

- 시험을 시작하면 `exam_sessions.id`(UUID)를 발급한다. 이 ID는 로그인 세션, `tutor_threads.id`(LangGraph thread_id), request_id와 다른 값이다.
- 카메라 확인을 통과해야 시작한다(지침서 V-2, 6장 (1) "카메라를 끄고 시작 요청 → 시작 거부").
  - 카메라와 YOLO는 응시자 브라우저에서 돈다. 시작 요청 본문 `camera_check`에 확인 결과(`camera_status`, `seat_state`, `model_version`, `checked_at`)를 담는다. 서버는 영상을 받지 않고 이 결과만 검사한다.
  - `camera_status`가 `OK`가 아니거나 `seat_state`가 `UNKNOWN`이면 `409 EXAM_CAMERA_REQUIRED`로 거부한다. 화면은 이 코드에 카메라 연결 안내를 표시한다.
  - `checked_at`이 서버 시각보다 30초 넘게 이르거나 5초 넘게 늦으면 `409 EXAM_CAMERA_CHECK_EXPIRED`로 거부한다.
  - `model_version`이 `vision_model_versions.name`에 없으면 `409 EXAM_UNKNOWN_MODEL_VERSION`으로 거부한다.
- 시작할 수 있는 시험은 `exams.status = 'PUBLISHED'`다. 그 밖의 상태와 없는 시험은 `404 EXAM_NOT_FOUND`로 같게 응답한다. 수강 등록하지 않은 강의의 시험은 `403 EXAM_NOT_ENROLLED`다.
- `expires_at = 시작 시각 + exams.time_limit_min`이다.
- 세션을 만들 때 같은 트랜잭션에서 비전 관제 초기 상태를 기록한다. `vision_live_status` 1행(`last_heartbeat_at` = 시작 시각, `last_inference_at` = `checked_at`)과 `vision_events` 첫 행이다. 첫 Heartbeat 전에 브라우저가 꺼져도 30초 뒤 연결 끊김으로 판정된다.
- 만료된 `IN_PROGRESS` 세션이 남아 있으면 새로 시작할 수 없다(`409 EXAM_SESSION_IN_PROGRESS`). 시간 초과 세션을 `TIMED_OUT`으로 닫고 채점하는 처리는 제출·채점 단계에서 구현한다.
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
| `POST` | `/api/exams/{exam_id}/sessions` | 응시 시작(구현). 본문 `camera_check` 필수. `201`로 `session_id`, `expires_at` 반환 |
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

### 2.0 실행 위치

- YOLO(ONNX)는 응시자 PC의 브라우저 안에서 `onnxruntime-web`으로 실행한다. 시험 화면이 카메라 입력과 추론을 맡고, 별도 프로그램은 설치하지 않는다.
- 영상은 브라우저 밖으로 보내지 않는다. 서버에는 상태만 Heartbeat API로 보낸다.
- Heartbeat는 시험 화면과 같은 로그인 토큰(Bearer)으로 호출한다.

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

- 해상도, 신뢰도 기준, 이탈 지속 시간, 이력 보관 기간
