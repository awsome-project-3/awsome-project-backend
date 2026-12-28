# AWSome 개발 컨벤션

## 이슈

### 이슈 종류

| **종류** | **용도** | **작성 단위** |
| --- | --- | --- |
| 작업 명세서 | 구현 전 전체 작업 범위 정리 | 담당 영역마다 1개 |
| 기능·API | 실제로 구현할 기능과 API 명세 정의 | 기능 또는 API마다 1개 |

### 작성 내용

| **종류** | **필수 내용** |
| --- | --- |
| 작업 명세서 | 담당 영역, 기능별 작업 목록, 확인 항목 |
| 기능·API | 작업 목적, 메서드와 경로, 권한, 요청·응답, 오류 코드, 완료 조건 |

- 기능·API 이슈는 [이슈 템플릿](../ISSUE_TEMPLATE/api_issue_template.md) 사용

### 라벨

이슈마다 작업 종류와 담당 영역 라벨을 하나 이상씩 지정

| **구분** | **라벨** |
| --- | --- |
| 작업 종류 | 작업 명세서 `documentation`, 기능·API `feature`, 그 외 `bug`, `refactor`, `test`, `chore` |
| 담당 영역 | `area:auth`, `area:study`, `area:ai`, `area:harness`, `area:rag`, `area:exam`, `area:admin`, `area:infra`, 그 외 `area:ect` |

### 진행 순서

1. 이슈를 만들고 담당자와 라벨 지정
2. 구현 중 명세가 바뀌면 이슈에 변경 내용 기록
3. PR 본문에 `Closes #이슈번호`를 적어 이슈와 연결
4. 병합 후 이슈가 닫혔는지 확인

## 커밋

### 커밋 메시지 형식

```text
<작업 타입>: <작업 내용>
```

### 작업 타입

| **타입** | **설명** |
| --- | --- |
| `begin` | 프로젝트 시작 |
| `feat` | 새로운 기능 추가 및 구현 |
| `docs` | 문서 파일 추가 및 수정 |
| `add` | 기존 기능에 코드 추가 및 수정 |
| `typos` | 단순 오타 수정 |
| `fix` | 버그 및 에러 수정 |
| `test` | 테스트 코드 작성 및 수정 |
| `rename` | 파일·경로 이동 또는 이름 변경 |
| `refactor` | 코드 리팩토링 |
| `comment` | 주석 추가 및 변경 |
| `remove` | 파일·코드 삭제 |
| `branch` | 브랜치 추가 및 병합 |
| `chore` | 빌드·패키지 관리·환경 설정 변경 |

## 브랜치

### 브랜치 구조

| **브랜치** | **역할** |
| --- | --- |
| `main` | 배포 가능한 안정 버전 관리 |
| `develop` | 개발 중인 기능을 통합하는 브랜치 |
| `feature/기능명` | 개별 기능을 개발하는 브랜치 |

- 브랜치 이름 형식 `feature/기능명-세부기능명`
- 브랜치 이름에서 기능명과 세부기능명은 하이픈(`-`)으로 연결
- 예시 `feature/admin-monitoring`

## 풀 리퀘스트(PR)

### 생성 및 병합

1. 기능 개발 완료 후 `develop`을 대상으로 PR 생성
2. PR 제목은 커밋 메시지와 동일한 형식 사용
3. PR 본문에 작업 내용, 주요 변경 사항, 테스트 결과 작성
4. **리뷰어 1명 이상 승인** 확보
5. 필요한 테스트와 코드 리뷰 완료 후 병합
6. 병합 후 사용이 끝난 기능 브랜치 삭제

### PR 제목 형식

```text
<작업 타입>: <작업 내용>
```

**작성 예시**

```text
feat: 회원가입 API 구현
fix: 로그인 토큰 만료 오류 수정
refactor: 사용자 서비스 구조 개선
docs: API 명세서 업데이트
```

## API URL

### 경로 규칙

- 공통 접두사 `/api` 사용. URL 버전 경로 생략
- FastAPI 상위 `APIRouter`에만 `prefix="/api"` 선언
- 기능별 라우터에는 `/courses`처럼 리소스 경로를 선언한 뒤 상위 라우터에 등록
- 컬렉션 경로는 소문자 복수 명사 사용. 여러 단어는 하이픈(`-`)으로 연결하는 `kebab-case` 사용. 예시 `/tutor-conversations`
- 경로 파라미터는 핸들러 인자와 동일한 `snake_case` 사용
- 경로 끝 슬래시 생략
- 목록 필터링, 정렬, 페이지네이션에 쿼리 파라미터 사용

### URL과 인증·권한 적용

