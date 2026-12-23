# 모의시험·비전 관제 설계

담당: 김규연. 
이 문서는 모의시험·비전 관제 구현과 다른 도메인 연동 계약이다. 테이블은 ERD의 모의시험 5개와 비전 5개 테이블을 쓰고, 모의시험 테이블 3곳을 바꿨다(1.0.2, 1.0.3, 1.0.4, 1.5절).

## 1. 모의시험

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

- 원본은 비공개 S3 버킷의 `exam/aws-saa/exam-1.json`이다(개발: `awsome-exam-dev-<계정 ID>`). 정답과 해설이 들어 있어 git에 두지 않는다.
  - 버킷은 퍼블릭 액세스 차단, 기본 암호화(SSE-S3), 버전 관리를 켠다. 버전 관리로 수정 이력이 남고 이전 파일로 되돌릴 수 있다.
  - 처음에는 `content/aws-saa/exam/`에 커밋했다가 옮겼다. git 히스토리에는 남아 있다.
- RAG에 적재하지 않는다. 적재하면 튜터 검색이 정답과 해설을 근거로 꺼낼 수 있다. `build-content`는 `chapter-*/*.md`만 읽으므로 이 폴더는 적재 대상이 아니다.
- 구성: AWS 공식 샘플 문항 10개(`origin = AWS_SAMPLE`, 지문·선택지·해설 원문 그대로) + 공식 문서 기반 생성 문항 55개(`origin = GENERATED`).
- 문항마다 `chapter`(도메인 번호 = 단원 번호), `task`(섹션), `type`(`SINGLE`/`MULTI`), `scored`(채점 여부), `sources`(근거 문서 URL, RAG manifest key)를 둔다. `chapter`는 `exam_questions.chapter_id`로 적재한다.
- 채점 여부는 `exam_questions.is_scored BOOLEAN NOT NULL`에 둔다(ERD 변경, 1.5절). 기본값은 없으므로 문항을 넣을 때 값을 직접 지정한다. 이 값은 응시 중 API 응답에 넣지 않고 결과 조회에서만 보여 준다.
- 적재: `python -m app.domains.exam.seed exam --file s3://<버킷>/exam/aws-saa/exam-1.json --publish`(검수 전이면 `--publish` 없이 DRAFT로). 같은 강의에 같은 제목의 시험이 있으면 건너뛴다. `--file`은 로컬 경로도 받는다.
- 적재 방식: RAG처럼 S3 업로드 → Lambda 자동 적재는 쓰지 않는다. 가공(추출·임베딩) 없이 INSERT만 하고 수정이 드물며, 정답 수정은 검수를 거쳐야 해서 업로드 즉시 반영되면 위험하다. 운영자가 직접 자주 고쳐야 하면 관리자 문항 수정 API를 만든다.
- 수정: S3의 JSON을 고친 뒤 같은 명령에 `--update`를 붙인다.
  - 문항 지문, 단원, 선택지 본문, 해설을 기존 행에 UPDATE한다. 문항은 `question_no`, 선택지는 `label`로 찾는다. ID가 그대로라 지난 응시 기록(`exam_answers` FK)이 유지된다.
  - 정답, 채점 여부, 문항 번호 구성, 선택지 구성이 바뀌면 지난 점수(`exam_sessions.score`)와 결과 화면의 문항별 정오가 어긋난다. 이런 수정이 하나라도 있으면 아무것도 고치지 않고 멈춘다. 제목을 바꿔 새 시험으로 넣고 이전 시험은 내린다.
  - `--update --publish`면 상태도 `PUBLISHED`로 바꾼다.
- 문항 순서는 도메인이 섞이도록 고정 시드로 섞어 `question_no`를 매겼다.
- 생성 문항은 사람이 정답과 근거 URL을 검수한 뒤 `exams.status`를 `DRAFT`에서 바꾼다.

### 1.0.3 복수 선택 답안 저장

