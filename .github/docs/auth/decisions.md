# 인증·인가 설계

## 범위

| 구분 | 내용 |
| --- | --- |
| 인증 기능 | 로그인, 내 정보 조회, 현재 액세스 토큰 로그아웃 |
| 계정 발급 | 운영자 사전 등록 |
| 액세스 토큰 | 15분 유효, 만료 후 재로그인 |
| 후속 범위 | 회원가입, 토큰 갱신, 팀 DB 스키마 적용 |

## API

| 메서드와 경로 | 요청 및 권한 | 성공 응답 |
| --- | --- | --- |
| `POST /api/auth/login` | 공개, JSON `email`·`password` | `200` · `access_token`, `token_type: "bearer"`, `expires_in: 900` |
| `GET /api/auth/me` | 활성 계정의 Bearer 토큰 | `200` · `id`, `email`, `nickname`, `role` |
| `POST /api/auth/logout` | 활성 계정의 Bearer 토큰 | `204` · 본문 없음, 클라이언트 토큰 삭제 |

| 상태 | 반환 조건과 헤더 |
| --- | --- |
| `400` | 운영 환경의 HTTP 로그인 또는 HTTP Bearer 인증 요청 |
| `401` | 로그인 실패 시 계정 없음·비밀번호 불일치·비활성 계정에 공통 메시지 적용. 보호 API의 토큰 누락·만료·폐기·검증 실패에도 사용. `WWW-Authenticate: Bearer` 포함 |
| `422` | 요청 형식 오류. 검증 응답에서 입력값 제외 |
| `429` | 로그인 시도 한도 초과. `Retry-After`에 대기 시간(초) 포함 |
| `503` | 인증 설정 오류 또는 보안 저장소 사용 불가 |

보호 API 헤더 — `Authorization: Bearer <access_token>`

### 이메일·닉네임 API 계약

| 변경 | 적용 |
| --- | --- |
| 로그인 입력 | `email`, `password` 사용 |
| 사용자 정보 | `email`, `nickname` 반환 |
| 필드 교체 | 기존 `login_id` → `email`, `display_name` → `nickname`. 클라이언트 요청·응답 매핑도 함께 변경 |
| 이메일 비교 | 전체 주소의 대소문자를 동일하게 취급하는 서비스 정책. 검증·정규화 후 동일 문자열로 저장·조회·로그인 제한 적용 |
| 닉네임 중복 | 허용. 사용자 식별과 권한 판단에는 `users.id` 사용 |
| DB 적용 | 팀 DB 설정 시 변경된 컬럼과 제약 적용. 기존 DB에 대한 자동 컬럼 변경·데이터 변환 생략 |
| 이메일 소유 확인 | 형식 검증만 적용. 이메일 인증과 공개 회원가입은 후속 범위 |

```json
{
  "email": "student01@example.com",
  "password": "사용자가 입력한 비밀번호"
}
```

```json
{
  "id": 1,
  "email": "student01@example.com",
  "nickname": "학습자",
  "role": "STUDENT"
}
```

## 사용자 흐름

GitHub 다이어그램 도구 모음 — 확대·축소, 화면 이동, 확대 보기

색상 구분 — 파랑 요청 · 보라 인증 검사 · 청록 저장소 · 초록 성공 · 빨강 오류

### 로그인

```mermaid
flowchart TD
    Login(["사용자 · 로그인 요청<br/>POST /api/auth/login"]) --> Input{"HTTPS·요청 형식 확인"}
    Input -->|실패| Invalid["400 · HTTPS 필요<br/>422 · 입력 오류"]
    Input -->|통과| Limit{"IP·이메일별 시도 한도 확인"}
    Limit -. 카운터 조회·갱신 .-> Counter[("인증 저장소<br/>Redis 또는 개발 메모리")]
    Limit -->|한도 초과| Rate["429 · Retry-After"]
    Limit -->|한도 이내| Credentials{"비밀번호·계정 상태 확인"}
    Credentials -. 사용자 조회 .-> Users[("PostgreSQL<br/>비밀번호 해시·계정 상태")]
    Credentials -->|실패| Rejected["401 · 공통 로그인 오류"]
    Credentials -->|통과| Access["200 · 15분 액세스 JWT 발급"]

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef store fill:#CCFBF1,stroke:#0F766E,color:#134E4A
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Login request
    class Input,Limit,Credentials check
    class Counter,Users store
    class Access success
    class Invalid,Rate,Rejected failure
```

