# AWSome 백엔드 코드 구조와 계층 설계

AWSome 백엔드는 도메인별로 모듈을 구성하고, 각 모듈 내부에 **레이어드 아키텍처(Layered Architecture)** 적용. HTTP 요청 처리, 업무 로직, 데이터 접근을 `router → service → repository`로 분리.

## 디렉터리 구조

아래는 구현 목표 구조. 폴더와 파일은 해당 기능을 구현할 때 추가.

```text
awsome-project-backend/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── router.py
│   │   └── dependencies.py
│   ├── core/
│   │   └── exceptions.py
│   ├── db/
│   └── domains/
│       ├── auth/
│       ├── admin/
│       ├── learning/
│       ├── tutor/
│       ├── harness/
│       └── rag/
├── migrations/
├── tests/
├── Dockerfile
├── .env.example
└── .github/
    ├── docs/
    ├── ISSUE_TEMPLATE/
    ├── workflows/
    └── pull_request_template.md
```

| 위치 | 역할 |
| --- | --- |
| `app/main.py` | FastAPI 앱 생성, 시작·종료 처리, 상위 라우터 등록 |
| `app/api/` | `router.py`에 공통 접두사 `/api`를 선언하고 기능별 라우터 등록. `dependencies.py`에 현재 사용자 조회와 역할 검사 등 공통 요청 의존성 배치 |
| `app/core/` | 환경 설정, 로깅, 공통 오류 처리 |
| `app/db/` | PostgreSQL 연결과 세션, ORM 공통 설정 |
| `app/domains/` | 도메인별 API, 업무 로직, 데이터 접근 코드 |
| `migrations/` | DB 스키마 변경 이력과 마이그레이션 |
| `tests/` | 도메인 단위 테스트와 API·DB 통합 테스트 |
| `Dockerfile`, `.env.example` | 백엔드 이미지 빌드 정의와 로컬 환경 변수 예시 |
| `.github/` | 개발·설계 문서, 이슈·PR 템플릿, 테스트·이미지 빌드 및 배포 연동 워크플로 |

## 도메인별 책임

아래 표는 도메인별로 기능을 나누는 예시. 실제 도메인과 책임 범위는 기능별 설계에 따라 조정.

| 경로 | 역할 |
| --- | --- |
| `auth/` | 로그인, 토큰 발급·검증, 사용자 인증 및 역할 확인 |
| `admin/` | 관리자 API, 모델 비교 지표, 운영 설정과 감사 이력 조회 |
| `learning/` | 과정·단원 조회, 단원 완료 기준과 학습 진도 관리 |
| `tutor/` | AI 튜터 대화·메시지, LangGraph 질의응답 흐름과 대화 상태 관리 |
| `harness/` | LiteLLM 호출 관문, 가드레일 판정, 차단·오탐 검토와 지표 수집 |
| `rag/` | 콘텐츠 전처리, 임베딩, 검색 결과와 출처 제공 |
 
## 도메인 내부 파일

도메인마다 필요한 파일만 추가.

| 파일 | 역할 |
| --- | --- |
| `router.py` | HTTP 요청 처리, 서비스 호출, HTTP 응답 반환 |
| `service.py` | 업무 규칙 적용과 처리 흐름 조율 |
| `repository.py` | DB 조회·저장과 쿼리 구성 |
| `models.py` | ORM 모델과 DB 테이블 매핑 |
| `schemas.py` | API 요청·응답 필드 정의 |
| `errors.py` | 담당 도메인의 오류 코드·HTTP 상태·메시지 정의 |

## 오류 정의와 공통 예외 처리

공통 예외 처리의 기준 문서. 기능 구현 시 이 절과 담당 도메인의 `decisions.md`를 함께 확인.

### 배치와 의존성

```text
app/
├── core/
│   └── exceptions.py        # ErrorCode 기반, AppException, 공통 응답 핸들러
├── domains/
│   └── <domain>/
│       ├── errors.py        # 도메인별 오류 코드·HTTP 상태·메시지
│       └── service.py       # 업무 규칙과 예외 발생 조건
└── main.py                  # 공통 핸들러 1회 등록
```