- `exam_options.is_correct`는 문항당 여러 개가 참일 수 있으므로 복수 정답을 그대로 표현한다.
- `exam_answers`는 고른 선택지마다 1행이다. PK를 `(session_id, question_id)`에서 `(session_id, question_id, option_id)`로 바꾸고 `option_id`를 `NOT NULL`로 했다(ERD 변경, 1.5절). `option_id` 컬럼과 `exam_options` FK는 그대로다.
- 미응답 문항은 행을 남기지 않는다. 결과 조회는 시험 문항 목록을 기준으로 행이 없는 문항을 미응답·오답으로 보여 준다.
- 정답 여부는 저장하지 않는다(`exam_answers.is_correct` 삭제). 결과 조회 때 고른 선택지 집합과 `exam_options.is_correct`로 계산한다. 정답 수와 점수는 채점 시 `exam_sessions.correct_count`, `score`에 저장한다.
- `option_ids BIGINT[]` 배열 컬럼으로 문항당 1행을 유지하는 안은 배열 원소에 FK를 걸 수 없어 택하지 않았다. 지금 안은 선택지 FK로 DB가 무결성을 보장한다. 선택지가 그 문항에 속하는지는 답안 저장 API가 검사한다.
- Redis 값도 선택지 ID 목록(JSON 배열)이다.
- 골라야 하는 수(`select_count`)는 문항의 정답 선택지 수다. 지문의 "(2개 선택)"과 같은 정보라 응시 중에 내려 준다. 그보다 많이 고르면 `422 EXAM_INVALID_ANSWER`다.

### 1.0.4 해설

- 해설은 선택지 단위로 `exam_options.explanation`에 둔다(ERD 변경, 1.5절). 이의제기가 들어오면 해당 선택지 해설만 고칠 수 있다. `exam_questions.explanation`은 없앴다.
- 시험 데이터(S3 원본 JSON)의 해설은 문항 단위다. seed는 문항 해설을 정답 선택지에만 넣고 오답 선택지는 `NULL`로 둔다. 선택지에 `explanation`이 있으면 그 값을 쓴다.
- 결과 조회는 선택지마다 `explanation`을 내려 준다. 응시 중 API에는 넣지 않는다.

### 1.1 응시 세션

- 시험을 시작하면 `exam_sessions.id`(UUID)를 발급한다. 이 ID는 로그인 세션, `tutor_threads.id`(LangGraph thread_id), request_id와 다른 값이다.
- 카메라 확인을 통과해야 시작한다(지침서 V-2, 6장 (1) "카메라를 끄고 시작 요청 → 시작 거부").
  - 카메라와 YOLO는 응시자 브라우저에서 돈다. 시작 요청 본문 `camera_check`에 확인 결과(`camera_status`, `seat_state`, `model_version`, `checked_at`)를 담는다. 서버는 영상을 받지 않고 이 결과만 검사한다.
  - `camera_status`가 `OK`가 아니거나 `seat_state`가 `UNKNOWN`이면 `409 EXAM_CAMERA_REQUIRED`로 거부한다. 화면은 이 코드에 카메라 연결 안내를 표시한다.
  - `checked_at`이 서버 시각보다 30초 넘게 이르거나 5초 넘게 늦으면 `409 EXAM_CAMERA_CHECK_EXPIRED`로 거부한다.
  - `model_version`이 `vision_model_versions.name`에 없으면 `409 EXAM_UNKNOWN_MODEL_VERSION`으로 거부한다.
