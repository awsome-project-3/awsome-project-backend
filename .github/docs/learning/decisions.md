# 학습 진도(learning) 설계 결정

수강 신청과 학습하기 화면의 섹션 완료·진도율을 DB에 저장한다. 강의 목차·본문 조회는 `content` 도메인이 담당한다.

## API

| 메서드 | 경로 | 용도 | 권한 |
| --- | --- | --- | --- |
| `GET` | `/api/courses` | 수강 신청을 받는 강의 목록(`CourseListOut`). 강의마다 단원·섹션 수와 수강 신청 여부(`enrolled`). `keyword`(최대 100자)를 주면 강의 이름·코드 부분 일치(대소문자 무시, 앞뒤 공백 무시, `%`·`_`는 글자 그대로) | 학생 |
| `POST` | `/api/courses/{course_id}/enrollment` | 수강 신청. 201과 수강 정보(`EnrollmentOut`) 반환 | 학생 |
| `GET` | `/api/enrollments/me` | 로그인한 수강생이 신청한 강의 목록(`MyEnrollmentsOut`) | 학생 |
| `GET` | `/api/courses/{course_id}/progress` | 로그인한 수강생의 강의별 진도 조회 | 학생, 수강 등록 필수 |
| `POST` | `/api/sections/{section_id}/completion` | 섹션 완료 기록 후 갱신된 강의 진도 반환 | 학생, 수강 등록 필수 |
| `GET` | `/api/courses/{course_id}/stats` | 진도 보기 화면의 학습 통계(`CourseStatsOut`) | 학생, 수강 등록 필수 |

진도 조회·섹션 완료 API는 같은 응답(`CourseProgressOut`)을 반환한다.

| 필드 | 설명 |
| --- | --- |
| `course_id` | 강의 ID |
| `status` | 수강 상태. `IN_PROGRESS`(수강 중), `COMPLETED`(강의의 모든 단원 완료) |
| `completed_at` | 수강 완료 시각. `COMPLETED`일 때만 값이 있음 |
| `total_sections`, `completed_sections` | 강의 전체 섹션 수, 완료한 섹션 수 |
| `completed_section_ids` | 완료한 섹션 ID 목록(학습 순서) |
| `current_section_id` | 현재 섹션. 학습 순서상 첫 미완료 섹션. 모두 완료했으면 `null` |
| `total_chapters`, `completed_chapter_ids` | 강의 전체 단원 수, 완료한 단원 ID 목록 |
| `percent` | 진도율(%). 완료 섹션 수 / 전체 섹션 수를 반올림한 정수. 프론트 `Math.round`와 같은 결과 |

## 수강 신청·내 수강 목록

| 항목 | 결정 |
| --- | --- |
| 신청 대상 | `courses.status = 'ACTIVE'`인 강의만. 없는 강의와 ACTIVE가 아닌 강의는 구분하지 않고 `LEARNING_COURSE_NOT_FOUND`(404) |
| 중복 신청 | `LEARNING_ALREADY_ENROLLED`(409). `INSERT ... ON CONFLICT DO NOTHING RETURNING`으로 동시 요청에도 수강 행은 하나 |
| 신청 후 | `enrollments`에 `IN_PROGRESS`로 저장. 바로 목차·본문(`content`)·진도·튜터 API 사용 가능 |
| 수강 취소 | 지원하지 않음 |
| 비활성 강의 | 이미 수강 중인 학생은 강의가 ACTIVE가 아니게 돼도 목차·본문·진도를 계속 볼 수 있음. 새 신청만 막음 |
| 강의 목록 | `courses.status = 'ACTIVE'`인 강의만 강의 ID 순. ACTIVE가 아닌 강의는 수강 중이어도 넣지 않음(내 수강 목록에서 조회). 신청 대상과 같은 기준 |
| 내 수강 목록 | 본인 `enrollments`만 최근 신청 순. 강의 코드·이름, 신청 시각, 수강 상태·완료 시각, 전체·완료 섹션 수, 진도율 포함. 진도율 계산은 진도 조회 API와 같음 |

`EnrollmentOut`의 `course_id`, `course_code`, `course_title`은 목차 API(`CourseChaptersOut`)와 같은 이름이다.

학습 통계 API(`CourseStatsOut`)는 진도 보기 화면의 숫자 카드용이다.

