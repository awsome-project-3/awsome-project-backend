# 강의 본문 원본

학습하기 화면에 보이는 본문과 AI 튜터가 검색하는 학습 자료는 이 폴더의 Markdown 하나에서 나온다.

- 화면: 프론트엔드가 섹션 파일을 그대로 렌더링한다. `##` 소제목 하나가 한 쪽이다.
- RAG: `build-content`가 섹션 파일을 HTML로 바꾸고, 기존 `ingest`가 LEARNING_MATERIAL로 적재한다.

```mermaid
flowchart LR
    A["content/aws-saa/chapter-N/N.M-*.md"] -->|"프론트엔드 렌더링"| B["학습하기 화면<br/>## = 한 쪽, mermaid = 그림"]
    A -->|"cli build-content"| C["data/rag/upload/content/<br/>course-N.M.html · manifest.jsonl · toc.json"]
    C -->|"cli ingest --manifest"| D["documents(LEARNING_MATERIAL, UPLOAD)<br/>chunker_v2 → 임베딩 → pgvector"]
    D -->|"purpose=LEARN 검색"| E["AI 튜터 근거<br/>heading_path = 섹션 > 소제목"]
```

## 폴더 구조

```text
content/aws-saa/
  chapter-1/1.1-access.md        # task 1.1 → 1단원 1번 섹션
  chapter-1/1.2-workload-network.md
  ...
  chapter-4/4.4-network.md
```

`task`는 `dev_seed.CURRICULUM`(4단원·14섹션)의 `단원.섹션` 번호다. `ingest`가 `resolve_task()`로 실제 `section_id`를 찾는다. 커리큘럼이 바뀌면 파일의 `task`와 폴더를 함께 바꾼다.

## 파일 형식

```markdown
---
task: 3.2
title: 고성능의 탄력적인 컴퓨팅 솔루션 설계
subtitle: 수요에 맞춰 늘리고 줄이기
summary: 화면 상단과 목차에 쓰는 한 문장 요약
objectives:
  - 학습 목표 1
  - 학습 목표 2
estimated_minutes: 25
probe: 적재 검증용 질문. 이 섹션이 1위로 나와야 하는 질문
references:
  - https://docs.aws.amazon.com/...
---

# 3.2 고성능의 탄력적인 컴퓨팅 솔루션 설계

도입 문단.

## 1. 첫 번째 쪽 제목
...
```

| 항목 | 필수 | 용도 |
| --- | --- | --- |
| `task` | O | 단원·섹션 매핑. 폴더 `chapter-N`과 일치해야 한다 |
| `title` | O | 시험 안내서의 작업 이름(= 시드의 섹션 이름). `# {task} {title}` 줄과 같아야 한다 |
| `subtitle` | | 화면 제목 옆 부제 |
| `summary`, `objectives`, `estimated_minutes` | O | 목차·섹션 상단 표시(`toc.json`) |
| `probe` | O | `cli verify`의 Hit@K 질문 |
| `references` | | 근거로 삼은 AWS 공식 문서. 본문에 링크를 넣지 않고 여기에 둔다 |

## 허용 문법

빌드는 아래 문법만 받는다. 그 밖의 문법은 `CONTENT_INVALID`로 실패한다.

- 제목: `#`(파일당 1개), `##`(쪽), `###`(쪽 안의 소제목). `####` 이하는 사용하지 않는다
- 문단, `- ` 목록, `1. ` 번호 목록, `> ` 인용(시험 팁 등), 표
- 인라인: `**굵게**`, `` `코드` ``
- 코드 블록: ` ```mermaid `(그림), 그 밖의 언어(CLI·JSON 예시)
- 사용하지 않는 것: HTML 태그, 이미지 `![]()`, 링크 `[]()`

## 그림(mermaid)

그림 번호는 `[그림 단원-순번]`으로 자동으로 붙는다. 블록 맨 위에 캡션과 설명을 반드시 둔다.

````text
```mermaid
%% caption: 조정 방식별 인스턴스 수 변화
%% alt: 대상 추적은 CPU 50%를 유지하도록 인스턴스를 늘리고 줄이며, 예약 조정은 정해진 시각에 용량을 바꾼다.
flowchart LR
    ...