- 시작할 수 있는 시험은 `exams.status = 'PUBLISHED'`다. 그 밖의 상태와 없는 시험은 `404 EXAM_NOT_FOUND`로 같게 응답한다. 수강 등록하지 않은 강의의 시험은 `403 EXAM_NOT_ENROLLED`다.
- 강의를 모두 수강(`enrollments.status = 'COMPLETED'`)해야 시작할 수 있다. 수강 등록만 했으면 `403 EXAM_COURSE_NOT_COMPLETED`다. 학습 화면 버튼만 막으면 시험 목록 주소나 API로 바로 시작할 수 있어 서버에서 검사한다.
  - 시험 목록(`GET /api/exams`)은 수강 등록한 강의의 시험을 모두 보여 주고 `course_completed`로 응시 가능 여부를 알려 준다. 프론트는 `false`면 응시 버튼을 막는다.
  - 시험마다 진행 중 세션(`in_progress_session_id`), 가장 최근에 끝난 결과(`last_result`), 끝난 응시 중 최고 점수(`best_score`)를 함께 준다. 별도 집계 컬럼 없이 `exam_sessions`에서 계산한다. 홈 화면 모의시험 카드가 이 값으로 최근·최고 점수와 응시하기·이어서 응시하기·재응시하기 버튼을 고른다.
  - 이미 시작한 세션의 조회·답안 저장·제출은 다시 검사하지 않는다.
- `expires_at = 시작 시각 + exams.time_limit_min`이다.
- 세션을 만들 때 같은 트랜잭션에서 비전 관제 초기 상태를 기록한다. `vision_live_status` 1행(`last_heartbeat_at` = 시작 시각, `last_inference_at` = `checked_at`)과 `vision_events` 첫 행이다. 첫 Heartbeat 전에 브라우저가 꺼져도 30초 뒤 연결 끊김으로 판정된다.
- 시간이 지난 `IN_PROGRESS` 세션은 새로 시작하기 전에 `TIMED_OUT`으로 닫고 채점한다(1.2절). 시간이 남은 진행 중 세션이 있으면 `409 EXAM_SESSION_IN_PROGRESS`다.
- 진행 중 세션은 학생·시험마다 하나만 허용한다. 다음 부분 유니크 인덱스로 강제한다.

  ```sql
  CREATE UNIQUE INDEX uq_exam_sessions_in_progress ON exam_sessions (exam_id, user_id) WHERE status = 'IN_PROGRESS';
  ```

- 상태는 `IN_PROGRESS` → `SUBMITTED` 또는 `TIMED_OUT`으로 바뀐다. 제출과 시간 초과가 겹쳐도 채점은 한 번만 한다. 다음 조건부 UPDATE가 1행을 바꿨을 때만 채점한다.

  ```sql
  UPDATE ... SET status = ... WHERE id = :id AND status = 'IN_PROGRESS'
  ```

### 1.2 임시 답안 (Redis)

- 키는 `exam:{session_id}:answers`(Hash, field = question_id, value = 선택지 ID 목록 JSON)다. 답을 바꾸면 덮어쓰고, 빈 목록을 보내면 field를 지워 미응답으로 돌린다. 새로고침하면 이 키에서 복원한다.
- 키 만료 시각은 `expires_at`보다 5분 늦게 잡는다. 제한 시간은 Redis TTL이 아니라 서버의 `expires_at`으로 판단한다.
- 연결: 환경 변수 `EXAM_REDIS_URL`(예: `redis://localhost:6379/0`). 없거나 Redis에 연결할 수 없으면 모의시험 API는 `503 EXAM_ANSWER_STORE_UNAVAILABLE`이다. 로컬은 `docker run -d --name awsome-redis -p 6379:6379 redis:7-alpine`으로 띄운다.
- 답을 저장할 때 서버가 확인할 것:
  - 세션 소유자
  - 세션이 `IN_PROGRESS`이고 만료 전인지
  - 문항이 시험에 속하는지
  - 선택지가 문항에 속하는지