| 필드 | 설명 |
| --- | --- |
| `tutor_question_count` | 학습 중 AI 튜터에게 보낸 질문 수. `tutor_threads.mode = 'LEARNING'`인 대화의 `tutor_messages.role = 'USER'` 수. 모의시험 중 대화(`EXAM`)는 제외 |
| `streak_days` | 연속 학습일. 섹션을 완료한 날(한국 시간, `section_completions.completed_at`)이 오늘부터 하루도 빠짐없이 이어진 일수. 오늘 아직 학습하지 않았으면 어제부터 셈. 끊겼으면 0 |
| `last_studied_on` | 마지막으로 섹션을 완료한 날(한국 시간). 없으면 `null` |
| `practice_answered_count`, `practice_correct_count` | 완료한 단원(`chapter_progress.status = 'COMPLETED'`)의 AI가 질문하기 답안 수와 정답 수. 재응시를 포함한 모든 풀이(`practice_sets.kind = 'PRACTICE'`)의 `practice_answers`. 진도 보기의 퀴즈 정답률 |
| `exam_session_id`, `exam_ended_at` | 단원별 점수의 기준인 가장 최근에 끝난(`SUBMITTED`, `TIMED_OUT`) 모의시험 세션. 없으면 `null` |
| `exam_chapter_scores` | 그 세션의 단원별 채점 문항 수(`total`)와 정답 수(`correct`). 단원은 `exam_questions.chapter_id`, 채점 문항(`is_scored`)만. 채점은 exam과 같음(복수 선택은 정답 집합과 같아야 정답, 미응답은 오답). 진도 보기의 약점 단원과 학습 제안 기준 |

연속 학습일은 처음 완료한 시각만 남기므로(복습은 기록되지 않음) 복습만 한 날은 학습일로 세지 않는다. 튜터·AI가 질문하기·모의시험 테이블은 경량 테이블 참조로 읽기만 한다. 응시 중 시간이 지난 세션은 exam이 닫기 전까지 집계하지 않는다.

## 진도 규칙

| 항목 | 결정 |
| --- | --- |
| 진도율 기준 | 섹션 완료. 본문 준비 여부와 관계없이 DB `sections`의 전체 섹션 수를 분모로 사용 |
| 섹션 완료 저장 | `section_completions`에 저장. 이미 완료한 섹션을 다시 요청하면 기록을 바꾸지 않고 현재 진도 반환(200). 처음 완료한 시각 유지 |
| 완료 취소 | 지원하지 않음 |
| 단원 진도 | 단원의 섹션을 처음 완료하면 `chapter_progress`에 `IN_PROGRESS` 생성. 단원의 모든 섹션을 완료하면 `COMPLETED`와 `completed_at` 기록 |
| 수강 완료 | `enrollments.status` 기본값 `IN_PROGRESS`. 강의의 모든 단원을 완료하면 `COMPLETED`와 `completed_at` 기록. 이후 복습으로 섹션을 다시 완료해도 완료 시각 유지 |
| 동시 요청 | 섹션 완료 처리 시작 시 수강 행을 `SELECT ... FOR UPDATE`로 잠가 같은 학생·강의의 요청을 하나씩 처리. 동시에 완료돼도 단원 완료·수강 완료를 놓치지 않음 |
| 학습 순서 | 단원 번호, 섹션 순서(`chapters.chapter_no`, `sections.sort_order`) |
| 섹션 잠금 | 학습 가능한 섹션은 완료한 섹션과 현재 섹션뿐. 예시로 3.3이 현재 섹션이면 3.4 이후는 잠김. 완료한 이전 섹션은 다시 볼 수 있음(복습) |
| 잠금 적용 위치 | 섹션 완료 API는 `LEARNING_SECTION_LOCKED` 반환. 목차 API(`content`)는 섹션마다 `locked` 표시, 본문 API는 `CONTENT_SECTION_LOCKED` 반환. 규칙은 `learning.service.accessible_section_ids` 하나로 관리 |
| 본문 없는 섹션 | 잠금 규칙은 DB 섹션 기준이라 본문 없는 섹션도 완료해야 다음으로 넘어감. 현재 강의는 14개 섹션 모두 본문 있음. 본문 없는 섹션을 중간에 추가하면 규칙 재검토 |
| 마지막 학습 위치 | DB에 저장하지 않음. 프론트 `localStorage` 유지 |

`chapter_progress.status = 'COMPLETED'`는 RAG 검색의 완료 단원 범위(`app/domains/rag/search_repository.py`)가 읽는다. 단원 완료 기준을 바꾸면 RAG 담당과 함께 검토한다.

