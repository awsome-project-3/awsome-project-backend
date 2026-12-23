# AI가 질문하기 설계 결정

완료한 단원의 객관식 문제를 풀고 바로 채점과 해설을 받는 기능.

| 항목 | 내용 |
| --- | --- |
| 담당 | 최재우 |
| 코드 위치 | `app/domains/practice/` |
| 테이블 | `ai_questions`, `ai_question_options`, `ai_question_sources`, `practice_sets`, `practice_answers` |
| 상위 이슈 | #2 (T-35) |

## 결정 사항

- **문제는 미리 정해 두고 등록.** 단원마다 3문제, 모두 12문제. 개발 기간이 짧아 AI가 실시간으로 만드는 방식은 추후 적용. 테이블과 API는 그대로 사용 가능
- 문제 원본은 `content/aws-saa/practice/questions.json`. 정답이 튜터 검색에 나오지 않도록 RAG에 적재하지 않음
- 고정 문제는 `ai_questions.generated_model`에 `FIXED` 저장
- 한 번에 3문제. 풀던 문제가 있으면 이어서 풀고, 모두 풀면 다음에 새로 시작
- 재응시는 횟수 제한 없음. 화면에는 단원마다 가장 최근 결과만 표시. 이전 풀이는 이의신청이 참조하므로 DB에 유지
- 완료한 단원(`chapter_progress.status = 'COMPLETED'`)의 문제만 풀이 가능
- 채점은 정답 선택지와 비교. AI 호출 없음
- **정답, 해설, 근거는 답을 제출한 문제에만 제공.** 제출한 답은 변경 불가
- 해설은 선택지마다 `ai_question_options.explanation`에 저장
- 근거는 학습 자료 청크만 가능. `ai_question_sources`가 `document_chunks`를 참조하기 때문
- 모의시험 중에는 풀이와 조회 모두 거부. 시험 문항의 힌트가 될 수 있기 때문
- 풀이 시작 전에는 어떤 문제인지 저장하지 않음. 단원의 사용 중인 문제를 등록 순서대로 3개 사용

## 문제 등록

```bash
python -m app.domains.practice.seed
```

- 학습 자료 적재 후 실행. 근거 청크는 문서 제목과 소제목으로 검색
- DB에 없는 문제만 등록하므로 여러 번 실행해도 안전

## API

모두 수강생 전용.

| 메서드와 경로 | 용도 |
| --- | --- |
| `POST /api/practice-sets` | 풀이 시작 또는 이어서 풀기. 요청 `chapter_id` |
| `GET /api/practice-sets` | 단원마다 가장 최근에 끝낸 풀이와 푸는 중인 풀이. 점수만 제공 |
| `GET /api/practice-sets/{practice_set_id}` | 풀이 조회 |
| `POST /api/practice-sets/{practice_set_id}/answers` | 문제 하나의 답 제출과 채점. 요청 `question_id`, `option_id` |

목록을 제외한 세 API는 문제와 채점 현황을 포함한 풀이 전체 반환.

## 오류 코드

| 코드 | HTTP | 발생 조건 |
| --- | --- | --- |
| `PRACTICE_INVALID_REQUEST` | 422 | 입력 검증 실패 |
| `PRACTICE_INVALID_ANSWER` | 422 | 이 풀이에 없는 문제이거나 문제에 없는 선택지 |
| `PRACTICE_CHAPTER_NOT_COMPLETED` | 403 | 완료하지 않았거나 없는 단원 |
| `PRACTICE_NO_QUESTIONS` | 404 | 단원에 등록한 문제 없음 |
| `PRACTICE_SET_NOT_FOUND` | 404 | 없거나 다른 학생의 풀이 |
| `PRACTICE_ALREADY_ANSWERED` | 409 | 이미 답을 제출한 문제 |
| `PRACTICE_EXAM_IN_PROGRESS` | 409 | 모의시험 응시 중 |

## 배포 전 확인

ERD에 추가된 선택지별 해설 컬럼이 DB에 필요. `migrations/`의 `0007_ai_option_explanation`으로 적용.

```sql
ALTER TABLE ai_question_options ADD COLUMN IF NOT EXISTS explanation TEXT;
```