- 제출 순서:
  1. `exam_answers`에 고른 선택지마다 1행씩 일괄 INSERT한다. 미응답 문항은 넣지 않는다.
  2. 세션의 `score`, `correct_count`, `ended_at`, 상태를 같은 트랜잭션에서 커밋한다.
  3. 같은 트랜잭션에서 `vision_live_status` 행을 지운다. 닫힌 세션은 관제 화면에서 빠지고 `vision_events` 이력만 남는다.
     같은 트랜잭션에서 `vision_events`에 종료 이벤트 1행(`seat_state = UNKNOWN`, `health` = `SUBMITTED` 또는 `TIMED_OUT`)을 남긴다. 관제 이력에 "응시 중 → 제출 완료"(시간 종료면 "→ 시간 종료")로 보인다. 시각은 제출 시각, 시간 종료면 `expires_at`이고 직전 이벤트보다 앞서지 않게 맞춘다.
  4. 커밋한 뒤 Redis 키를 삭제한다. 삭제에 실패해도 키는 TTL로 사라진다.
- 시간 종료: 별도 스케줄러 없이 세션에 접근할 때 판단한다. 시험 목록·세션 조회·답안 저장·제출·결과 조회·새 응시 시작에서 `expires_at`이 지난 `IN_PROGRESS` 세션을 `TIMED_OUT`으로 닫고 그때까지 저장된 답으로 채점한다. 시간이 지난 뒤 들어온 답안 저장은 `409 EXAM_SESSION_CLOSED`, 제출은 `TIMED_OUT`으로 채점한 결과를 돌려준다. 관제 화면은 `expires_at`이 지난 세션을 이미 뺀다.
- 제출은 멱등이다. 이미 닫힌 세션에 다시 제출하면 기존 결과를 돌려준다. 조건부 UPDATE(1.1절)가 1행을 바꾼 요청만 채점한다.

### 1.3 API

모두 수강생 전용(`require_student`)이다. 강사·관리자는 `403 AUTH_STUDENT_REQUIRED`다. 다른 사람의 세션은 있는지도 알리지 않고 `404 EXAM_SESSION_NOT_FOUND`로 응답한다.

| 메서드 | 경로 | 상태 | 비고 |
| --- | --- | --- | --- |
| `GET` | `/api/exams` | 구현 | 수강 강의의 공개 시험, 내 진행 중 세션 ID, 최근 결과 |
| `POST` | `/api/exams/{exam_id}/sessions` | 구현 | 응시 시작. 본문 `camera_check` 필수. `201`로 `session_id`, `expires_at` 반환 |
| `GET` | `/api/exam-sessions/{session_id}` | 구현 | 문항(정답·해설·채점 여부 제외, `select_count` 포함), 저장된 답, 남은 시간, 서버 시각. 닫힌 세션이면 문항 없이 상태만 |
| `PATCH` | `/api/exam-sessions/{session_id}/answers` | 구현 | 문항 하나의 답 저장(Redis). 본문 `question_id`, `option_ids` |
| `POST` | `/api/exam-sessions/{session_id}/submit` | 구현 | 제출·채점. 점수, 정답 수, 채점 문항 수, 합격 여부 |
| `GET` | `/api/exam-sessions/{session_id}/result` | 구현 | 끝난 본인 세션만(진행 중이면 `409 EXAM_RESULT_NOT_READY`). 문항별 내 답·정답·해설·채점 여부 |
| `GET` | `/api/exams/{exam_id}` | 예정 | 시험 상세. 목록 응답으로 대신하고 있다 |
| `GET` | `/api/internal/exam-sessions/{session_id}/status` | 예정 | 하네스·튜터용. 상태, `expires_at`, `reveal_allowed`. 정답 제외 |

오류 코드:

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `EXAM_SESSION_NOT_FOUND` | 404 | 없는 세션이거나 다른 사람의 세션 |
| `EXAM_SESSION_CLOSED` | 409 | 닫혔거나 시간이 지난 세션에 답안 저장·Heartbeat·상태 이벤트 |
| `EXAM_INVALID_ANSWER` | 422 | 시험에 없는 문항, 문항에 없는 선택지, 중복 선택지, `select_count` 초과 |
| `EXAM_RESULT_NOT_READY` | 409 | 진행 중 세션의 결과 조회 |
| `EXAM_ANSWER_STORE_UNAVAILABLE` | 503 | `EXAM_REDIS_URL` 없음 또는 Redis 연결 실패 |