## 오류

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `LEARNING_COURSE_NOT_FOUND` | 404 | 진도 조회 시 강의가 없음. 수강 신청 시 강의가 없거나 ACTIVE가 아님 |
| `LEARNING_SECTION_NOT_FOUND` | 404 | 섹션 완료 시 섹션이 없음 |
| `LEARNING_NOT_ENROLLED` | 403 | 수강 등록하지 않은 강의의 진도 조회·섹션 완료 |
| `LEARNING_SECTION_LOCKED` | 403 | 잠긴 섹션(현재 섹션 이후)의 완료 요청 |
| `LEARNING_ALREADY_ENROLLED` | 409 | 이미 수강 신청한 강의를 다시 신청 |
| `AUTH_STUDENT_REQUIRED` | 403 | 강사·관리자가 호출 |

## 테이블

`courses`, `chapters`, `sections`, `enrollments`는 다른 도메인의 테이블이라 ORM 모델을 import하지 않고 경량 테이블 참조로 읽는다. `enrollments`(수강 신청), `section_completions`, `chapter_progress`는 이 도메인이 쓴다.

`enrollments.status`·`completed_at`은 마이그레이션 `0004_enrollment_completion`으로 추가한다.

| 제약 | 내용 |
| --- | --- |
| `ck_enrollments_status` | `status IN ('IN_PROGRESS', 'COMPLETED')` |
| `ck_enrollments_completed_at` | `COMPLETED`일 때만 `completed_at` 값 있음 |

마이그레이션은 이미 강의의 모든 섹션을 완료한 수강을 마지막 섹션 완료 시각으로 `COMPLETED` 처리한다.

## 강의 목록 검색

`GET /api/courses?keyword=`는 강의 이름·코드를 `ILIKE '%검색어%'`(대소문자 무시, `%`·`_`·`\` 이스케이프)로 찾는다.

| 항목 | 결정 |
| --- | --- |
| 인덱스 | `pg_trgm` 확장의 GIN 인덱스 `ix_courses_title_trgm`, `ix_courses_code_trgm`(`gin_trgm_ops`). 마이그레이션 `0006_course_search_trgm` |
| 쿼리 | 그대로 `ILIKE`. PostgreSQL이 trigram 인덱스로 처리한다(`Bitmap Index Scan` 확인). 강의 수가 적으면 플래너는 전체 스캔을 고른다 |
| 한글 | DB 로케일 `en_US.utf8`에서 한글도 trigram으로 쪼개진다 |
| 짧은 검색어 | 2글자 이하는 trigram이 없어 인덱스 효과가 작다. 결과는 같다 |
| 전문 검색(`tsvector`) | 쓰지 않음. 기본 설정에 한국어 형태소 분석기가 없어 `iam으로`처럼 조사가 붙은 채 쪼개지고, 부분 일치가 안 된다 |

### 스키마 변경 (ERD 대비)

`migrations/`의 `0006_course_search_trgm`으로 적용한다. 내용은 아래 SQL과 같다. 인덱스가 없어도 검색 결과는 같고 속도만 다르다.

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS ix_courses_title_trgm ON courses USING gin (title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_courses_code_trgm ON courses USING gin (code gin_trgm_ops);
```

되돌릴 때:

```sql
DROP INDEX IF EXISTS ix_courses_code_trgm;
DROP INDEX IF EXISTS ix_courses_title_trgm;
```

`CREATE EXTENSION`은 DB 소유자나 슈퍼유저 권한이 필요하다(RDS는 `rds_superuser`). 권한이 없으면 DB 담당에게 요청한다.

## 예시 강의 seed

강의 목록·검색 확인용으로 강의 7개와 목차(`AWS-CLF`, `AWS-DVA`, `AWS-SOA`, `AWS-SAP`, `AWS-BASIC`, `AWS-NET`, `AWS-SEC`)를 넣는다. 로컬·개발 DB 전용이다.

```bash
python -m app.domains.learning.course_seed [--instructor-email 강사이메일]
```

- 강의(`courses`)와 단원(`chapters`)·섹션(`sections`) 제목을 넣는다. 섹션 본문은 없어서 학습 화면에서는 '준비 중'으로 보인다.
- `ACTIVE`로 넣는다. 강의 코드가 이미 있으면 강의는 건너뛰고, 단원이 하나도 없는 강의에만 목차를 넣는다. 여러 번 실행해도 같다.
- 담당 강사를 생략하면 강사(`INSTRUCTOR`) 중 ID가 가장 작은 사용자다.

## 후속 범위

- 프론트의 `VITE_STUDY_COURSE_IDS` 환경 변수를 `GET /api/enrollments/me`로 교체
- 신청 가능한 전체 강의 목록 API(수강 신청 화면용)