```
````

- `caption`: 화면의 그림 아래 문구
- `alt`: 그림이 말하는 내용을 한두 문장으로. 벡터 검색은 그림을 읽지 못하므로 RAG에는 이 문장이 들어간다
- 노드 이름은 `A["설명"]`처럼 큰따옴표로 감싼다(괄호·특수 문자 오류 방지)

## 작성 기준

- 출처는 AWS 공식 문서다. 문장을 옮기지 않고 시험 관점으로 다시 쓴다. 근거 문서는 `references`에 둔다
- 한 섹션 4~6쪽(`##`), 쪽마다 약 300~500자 본문. 청크 목표 400토큰과 맞아 쪽 하나가 청크 1~2개가 된다
- 쪽 제목만 읽어도 무엇을 다루는지 알 수 있게 쓴다. 청크의 `heading_path`가 AI 튜터 인용 문구가 된다
- 마지막 두 쪽은 `## 시험 포인트`(문제 키워드 → 정답 서비스 표)와 `## 정리`로 고정한다
- 숫자(한도, 기간, 비율)는 공식 문서로 확인한 값만 쓴다

## 빌드·적재

```bash
python -m app.domains.rag.cli build-content
python -m app.domains.rag.cli ingest --manifest data/rag/upload/content/manifest.jsonl --input-dir data/rag/upload/content
python -m app.domains.rag.cli verify --manifest data/rag/upload/content/manifest.jsonl
```

같은 원본이면 같은 HTML이 나오므로 다시 적재해도 `UNCHANGED`다. 본문을 고치면 새 버전으로 적재되고 활성 버전이 바뀐다. 청크 경계가 바뀌면 재처리는 실패하므로(decisions.md 3절) 고친 본문은 `ingest`로 새 버전을 만든다.

## 화면 API

학습하기 화면은 이 폴더의 원본을 API로 받는다(`app/domains/content/`). 서버가 원본 파일을 직접 읽으며, 원본은 배포 단위로 바뀌므로 프로세스 안에서 캐시한다. 다른 경로를 쓰려면 `CONTENT_ROOT`를 설정한다.

| 메서드 | 경로 | 응답 |
| --- | --- | --- |
| `GET` | `/api/courses/{course_id}/chapters` | 단원 → 섹션 목차. 섹션마다 `task`, `title`, `subtitle`, `summary`, `estimated_minutes`, `page_titles`, `has_content` |
| `GET` | `/api/sections/{section_id}/content` | 섹션 본문. `intro`(도입 문단), `pages[]`(`##` 단위 쪽: `title`, `markdown`, `figures[]`), `objectives`, `references`, `prev_section_id`, `next_section_id` |

- 단원·섹션 이름과 순서는 DB(`chapters`, `sections`)가 기준이다. 본문 파일은 `task`(단원 번호.섹션 순서)로 연결한다.
- `pages[].markdown`은 `##` 줄을 뺀 본문이다. 그림은 ```` ```mermaid ```` 블록 그대로 들어 있고, 번호와 캡션은 `figures[]`에 있다.
- 접근: `protected_router`에 등록되어 로그인이 필요하다(Bearer). 역할은 `require_student`로 학생만 허용하고, 수강 등록한 강의만 볼 수 있다. 강사·관리자는 거부한다.

| 코드 | HTTP | 상황 |
| --- | --- | --- |
| `CONTENT_COURSE_NOT_FOUND` | 404 | 없는 강의 |
| `CONTENT_SECTION_NOT_FOUND` | 404 | 없는 섹션 |
| `CONTENT_NOT_READY` | 404 | DB에 섹션은 있지만 본문 파일이 없음 |
| `CONTENT_NOT_ENROLLED` | 403 | 수강 등록하지 않은 강의를 조회한 학생 |
| `AUTH_STUDENT_REQUIRED` | 403 | 강사·관리자(공통 역할 검사) |
| `AUTH_REQUIRED` | 401 | 로그인하지 않은 요청(공통 로그인 검사) |
| `CONTENT_UNAVAILABLE` | 500 | 원본 파일이 형식 규칙을 어김(배포 전 `build-content`·테스트로 막는다) |