강사는 학생의 응시, 제출, 관제 데이터에 접근할 수 없다.

### 1.4 다른 도메인과의 연동 계약

| 연동 | 계약 |
| --- | --- |
| 하네스 R-03(최재우) | 튜터 스레드가 `tutor_threads.exam_session_id`를 가지면 내부 상태 API로 IN_PROGRESS를 확인하고 정답 답변을 차단한다. 오탐 답변은 `reveal_allowed = true`일 때만 공개한다 |
| 검색(최재우) | exam 도메인이 `is_exam_in_progress(session, user_id) -> bool`을 제공한다. 기준은 `exam_sessions.status = 'IN_PROGRESS'`다. 만료 시각(`expires_at`)이 지난 세션은 응시 중으로 보지 않는다. 시험 중 어떤 검색·답변을 막을지는 검색 쪽이 정한다. 구현: `app/domains/exam/service.py`(검색 PR과 함께) |
| 비전 관제 | yolo 도메인은 exam 도메인의 `get_active_session(db, user_id, session_id)`으로 본인의 진행 중 세션인지 확인한다(2.1절) |
| 튜터 연결 | 시험 화면의 튜터 버튼은 `mode = EXAM`, `exam_session_id`로 스레드를 만든다(스레드 생성은 튜터 담당) |

### 1.5 스키마 변경 (ERD 대비)

`migrations/`의 `0005_exam_multi_answer_scored`로 적용한다. 내용은 아래 SQL과 같다.

```sql
-- 기존 문항은 TRUE로 채운 뒤 기본값을 뺀다(ERD에 기본값 없음)
ALTER TABLE exam_questions ADD COLUMN is_scored BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE exam_questions ALTER COLUMN is_scored DROP DEFAULT;

-- 해설을 문항에서 선택지로 옮긴다(정답 선택지에만 복사)
ALTER TABLE exam_options ADD COLUMN explanation TEXT NULL;
UPDATE exam_options o SET explanation = q.explanation
    FROM exam_questions q WHERE o.question_id = q.id AND o.is_correct;
ALTER TABLE exam_questions DROP COLUMN explanation;

-- 답안: 선택지마다 1행, 정답 여부는 저장하지 않음
DELETE FROM exam_answers WHERE option_id IS NULL;  -- 미응답은 '행 없음'으로 표현
ALTER TABLE exam_answers ALTER COLUMN option_id SET NOT NULL;
ALTER TABLE exam_answers DROP CONSTRAINT exam_answers_pkey;
ALTER TABLE exam_answers ADD CONSTRAINT exam_answers_pkey PRIMARY KEY (session_id, question_id, option_id);
ALTER TABLE exam_answers DROP COLUMN is_correct;
```

## 2. 비전 관제

### 2.0 실행 위치

- YOLO(ONNX)는 응시자 PC의 브라우저 안에서 `onnxruntime-web`(WASM)으로 실행한다. 시험 화면이 카메라 입력과 추론을 맡고, 별도 프로그램은 설치하지 않는다.
- 배포 모델은 `yolov8n-int8-v1`(`yolov8n_int8_320.onnx`, [yolo/decisions.md](../yolo/decisions.md) 5장)이다. 프론트엔드 `public/models/`에서 내려받고, 같은 이름을 `vision_model_versions`에 등록한다: `python -m app.domains.exam.seed model --file <모델 파일>`.
- 브라우저 판정은 측정 스크립트와 같다: 320×320 letterbox, person 점수 0.5 이상이면 착석. 5 FPS로 추론하고 같은 판정이 3프레임 이어져야 상태를 바꾼다.
- 영상은 브라우저 밖으로 보내지 않는다. 서버에는 상태만 보낸다.
- Heartbeat와 상태 이벤트는 시험 화면과 같은 로그인 토큰(Bearer)으로 호출한다.