| 구분 | 규칙 |
| --- | --- |
| URL prefix | 리소스·업무 경로 구분에 사용. 예시 `/api/admin/users` |
| 접근 제한 | 서버의 `Depends`로 요청마다 인증·역할 검사 |
| 동일 권한의 API 묶음 | `APIRouter(dependencies=[Depends(권한의존성)])`에 공통 검사 선언 |
| 사용자 정보가 필요한 API | 핸들러 인자에 `Annotated[CurrentUser, Depends(권한의존성)]` 선언 |
| 개별 API 권한 | 데코레이터의 `dependencies` 또는 핸들러 인자에 명시 |
| 기본 접근 정책 | `app/api/router.py`의 `protected_router`에 등록한 API는 로그인 필수. 새 도메인 라우터의 기본 등록 위치 |
| 공개 API | 로그인 등 인증 없이 호출할 API만 `public_router`에 등록. `tests/test_api_access.py`의 `PUBLIC_OPERATIONS`에 함께 기재 |
| 권한 계층 | 라우터에 선언된 의존성은 하위 API에도 누적 적용. 다른 역할이 필요한 API는 별도 라우터에 배치 |
| 리소스 권한 | 수강 여부·강의 담당 여부·소유권은 검증된 사용자 ID로 도메인 서비스에서 확인 |
| 요청자 ID | 경로·쿼리·본문으로 받지 않음. `Depends`로 받은 `user.id` 사용. 본인 데이터는 `/me` 형태 예시 `GET /api/enrollments/me` |
| 다른 사용자 지정 | 관리 기능에서만 경로에 대상 사용자 ID 사용. 예시 `GET /api/admin/users/{user_id}` + `require_admin` |
| 역할 이름 prefix | 한 역할 전용 묶음(`/admin`)에만 사용. 여러 역할이 쓰는 리소스는 리소스 이름 prefix + API별 역할 선언 |
| 내부 API | `/internal` prefix와 함께 별도의 호출자 인증 및 접근 정책 적용 |

공통 의존성 가져오기 경로는 `app.api.dependencies`. `get_current_user`, `require_student`, `require_instructor`, `require_admin` 사용.

```python
from fastapi import APIRouter, Depends

from app.api.dependencies import require_admin

# 관리자 전용 도메인 라우터 구성 예시. 상위 /api 라우터에 등록
router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_admin)],
)
```

요청 흐름도, 역할 선언 예시, 새 API 체크리스트는 [인증·인가 설계](auth/decisions.md#api-접근-제어) 참조.

### HTTP 메서드

| 메서드 | 용도 |
| --- | --- |
| `GET` | 조회 |
| `POST` | 생성 |
| `PATCH` | 일부 수정 |
| `DELETE` | 삭제 |

### 엔드포인트 예시

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| `GET` | `/api/courses` | 학습 과정 목록 조회 |
| `GET` | `/api/courses/{course_id}/lessons` | 과정별 단원 조회 |
| `POST` | `/api/tutor-conversations/{conversation_id}/messages` | AI 튜터에게 질문 전송 |
| `POST` | `/api/mock-exams/{exam_id}/attempts` | 모의시험 응시 시작 |

## 코드 컨벤션

### 타입 힌트

| 대상 | 규칙 | 예시 |
| --- | --- | --- |
| 라우터·서비스·리포지토리 함수 | 매개변수와 반환 타입 명시. `self`와 `cls`의 타입 표기는 생략 | `def get_course(course_id: int) -> Course \| None:` |
| 반환값이 없는 함수 | 반환 타입을 `None`으로 명시 | `def log_access(course_id: int) -> None:` |
| 목록 | 원소 타입까지 명시 | `list[Course]` |
| 요청·응답 스키마 | Pydantic 모델의 각 필드에 타입 명시 | `title: str` |
| 지역 변수 | 초깃값만으로 타입이 분명하면 생략 | `count = 0` |

- 조회 결과가 없을 수 있으면 `Course | None`처럼 표기
- 구체적인 타입을 알 수 있으면 해당 타입 사용, 필요한 경우에만 `Any` 사용

## 설계 결정 공유

- 구현 전 공통 컨벤션과 담당 도메인의 `decisions.md` 확인
- 도메인 간 연동 변경 전 연동 대상 도메인의 관련 결정 확인
- 도메인별 결정은 `.github/docs/<도메인>/decisions.md`에 기록
- 연동 규격은 담당 도메인 문서에 기록하고, 사용하는 도메인 문서에는 원본 링크 추가
- 다른 도메인에 영향을 주는 변경은 관련 문서와 함께 PR에 반영하고 해당 담당자에게 리뷰 요청