### 내 정보 조회와 로그아웃

```mermaid
flowchart TD
    Request(["사용자 · Bearer 토큰으로 요청"]) --> Verify{"JWT 검증·폐기 여부 확인"}
    Verify -. 폐기 여부 조회 .-> Revocations[("인증 저장소<br/>폐기 토큰 목록")]
    Verify -->|누락·만료·폐기·검증 실패| Denied["401 · 로그인 필요"]
    Verify -->|통과| Account{"현재 계정 활성 여부 확인"}
    Account -. 상태·역할 조회 .-> Users[("PostgreSQL<br/>사용자·역할")]
    Account -->|계정 없음·비활성| Denied
    Account -->|GET /api/auth/me| Profile["200 · 내 정보 응답"]
    Account -->|POST /api/auth/logout| Revoke["현재 토큰 ID를<br/>원래 만료 시각까지 보관"]
    Revoke -. 폐기 등록 .-> Revocations
    Revoke --> Complete["204 · 클라이언트 토큰 삭제"]

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef store fill:#CCFBF1,stroke:#0F766E,color:#134E4A
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Request request
    class Verify,Account,Revoke check
    class Revocations,Users store
    class Profile,Complete success
    class Denied failure
```

## 계층별 책임

| 위치 | 책임 |
| --- | --- |
| `auth/router.py` | HTTP 입력 전달, 서비스 결과를 상태 코드·응답 본문·헤더로 변환 |
| `auth/schemas.py` | Pydantic 요청 검증 및 응답 구조 정의 |
| `auth/service.py` | 정규화된 이메일로 시도 제한 판단, 비밀번호·계정 상태 확인, 토큰 인증, 로그아웃 대상 토큰 선택 |
| `auth/repository.py` | SQLAlchemy 사용자·역할 조회 및 사용자 레코드 저장 |
| `auth/models.py` | 사용자·역할 ORM 매핑과 FK·UNIQUE·CHECK 선언 |
| `auth/settings.py` | 인증 환경 변수 읽기, 서명 키 검사, 개발용 메모리·공용 Redis 저장소 선택 및 생성 |
| `auth/security_store.py` | 로그인 시도 카운터·폐기 토큰 보관, Redis 오류를 보안 저장소 오류로 변환 |
| `app/api/dependencies.py` | HTTPS 검사, Bearer 토큰 추출, 현재 사용자 주입, 역할 검사 및 공통 인증 오류 변환 |
| `app/core/security.py` | 설정에서 전달받은 키로 JWT 서명·검증, 인증 클레임 확인 |

## 공통 예외 처리

