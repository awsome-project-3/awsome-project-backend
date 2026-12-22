# 학습 진도(learning) 설계 결정

학습하기 화면의 섹션 완료와 진도율을 DB에 저장한다. 강의 목차·본문 조회는 `content` 도메인이 담당한다.

## API

| 메서드 | 경로 | 용도 | 권한 |
| --- | --- | --- | --- |
| `GET` | `/api/courses/{course_id}/progress` | 로그인한 수강생의 강의별 진도 조회 | 학생, 수강 등록 필수 |
| `POST` | `/api/sections/{section_id}/completion` | 섹션 완료 기록 후 갱신된 강의 진도 반환 | 학생, 수강 등록 필수 |

두 API 모두 같은 응답(`CourseProgressOut`)을 반환한다.

| 필드 | 설명 |
| --- | --- |
| `course_id` | 강의 ID |
| `total_sections`, `completed_sections` | 강의 전체 섹션 수, 완료한 섹션 수 |
| `completed_section_ids` | 완료한 섹션 ID 목록(학습 순서) |
| `current_section_id` | 현재 섹션. 학습 순서상 첫 미완료 섹션. 모두 완료했으면 `null` |
| `total_chapters`, `completed_chapter_ids` | 강의 전체 단원 수, 완료한 단원 ID 목록 |
| `percent` | 진도율(%). 완료 섹션 수 / 전체 섹션 수를 반올림한 정수. 프론트 `Math.round`와 같은 결과 |

## 진도 규칙

| 항목 | 결정 |
| --- | --- |
| 진도율 기준 | 섹션 완료. 본문 준비 여부와 관계없이 DB `sections`의 전체 섹션 수를 분모로 사용 |
| 섹션 완료 저장 | `section_completions`에 저장. 이미 완료한 섹션을 다시 요청하면 기록을 바꾸지 않고 현재 진도 반환(200). 처음 완료한 시각 유지 |
| 완료 취소 | 지원하지 않음 |
| 단원 진도 | 단원의 섹션을 처음 완료하면 `chapter_progress`에 `IN_PROGRESS` 생성. 단원의 모든 섹션을 완료하면 `COMPLETED`와 `completed_at` 기록 |
| 동시 요청 | 단원 진도 행을 `SELECT ... FOR UPDATE`로 잠근 뒤 남은 섹션 수를 확인. 같은 단원의 마지막 섹션들이 동시에 완료돼도 단원 완료를 놓치지 않음 |
| 학습 순서 | 단원 번호, 섹션 순서(`chapters.chapter_no`, `sections.sort_order`) |
| 섹션 잠금 | 학습 가능한 섹션은 완료한 섹션과 현재 섹션뿐. 예시로 3.3이 현재 섹션이면 3.4 이후는 잠김. 완료한 이전 섹션은 다시 볼 수 있음(복습) |
| 잠금 적용 위치 | 섹션 완료 API는 `LEARNING_SECTION_LOCKED` 반환. 목차 API(`content`)는 섹션마다 `locked` 표시, 본문 API는 `CONTENT_SECTION_LOCKED` 반환. 규칙은 `learning.service.accessible_section_ids` 하나로 관리 |
| 본문 없는 섹션 | 잠금 규칙은 DB 섹션 기준이라 본문 없는 섹션도 완료해야 다음으로 넘어감. 현재 강의는 14개 섹션 모두 본문 있음. 본문 없는 섹션을 중간에 추가하면 규칙 재검토 |
| 마지막 학습 위치 | DB에 저장하지 않음. 프론트 `localStorage` 유지 |

`chapter_progress.status = 'COMPLETED'`는 RAG 검색의 완료 단원 범위(`app/domains/rag/search_repository.py`)가 읽는다. 단원 완료 기준을 바꾸면 RAG 담당과 함께 검토한다.

## 오류

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `LEARNING_COURSE_NOT_FOUND` | 404 | 진도 조회 시 강의가 없음 |
| `LEARNING_SECTION_NOT_FOUND` | 404 | 섹션 완료 시 섹션이 없음 |
| `LEARNING_NOT_ENROLLED` | 403 | 수강 등록하지 않은 강의의 진도 조회·섹션 완료 |
| `LEARNING_SECTION_LOCKED` | 403 | 잠긴 섹션(현재 섹션 이후)의 완료 요청 |
| `AUTH_STUDENT_REQUIRED` | 403 | 강사·관리자가 호출 |

## 테이블

`courses`, `chapters`, `sections`, `enrollments`는 다른 도메인의 테이블이라 ORM 모델을 import하지 않고 경량 테이블 참조로 읽는다. `section_completions`, `chapter_progress`는 이 도메인이 쓴다.

## 후속 범위

- 수강 강의 목록 API(`GET /api/enrollments/me`). 프론트는 현재 `VITE_STUDY_COURSE_IDS` 환경 변수 사용