| 위치 | 책임과 사용 규칙 |
| --- | --- |
| `core/exceptions.py` | 공통 예외와 HTTP 응답 변환 관리. 도메인 오류 목록은 각 도메인의 `errors.py`에 정의 |
| `domains/<domain>/errors.py` | 담당 팀원이 오류 코드·HTTP 상태·기본 메시지 추가. 공통 `ErrorCode` 상속 |
| `domains/<domain>/service.py` | 업무 조건 판단 후 `AppException` 발생. 인증·권한 의존성에서도 사용 가능 |
| `domains/<domain>/router.py` | HTTP 입력·성공 응답 처리. 오류 문구와 상태는 해당 도메인의 오류 정의 참조 |
| `app/main.py` | `AppException` 공통 핸들러 등록 |

의존성 방향 — 도메인의 `errors.py` → `core/exceptions.py`. 공통 예외 모듈에서 각 도메인의 오류를 import하는 등록 목록 구성은 생략.

### 도메인 오류 추가 절차

1. 담당 도메인의 `errors.py`에서 `ErrorCode`를 상속한 Enum 정의. 예시 `AuthErrorCode`.
2. `@unique` 적용 후 `<DOMAIN>_<SITUATION>` 이름과 `(HTTP 상태, 기본 메시지)` 등록. 같은 Enum 안에서 동일한 상태·메시지 조합은 하나의 코드로 관리. 도메인 접두사로 도메인 간 이름 충돌 방지.
3. 서비스·의존성의 실패 조건에서 `AppException(도메인오류코드)` 발생. 요청마다 달라지는 헤더는 `headers` 인자로 전달.
4. 도메인 `decisions.md`에 코드·HTTP 상태·발생 조건 기록. API 테스트에서 상태·코드·메시지와 필요한 헤더 확인.

```python
# app/domains/auth/errors.py
from enum import unique

from app.core.exceptions import ErrorCode


@unique
class AuthErrorCode(ErrorCode):
    AUTH_FAILED = (401, "아이디 또는 비밀번호를 확인하세요.")
```

```python
# 서비스·의존성
from app.core.exceptions import AppException
from app.domains.auth.errors import AuthErrorCode

raise AppException(
    AuthErrorCode.AUTH_FAILED,
    headers={"WWW-Authenticate": "Bearer"},
)
```

### 응답 계약과 적용 범위

| 항목 | 규칙 |
| --- | --- |
| 공통 응답 | `{"code": "AUTH_FAILED", "message": "아이디 또는 비밀번호를 확인하세요."}` |
| 코드 | Enum 항목의 이름 사용. 클라이언트 분기에 사용되므로 변경 시 API 계약 검토 |
| HTTP 상태 | 오류 코드에 정의된 `status_code` 사용 |
| 헤더 | 예외에 전달된 `WWW-Authenticate`, `Retry-After` 등 보존 |
| 입력 검증 | 도메인별 검증 예외 처리에서 오류 코드와 입력값을 제외한 필드 정보 제공. 현재 인증의 `422`는 `AUTH_INVALID_REQUEST`와 `detail` 사용. 다른 도메인은 라우터의 `route_class=validation_route(도메인오류코드)`로 같은 형식 적용 |
| 적용 경계 | 현재 인증과 하네스에 적용. 다른 도메인의 기존 `HTTPException`과 검증 응답은 담당자와 API 계약 확인 후 전환 |
| 추가 작업 | 새 도메인의 오류 추가 시 공통 핸들러 등록·분기 수정 없이 사용 |

인증 오류 목록과 사용 사례는 [인증·인가 설계](auth/decisions.md#공통-예외-처리) 참조.

## 요청 처리와 도메인 연동

### 예시 — 학습 과정 목록 조회

1. 학습자가 과정 목록 화면을 열면 프론트엔드에서 `GET /api/courses` 호출
2. 라우터는 요청을 받아 학습 서비스에 과정 목록 조회 요청
3. 서비스는 **공개된 과정만 표시**하는 규칙을 적용해 리포지토리에 조회 요청
4. 리포지토리는 공개 상태인 과정을 DB에서 조회해 서비스로 반환
5. 라우터는 서비스 결과를 응답 스키마에 맞춰 `id`, `title` 등의 필드로 반환

### 호출 및 연동 규칙

- 도메인 간 호출은 상대 도메인의 공개 서비스나 합의된 인터페이스 사용. 예시로 튜터는 RAG에 학습 자료 검색 요청
- 연동 요청·응답과 오류 규격은 담당 도메인의 `decisions.md`에 기록
- API 경로 규칙은 [공통 개발 컨벤션](conventions.md) 참조