### 2.1 Heartbeat와 상태 이벤트

응시 PC는 10초마다 Heartbeat를, 자리·장치 상태가 바뀌면 즉시 상태 이벤트를 보낸다. 둘 다 `204`를 돌려준다.

```http
POST /api/exam-sessions/{session_id}/yolo-heartbeats
```

```json
{
  "seat_state": "SEATED",
  "health": "OK",
  "model_version": "yolov8n-int8-v1",
  "fps": 5.1,
  "confidence": 0.91,
  "last_inference_at": "2026-12-22T05:00:09.800Z",
  "sent_at": "2026-12-22T05:00:10.000Z"
}
```

```http
POST /api/exam-sessions/{session_id}/yolo-events
```

```json
{ "seat_state": "AWAY", "health": "OK", "occurred_at": "...", "sent_at": "..." }
```

| 항목 | 값 |
| --- | --- |
| `seat_state` | `SEATED`, `AWAY`, `UNKNOWN` |
| `health`(응시 PC 보고) | `OK`, `CAMERA_ERROR`(카메라 입력 실패), `INFERENCE_ERROR`(추론 실패) |
| `health`(서버 판정) | `INFERENCE_DOWN`(추론 시각 15초 넘게 갱신 없음), `DISCONNECTED`(30초 수신 없음) |

- 서버가 확인할 것(exam 도메인 `get_active_session`):
  - 세션 소유자. 다른 사람의 세션은 `404 EXAM_SESSION_NOT_FOUND`
  - 세션이 `IN_PROGRESS`이고 만료 전인지. 아니면 `409 EXAM_SESSION_CLOSED`
  - Heartbeat의 모델 버전 이름이 `vision_model_versions`에 있는지. 없으면 `409 YOLO_UNKNOWN_MODEL_VERSION`
  - 수강생 전용. 강사·관리자는 `403 AUTH_STUDENT_REQUIRED`. 본문 형식 오류는 `422 YOLO_INVALID_REQUEST`
- 응시 PC 시각(`last_inference_at`, `occurred_at`)은 `수신 시각 - sent_at`만큼 옮겨 서버 시계로 저장한다. 미래 시각은 수신 시각으로, 이벤트 시각은 응시 시작과 직전 이벤트 이후로 자른다.
- `vision_live_status`는 세션당 1행을 갱신한다. `last_heartbeat_at`은 서버 수신 시각이다.
- `vision_events`에는 `(seat_state, health)`가 바뀔 때만 행을 추가한다.
- 장치 이상(`health`가 `OK`가 아님)이면 `seat_state = UNKNOWN`으로 저장해 이탈(`AWAY`)과 구분한다.
- Heartbeat가 `OK`를 보내도 마지막 추론이 15초보다 오래됐으면 `INFERENCE_DOWN`으로 저장한다.
- `DISCONNECTED` 이벤트는 끊긴 시점(마지막 수신 + 30초)으로 세션당 끊길 때마다 한 번만 남긴다. 응시 PC는 끊김을 알릴 수 없으므로 관제 조회(`GET /api/admin/yolo/sessions`)가 끊김을 판정할 때와, 끊겼다가 다시 수신될 때 중 먼저 오는 쪽이 기록한다. 조회 쪽은 `last_heartbeat_at`이 조회 시점 값 그대로이고 아직 `DISCONNECTED`가 아닐 때만 바꾸는 조건부 UPDATE로 관리자 여러 명이 동시에 조회해도 한 번만 기록한다. 브라우저를 강제로 닫고 돌아오지 않아도 관제 화면이 열려 있으면 35초 안에 이력이 남는다(지침서 6장 (1)).
- 원본 영상은 서버에 저장하지 않는다. 자동 감점도 하지 않는다.