공통 구조와 도메인 오류 추가 절차는 [아키텍처 문서](../architecture.md#오류-정의와-공통-예외-처리) 기준 적용.

| 설계 결정 | 목적 |
| --- | --- |
| 인증 오류를 `domains/auth/errors.py`에 배치 | 인증 서비스와 오류를 함께 수정·리뷰, 담당 도메인 안에서 변경 관리 |
| 공통 예외·핸들러를 `core/exceptions.py`에 배치 | 도메인 간 동일한 오류 응답 형식·헤더 처리 |
| 인증 업무 로직을 `domains/auth/service.py`에 배치 | 로그인 판단·토큰 폐기 등 업무 책임 유지 |
| 도메인별 Enum과 접두사 사용 | 담당자가 자신의 `errors.py`에 오류 추가, 공통 핸들러 수정 없이 사용 |

| 위치 | 책임 |
| --- | --- |
| `app/core/exceptions.py` | 공통 `ErrorCode` 기반, `AppException`, JSON 응답 핸들러 |
| `app/domains/auth/errors.py` | 인증 오류 코드·HTTP 상태·메시지 정의 |
| `app/main.py` | 공통 핸들러 1회 등록 |
| 각 도메인의 `errors.py` | 담당 팀원의 오류 코드 추가·관리. 공통 핸들러 수정 없이 사용 |
| 서비스·의존성 | 업무·권한 조건에 따라 `AppException` 발생 |
| 인증 라우터 | Pydantic 검증 오류를 `AUTH_INVALID_REQUEST`로 변환. 입력값을 제외한 필드별 `detail` 포함 |

흐름 — 서비스·의존성 예외 발생 → 공통 핸들러 → HTTP 상태·JSON·헤더 응답

| 코드 | HTTP | 메시지 |
| --- | --- | --- |
| `AUTH_FAILED` | 401 | 이메일 또는 비밀번호를 확인하세요. |
| `AUTH_REQUIRED` | 401 | 로그인이 필요합니다. |
| `AUTH_STUDENT_REQUIRED` | 403 | 수강생만 이용할 수 있습니다. |
| `AUTH_HTTPS_REQUIRED` | 400 | HTTPS 연결이 필요합니다. |
| `AUTH_INVALID_REQUEST` | 422 | 요청 형식을 확인하세요. |
| `AUTH_LOGIN_RATE_LIMITED` | 429 | 로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요. |
| `AUTH_UNAVAILABLE` | 503 | 현재 인증 서비스를 이용할 수 없습니다. |

팀 추가 규칙 — 도메인별 `ErrorCode` 상속 Enum에 항목 추가, `@unique`로 같은 Enum 내 중복 값 검사, 이름에 도메인 접두사 사용

```python
# app/domains/auth/errors.py
from enum import unique

from app.core.exceptions import ErrorCode


@unique
class AuthErrorCode(ErrorCode):
    AUTH_FAILED = (401, "이메일 또는 비밀번호를 확인하세요.")
```

```python
# 서비스·의존성의 사용 예시
from app.core.exceptions import AppException
from app.domains.auth.errors import AuthErrorCode

raise AppException(
    AuthErrorCode.AUTH_FAILED,
    headers={"WWW-Authenticate": "Bearer"},
)
```

```json
{
  "code": "AUTH_FAILED",
  "message": "이메일 또는 비밀번호를 확인하세요."
}
```

등록 대상은 `AppException`. 다른 도메인의 기존 `HTTPException` 응답은 해당 도메인의 전환 시 반영. 인증 입력 검증 응답만 공통 코드와 필드별 `detail`을 함께 제공.

## 입력·인증 정책

| 항목 | 정책 |
| --- | --- |
| 이메일 | Pydantic `EmailStr`와 `email-validator`로 형식 검증. 앞뒤 공백 제거 및 전체 주소 소문자 정규화, 최대 254자. 등록·로그인·요청 제한에 같은 값 사용 |
| 닉네임 | 앞뒤 공백 제거 후 1~50자. 중복 허용, 사용자 관계는 `users.id`로 식별 |
| 새 비밀번호 | 15~128자, 영문·숫자·ASCII 특수문자 각각 1자 이상. Pydantic `Field`와 `AfterValidator`로 검증 |
| 로그인 비밀번호 | 1~1024자. 앞뒤 공백을 포함한 원래 입력과 DB 해시를 `pwdlib[argon2]`로 검증 |
| 비밀번호 보관 | 솔트를 포함한 Argon2id 해시 사용 |
| 로그인 시도 제한 | 최초 시도부터 60초 동안 요청 IP당 30회, 정규화된 이메일당 10회. 비밀번호 검증 전에 집계. 성공·실패·미등록 이메일에 동일 기준 적용 |
| 토큰 검증 | 서명과 `sub`, `iat`, `exp`, `iss`, `aud`, `jti` 확인. `sub`는 문자열 사용자 ID, `jti`는 발급마다 생성되는 식별자 |
| 사용자 상태·권한 | 보호 요청마다 DB에서 계정의 활성 상태와 현재 역할 조회. 계정 비활성화와 역할 변경은 다음 요청에 반영. 학생 전용 API에 `require_student` 사용 |
| 로그아웃 | 요청에 사용한 토큰의 `jti`를 해당 토큰의 원래 만료 시각까지 보관. 다음 보호 요청에서 폐기 여부 확인. 다른 토큰은 각자의 만료 시각과 폐기 상태 적용. 이전 버전의 `jti` 없는 토큰은 재로그인 필요 |

## 환경 설정

| 설정 | 개발 | 운영 |
| --- | --- | --- |
| `AUTH_ENVIRONMENT` | `development` 명시, 로컬 HTTP 허용 | `production` 기본값, HTTPS 필수 |
| `AUTH_JWT_SECRET` | 환경별 무작위 키, 최소 32바이트 | 환경별 독립 키 사용. 생성 예시 `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `AUTH_REDIS_URL` | 생략 시 프로세스 메모리 사용. 재시작 시 초기화, 작업 프로세스 간 공유 없음 | Redis 7 이상 공용 저장소 필수. 연결·명령 실패 시 `503`, 메모리 대체 없음 |
| Redis 운영 설정 | 로컬 API 테스트에서는 저장소 대체 | 환경별 별도 Redis 데이터베이스, TLS 연결(`rediss://`), 인증, `noeviction`, 폐기 목록 영속성 |
| HTTPS 프록시 | 로컬 HTTP | 프록시에서 HTTP 인증 경로 차단. Uvicorn의 `--forwarded-allow-ips`에 실제 신뢰 프록시 주소만 지정. 요청 스킴과 IP는 ASGI 정보 사용 |

## 예정 스키마

| 컬럼 | 제약 및 초기 데이터 |
| --- | --- |
| `users.role_id` | `NOT NULL`, `roles.id` 참조. 사용자당 단일 역할 |
| `roles.code` | `UNIQUE`. 팀 DB 설정 시 `STUDENT`, `INSTRUCTOR`, `ADMIN` 등록 |
| `users.email` | `VARCHAR(254)`, `NOT NULL`, `UNIQUE`, 소문자·앞뒤 공백 제거 CHECK |
| `users.nickname` | `VARCHAR(50)`, `NOT NULL`, 공백 닉네임 방지 CHECK. 중복 허용 |
| `users.status` | `ACTIVE` 또는 `INACTIVE`. 기본값 `ACTIVE` |
| `users.created_at`, `users.updated_at` | PostgreSQL 시간대 포함 타입. 수정 시각은 SQLAlchemy에서 갱신 |

인증 ORM에 제약 선언. 실제 테이블 생성, 역할 초기 데이터 등록, DB 제약 검증은 팀 DB 구성 범위.

## 로컬 검증 및 초기 계정 등록

| 단계 | 명령 또는 조건 |
| --- | --- |
| 가상환경 생성 및 활성화 | `py -3.14 -m venv .venv`, `.\.venv\Scripts\Activate.ps1` |
| 의존성 설치 | `python -m pip install -r requirements-dev.txt` |
| DB 없는 인증 API 검증 | `python -m pytest -q tests/test_auth_api.py`. 사용자 DB 조회 대체, 실제 비밀번호·JWT 검증 |
| 팀 DB 연결 후 서버 실행 | 테이블과 역할 데이터 준비, `DATABASE_URL`과 인증 환경 변수 설정 후 `python -m uvicorn app.main:app` |
| 초기 계정 | 팀 DB 설정 이후 운영 접근이 허용된 환경에서 아래 예시 사용. ID와 표시 이름은 환경에 맞게 지정 |

```python
from getpass import getpass

from app.db.session import get_session_factory
from app.domains.auth.schemas import AccountRegistration
from app.domains.auth.service import register_account

registration = AccountRegistration(
    email="student01@example.com",
    nickname="학습자",
    role="STUDENT",
    password=getpass("Password: "),
)

with get_session_factory()() as db:
    register_account(db, registration)
    db.commit()
```