### 2.2 관리자 관제

관리자 전용(`require_admin`)이다. 강사·수강생은 `403 AUTH_ADMIN_REQUIRED`다.

| 메서드 | 경로 | 비고 |
| --- | --- | --- |
| `GET` | `/api/admin/yolo/sessions` | 과목별 상태판. 진행 중이고 만료 전인 세션만. 판정 기준과 상태별 수(`in_exam`, `away`, `camera_error`, `inference_down`, `disconnected`)를 전체(`summary`)와 과목별(`courses[].summary`)로 포함. 끊김 판정 시 이벤트 기록(위) |
| `GET` | `/api/admin/yolo/events?session_id=&limit=50` | 상태 이벤트 최근 순. 종료된 세션의 이력 포함. `limit`은 1~1000(관제 화면 50, 더보기 팝업 1000) |

서버 판정(조회 시점 기준, 위에서부터 먼저 맞는 상태):

| 상태 | 판단 기준 | 표시 상태(`display_state`) | 비전 관제 표시 |
| --- | --- | --- | --- |
| 연결 끊김 | Heartbeat가 30초 동안 오지 않는다 | `DISCONNECTED` | 회색 · 연결 끊김 |
| 카메라 오류 | 카메라 권한 거부나 입력 실패를 응시자 PC가 보고한다(`health = CAMERA_ERROR`) | `CAMERA_ERROR` | 회색 · 카메라 오류 |
| 추론 장애 | Heartbeat는 오는데 마지막 추론 시각이 15초 넘게 갱신되지 않는다. 응시자 PC의 추론 실패 보고(`INFERENCE_ERROR`)와 자리 확인 결과 없음(`UNKNOWN`)도 포함 | `INFERENCE_DOWN` | 회색 · 추론 장애 |
| 자리 비움 | 추론은 정상인데 사람이 10초 이어서 검출되지 않는다 | `AWAY` | 빨강 |
| 응시 중 | Heartbeat가 오고 추론이 정상이며 사람이 검출된다. 자리 비움 10초 미만도 여기에 둔다 | `IN_EXAM` | 파랑 |
| 시험 종료 | 답안 제출이나 시간 종료로 응시 세션이 닫힌다 | 없음 | 상태판에서 빠지고 이력에 `제출 완료`·`시간 종료` 이벤트가 남는다 |

- 시험 화면과 추론은 같은 브라우저 페이지에서 돌므로 Heartbeat는 하나로 보낸다. 페이지가 닫히거나 네트워크가 끊기면 둘 다 멈춰 연결 끊김으로 판정된다.
- 자리 비움 지속 시간은 마지막으로 이어진 `AWAY` 이벤트 구간의 시작 시각부터 센다.
- 화면은 5초마다 다시 조회한다(폴링). 종료된 세션은 빠진다.
- 상태판에는 응시자, 시험, 표시 상태, 마지막 수신·추론 시각, 모델 버전, FPS, 신뢰도를 보여 준다. 색과 함께 상태 텍스트를 항상 표시한다. 응시 중이어도 자리 비움이 감지되면 지속 초를 함께 보여 준다.
- 이탈은 관제 화면과 `vision_events` 이력으로만 확인한다. 알람(n8n 등)은 두지 않는다.
- 성능 비교: `vision_benchmarks`에 FP32와 INT8 ONNX 모델을 같은 장치·입력으로 측정해 기록한다(밝음·어두움·역광 × FPS, 지연, 메모리, TP/FP/TN/FN).

### 2.3 미확정 항목 (합의·결정 필요)

- 이력 보관 기간
- 좌석 영역·최소 박스 크기 조건(손만 보이는 프레임 걸러내기, [yolo/decisions.md](../yolo/decisions.md) 3.2절). 지금은 10초 자리 비움 기준으로만 거른다
- 브라우저(WASM)에서 INT8 이득이 PC 네이티브 측정만큼 나오는지 확인
