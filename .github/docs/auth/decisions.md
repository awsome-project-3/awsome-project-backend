# 인증·인가 설계

## 범위

| 구분 | 내용 |
| --- | --- |
| 인증 기능 | 회원가입, 로그인, 내 정보 조회, 현재 액세스 토큰 로그아웃 |
| 계정 발급 | 수강생·강사는 공개 회원가입에서 역할 선택. 가입 즉시 활성. 관리자는 운영자 사전 등록 |
| 액세스 토큰 | 15분 유효, 만료 후 재로그인 |
| 후속 범위 | 강사 가입 관리자 승인, 이메일 소유 확인, 토큰 갱신, 팀 DB 스키마 적용 |

## API

| 메서드와 경로 | 요청 및 권한 | 성공 응답 |
| --- | --- | --- |
| `POST /api/auth/signup` | 공개, JSON `email`·`nickname`·`role`·`password`. `role`은 `STUDENT`·`INSTRUCTOR` 중 필수 선택. 정의되지 않은 필드 거부 | `201` · `id`, `email`, `nickname`, `role`. 토큰 미발급 |
| `POST /api/auth/login` | 공개, JSON `email`·`password` | `200` · `access_token`, `token_type: "bearer"`, `expires_in: 900` |
| `GET /api/auth/me` | 활성 계정의 Bearer 토큰 | `200` · `id`, `email`, `nickname`, `role` |
| `POST /api/auth/logout` | 활성 계정의 Bearer 토큰 | `204` · 본문 없음, 클라이언트 토큰 삭제 |

| 상태 | 반환 조건과 헤더 |
| --- | --- |
| `400` | 운영 환경의 HTTP 회원가입·로그인 또는 HTTP Bearer 인증 요청 |
| `401` | 로그인 실패 시 계정 없음·비밀번호 불일치·비활성 계정에 공통 메시지 적용. 보호 API의 토큰 누락·만료·폐기·검증 실패에도 사용. `WWW-Authenticate: Bearer` 포함 |
| `409` | 회원가입 이메일 중복. 정규화 후 비교. `AUTH_EMAIL_ALREADY_REGISTERED` |
| `422` | 요청 형식 오류. 검증 응답에서 입력값 제외 |
| `429` | 로그인 시도 또는 회원가입 요청 한도 초과. `Retry-After`에 대기 시간(초) 포함 |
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
| 이메일 소유 확인 | 형식 검증만 적용. 이메일 인증은 후속 범위 |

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

### 회원가입

```mermaid
flowchart TD
    Signup(["사용자 · 회원가입 요청<br/>POST /api/auth/signup"]) --> Input{"HTTPS·요청 형식 확인<br/>email · nickname · role · password만 허용<br/>role은 STUDENT · INSTRUCTOR"}
    Input -->|실패| Invalid["400 · HTTPS 필요<br/>422 · 입력 오류·ADMIN 선택"]
    Input -->|통과| Limit{"요청 IP별 회원가입 한도 확인"}
    Limit -. 카운터 조회·갱신 .-> Counter[("인증 저장소<br/>Redis 또는 개발 메모리")]
    Limit -->|한도 초과| Rate["429 · Retry-After"]
    Limit -->|한도 이내| Email{"정규화 이메일 중복 확인"}
    Email -. 사용자 조회·저장 .-> Users[("PostgreSQL<br/>users · roles")]
    Email -->|이미 가입·동시 가입 충돌| Conflict["409 · AUTH_EMAIL_ALREADY_REGISTERED"]
    Email -->|신규| Create["Argon2id 해시 저장<br/>선택한 역할로 즉시 활성"]
    Create --> Created["201 · 계정 정보 응답<br/>토큰은 로그인 API로 발급"]

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef store fill:#CCFBF1,stroke:#0F766E,color:#134E4A
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Signup request
    class Input,Limit,Email,Create check
    class Counter,Users store
    class Created success
    class Invalid,Rate,Conflict failure
```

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
| `app/core/exceptions.py` | 공통 `ErrorCode` 기반, `AppException`, JSON 응답 핸들러, `validation_route` 입력 오류 응답 변환 |
| `app/domains/auth/errors.py` | 인증 오류 코드·HTTP 상태·메시지 정의 |
| `app/main.py` | 공통 핸들러 1회 등록 |
| 각 도메인의 `errors.py` | 담당 팀원의 오류 코드 추가·관리. 공통 핸들러 수정 없이 사용 |
| 서비스·의존성 | 업무·권한 조건에 따라 `AppException` 발생 |
| 인증 라우터 | `route_class=validation_route(AuthErrorCode.AUTH_INVALID_REQUEST)`로 공통 입력 오류 처리 연결. 입력값을 제외한 필드별 `detail` 포함 |

입력 규칙과 오류 응답 변환 분리 — 이메일·닉네임·비밀번호 규칙은 `auth/schemas.py`의 Pydantic 모델에서 관리. `RequestValidationError`의 응답 변환은 공통 `validation_route` 사용.

흐름 — 서비스·의존성 예외 발생 → 공통 핸들러 → HTTP 상태·JSON·헤더 응답

| 코드 | HTTP | 메시지 |
| --- | --- | --- |
| `AUTH_FAILED` | 401 | 이메일 또는 비밀번호를 확인하세요. |
| `AUTH_REQUIRED` | 401 | 로그인이 필요합니다. |
| `AUTH_STUDENT_REQUIRED` | 403 | 수강생만 이용할 수 있습니다. |
| `AUTH_INSTRUCTOR_REQUIRED` | 403 | 강사 계정만 이용할 수 있습니다. |
| `AUTH_ADMIN_REQUIRED` | 403 | 관리자 계정만 이용할 수 있습니다. |
| `AUTH_HTTPS_REQUIRED` | 400 | HTTP 주소로 요청했습니다. 운영 환경에서는 https:// 주소로 다시 요청해 주세요. |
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
| 회원가입 역할 | `role` 필수. 허용 값은 `schemas.SignupRole`의 `STUDENT`·`INSTRUCTOR`. `ADMIN`·미정의 값·누락은 422. 관리자 계정은 공개 API로 생성 불가 |
| 강사 가입 승인 | 현재 가입 즉시 `ACTIVE`. 관리자 승인 절차는 후속 범위. 적용 시 `users.status` 승인 대기 값과 관리자 승인 API 필요 |
| 회원가입 요청 제한 | 최초 요청부터 60초 동안 요청 IP당 10회. 성공·중복·입력 통과 후 실패 요청 모두 집계. 이메일 존재 여부 대량 조회 억제 |
| 회원가입 이메일 중복 | 저장 전 조회 후 `409`. 동시 요청은 DB 고유 제약 위반을 `409`로 변환 |
| 로그인 시도 제한 | 최초 시도부터 60초 동안 요청 IP당 30회, 정규화된 이메일당 10회. 비밀번호 검증 전에 집계. 성공·실패·미등록 이메일에 동일 기준 적용 |
| 토큰 검증 | 서명과 `sub`, `iat`, `exp`, `iss`, `aud`, `jti` 확인. `sub`는 문자열 사용자 ID, `jti`는 발급마다 생성되는 식별자 |
| 사용자 상태·권한 | 보호 요청마다 DB에서 계정의 활성 상태와 현재 역할 조회. 계정 비활성화와 역할 변경은 다음 요청에 반영. 역할 검사 규칙은 [API 접근 제어](#api-접근-제어) 참조 |
| 로그아웃 | 요청에 사용한 토큰의 `jti`를 해당 토큰의 원래 만료 시각까지 보관. 다음 보호 요청에서 폐기 여부 확인. 다른 토큰은 각자의 만료 시각과 폐기 상태 적용. 이전 버전의 `jti` 없는 토큰은 재로그인 필요 |

### Swagger 표시

| URL | 표시 이름 |
| --- | --- |
| `POST /api/auth/signup` | 회원가입 |
| `POST /api/auth/login` | 이메일 로그인 |
| `GET /api/auth/me` | 내 정보 조회 |
| `POST /api/auth/logout` | 로그아웃 |

태그는 `인증` 사용. 오류 설명에 코드·메시지와 JSON 예시 제공. `AUTH_HTTPS_REQUIRED`는 요청 주소의 `http://`를 `https://`로 변경할 상황에 해당. 로컬 HTTP 테스트는 `AUTH_ENVIRONMENT=development` 사용.

## API 접근 제어

> **AI·팀원 공통 규칙 요약.** 새 API를 만들거나 수정할 때 이 절의 규칙을 그대로 따름.
>
> 1. 새 도메인 라우터는 `app/api/router.py`의 `protected_router`에 등록. 로그인 검사는 자동 적용.
> 2. 역할 검사는 API마다 직접 선언. `require_student`·`require_instructor`·`require_admin` 중 하나를 `Depends`로 연결.
> 3. 요청한 사용자의 ID는 URL·본문에서 받지 않음. `Depends`로 받은 `user.id`만 사용.
> 4. URL로 받은 리소스 ID(강의·신고 등)는 서비스에서 `user.id`와의 관계(소유·담당·수강)를 확인.
> 5. 로그인 없이 호출할 API는 `public_router`에 등록하고 `tests/test_api_access.py`의 `PUBLIC_OPERATIONS`에 추가. 공개 사유를 PR에 기재.
> 6. URL prefix는 경로 이름. 접근 제한 기능 없음. `/admin` 같은 prefix만 붙이고 `Depends`를 빠뜨리면 로그인한 누구나 호출 가능.
> 7. 테스트·로컬 실행에서 로그인을 생략할 때는 `get_current_user`를 테스트용 사용자로 대체. 보호 API의 `public_router` 이동 금지. [테스트와 로컬 개발](#테스트와-로컬-개발) 참조.

URL 작성 규칙은 [API URL 컨벤션](../conventions.md#url과-인증권한-적용) 참조.

GitHub 다이어그램 도구 모음 — 확대·축소, 화면 이동, 확대 보기

색상 구분 — 파랑 요청 · 보라 인증·역할 검사 · 주황 업무 검사 · 청록 저장소 · 초록 성공 · 빨강 오류

### 요청 처리 흐름

모든 `/api` 요청은 아래 순서로 처리. 401은 "누구인지 모름", 403은 "누구인지 알지만 권한 없음".

```mermaid
flowchart TD
    Request(["사용자 · API 요청"]) --> Router{"등록 위치"}

    Router -->|public_router| PublicAPI["인증 없이 실행<br/>예 · POST /api/auth/login"]
    Router -->|protected_router| Token{"1 · 로그인 검사<br/>get_current_user<br/>JWT 서명·만료·폐기 확인"}

    Token -. 폐기 여부 조회 .-> Revocations[("인증 저장소<br/>폐기 토큰 목록")]
    Token -->|누락·만료·폐기·위조| Unauthorized["401 · AUTH_REQUIRED"]
    Token -->|통과| Account{"계정 활성 여부·현재 역할 조회"}
    Account -. 매 요청 조회 .-> Users[("PostgreSQL<br/>users · roles")]
    Account -->|계정 없음·비활성| Unauthorized
    Account -->|통과| Role{"2 · 역할 검사<br/>require_student<br/>require_instructor<br/>require_admin"}

    Role -->|불일치| Forbidden["403 · AUTH_*_REQUIRED"]
    Role -->|일치 또는 역할 무관 API| Handler["라우터 함수 실행<br/>user.id 전달"]
    Handler --> Service{"3 · 업무 검사 · 서비스<br/>소유·담당 강의·수강 여부"}
    Service -->|관계 없음| DomainForbidden["403 · 도메인 오류 코드<br/>예 · HARNESS_REPORT_FORBIDDEN"]
    Service -->|통과| Success["200 · 201 · 204 응답"]

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef business fill:#FFEDD5,stroke:#C2410C,color:#7C2D12
    classDef store fill:#CCFBF1,stroke:#0F766E,color:#134E4A
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Request request
    class Router,Token,Account,Role check
    class Handler,Service business
    class Revocations,Users store
    class PublicAPI,Success success
    class Unauthorized,Forbidden,DomainForbidden failure
```

| 단계 | 담당 위치 | 실패 응답 | 선언 방법 |
| --- | --- | --- | --- |
| 1 · 로그인 | `app/api/router.py`의 `protected_router` | `401 / AUTH_REQUIRED` | 자동. 라우터를 `protected_router`에 등록 |
| 2 · 역할 | 각 도메인 라우터 | `403 / AUTH_STUDENT_REQUIRED` 등 | API·라우터마다 `Depends(require_xxx)` 직접 선언 |
| 3 · 업무 관계 | 각 도메인 서비스 | `403` 도메인 오류 코드 | 서비스에서 `user.id`와 리소스 관계 비교 |

역할은 토큰에 넣지 않고 요청마다 DB에서 조회. 역할 변경·계정 비활성화는 다음 요청부터 반영. 토큰에 `role` 값을 넣어 보내도 무시.

### 라우터 구성

```mermaid
flowchart LR
    Api(["api_router<br/>prefix /api"]) --> Public["public_router<br/>로그인 불필요"]
    Api --> Protected["protected_router<br/>Depends(get_current_user)"]

    Public --> Login["auth.router<br/>POST /auth/signup<br/>POST /auth/login"]

    Protected --> AuthMe["auth.protected_router<br/>GET /auth/me<br/>POST /auth/logout<br/>역할 무관"]
    Protected --> Harness["harness.router<br/>/block-reports<br/>API별 require_student"]
    Protected --> Tutor["tutor.router<br/>/tutor-conversations<br/>API별 require_student"]
    Protected --> Rag["rag.admin_router<br/>/admin/documents<br/>/admin/document-versions<br/>API별 get_admin_user_id · 연동 예정"]
    Protected -.-> Admin["admin.router · 예정<br/>prefix /admin<br/>라우터 단위 require_admin"]
    Protected -.-> Course["course.router · 예정<br/>prefix /courses<br/>API별 require_student · require_instructor"]

    classDef root fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef open fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef guard fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef domain fill:#FFEDD5,stroke:#C2410C,color:#7C2D12
    classDef planned fill:#F1F5F9,stroke:#64748B,color:#334155,stroke-dasharray:5 5
    class Api root
    class Public,Login open
    class Protected guard
    class AuthMe,Harness,Tutor,Rag domain
    class Admin,Course planned
```

색상 구분 — 파랑 최상위 · 초록 공개 · 보라 로그인 필수 · 주황 구현 도메인 · 회색 점선 예정 도메인

```python
# app/api/router.py — 새 도메인 등록 위치
protected_router.include_router(course_router)   # 기본. 로그인 필수
public_router.include_router(xxx_router)         # 예외. 공개 사유 리뷰 + PUBLIC_OPERATIONS 추가
```

| 등록 라우터 | 담당 도메인 | 로그인 | 역할·인증 검사 |
| --- | --- | --- | --- |
| `auth.router` | 인증 | 불필요 | 없음. 회원가입·로그인 |
| `auth.protected_router` | 인증 | 필수 | 역할 무관. 내 정보 조회·로그아웃 |
| `harness.router` | 하네스 | 필수 | API별 `require_student` |
| `tutor.router` | 튜터 | 필수 | API별 `require_student` |
| `rag.admin_router` | RAG | 필수 | API별 `get_admin_user_id`. `require_admin` 연동 전까지 로그인 사용자 요청도 `401 / RAG_AUTH_NOT_CONFIGURED` |

- `admin.router`(예정)와 `rag.admin_router`는 같은 `/admin` prefix 사용. 관리자 도메인 API 추가 시 `/admin/documents`, `/admin/document-versions`와 겹치지 않는 경로 지정

### 역할 의존성

공통 가져오기 경로 — `app.api.dependencies`.

| 의존성 | 허용 | 실패 응답 | 용도 |
| --- | --- | --- | --- |
| `get_current_user` | 로그인한 활성 계정 | `401 / AUTH_REQUIRED` | `protected_router`에 이미 적용. 역할 무관 API에서 `user.id`만 필요할 때 인자로 사용 |
| `require_student` | `STUDENT`만 | `403 / AUTH_STUDENT_REQUIRED` | 수강생 전용 |
| `require_instructor` | `INSTRUCTOR`만 | `403 / AUTH_INSTRUCTOR_REQUIRED` | 강사 전용 |
| `require_admin` | `ADMIN`만 | `403 / AUTH_ADMIN_REQUIRED` | 관리자 전용 |

역할 계층 없음. `ADMIN`도 `require_student` API 호출 시 403. 여러 역할 허용이 필요하면 새 의존성을 `app/api/dependencies.py`에 추가하고 이 표에 기재.

#### 여러 역할 허용 의존성 · 미구현

> 현재 코드에 `require_roles` 없음. 두 개 이상의 역할이 함께 쓰는 API가 처음 생길 때 그 API와 같은 PR에서 구현. 구현 전에는 import 금지.

| 항목 | 기준 |
| --- | --- |
| 도입 시점 | 강사와 관리자처럼 둘 이상의 역할이 같은 API를 호출해야 할 때 |
| 도입하지 않는 방식 | 역할 계층(상위 역할이 하위 역할 권한 상속). 기존 `require_student`·`require_instructor`·`require_admin`의 단일 역할 비교 유지 |
| 위치 | `app/api/dependencies.py` |
| 오류 코드 | `AUTH_ROLE_REQUIRED` (403, 허용되지 않은 역할) 를 `auth/errors.py`에 추가 |
| 함께 수정 | 이 절의 역할 의존성 표, `tests/test_auth_roles.py`에 허용 역할별 200·그 외 403·비로그인 401 테스트 |

```python
# app/api/dependencies.py — 구현 예시
from collections.abc import Callable


def require_roles(*roles: str) -> Callable[[CurrentUser], CurrentUser]:
    allowed = frozenset(roles)

    def check_role(
        user: Annotated[CurrentUser, Depends(get_current_user)],
    ) -> CurrentUser:
        if user.role not in allowed:
            raise AppException(AuthErrorCode.AUTH_ROLE_REQUIRED)
        return user

    return check_role
```

```python
# 도메인 라우터 — 사용 예시
from typing import Annotated

from fastapi import Depends

from app.api.dependencies import CurrentUser, require_roles

InstructorOrAdmin = Annotated[CurrentUser, Depends(require_roles("INSTRUCTOR", "ADMIN"))]


# 사용자 ID가 필요한 경우 — 함수 인자
@router.get("/{question_id}/appeals")
def list_appeals(question_id: int, user: InstructorOrAdmin, db: Db): ...


# 접근 제한만 필요한 경우 — 데코레이터
@router.patch(
    "/{question_id}",
    dependencies=[Depends(require_roles("INSTRUCTOR", "ADMIN"))],
)
def update_question(question_id: int, payload: QuestionUpdate, db: Db): ...
```

| 주의 | 기준 |
| --- | --- |
| 역할 이름 | `STUDENT`·`INSTRUCTOR`·`ADMIN` 대문자 그대로 전달. 오타는 해당 역할 전원 403으로 나타나므로 테스트로 확인 |
| 단일 역할 | 한 역할만 허용하면 `require_roles` 대신 기존 `require_*` 사용 |
| 리소스 권한 | 역할 통과 후 담당 강의·소유 여부는 기존과 동일하게 서비스에서 확인 |

### 역할 선언 방법

| 적용 범위 | 선언 위치 | 코드 |
| --- | --- | --- |
| 라우터의 모든 API가 같은 역할 | `APIRouter` 생성 시 | `APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])` |
| 특정 API만, 사용자 ID 불필요 | 데코레이터 | `@router.delete(..., dependencies=[Depends(require_admin)])` |
| 특정 API만, 사용자 ID 필요 | 함수 인자 | `user: Annotated[CurrentUser, Depends(require_student)]` |

```python
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, require_admin, require_instructor, require_student

# 1. 한 역할 전용 묶음 — prefix + 라우터 단위 선언
admin_router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

# 2. 여러 역할이 쓰는 리소스 — prefix는 리소스 이름, 역할은 API마다
course_router = APIRouter(prefix="/courses")

Student = Annotated[CurrentUser, Depends(require_student)]
Instructor = Annotated[CurrentUser, Depends(require_instructor)]


@course_router.post("/{course_id}/enrollments")
def enroll(course_id: int, user: Student): ...


@course_router.get("/{course_id}/students")
def list_students(course_id: int, user: Instructor): ...
```

| prefix 사용 기준 | 예시 |
| --- | --- |
| 한 역할만 쓰는 기능 묶음 | `/admin` + 라우터 단위 `require_admin` |
| 여러 역할이 쓰는 리소스 | `/courses`, `/block-reports` + API별 역할 선언 |
| 금지 | 역할 이름 prefix를 모든 도메인에 강제 (`/student/courses`, `/instructor/courses` 중복 구성) |

동일 요청에서 `get_current_user`가 라우터·인자 양쪽에 연결돼도 FastAPI 의존성 캐시로 1회 실행. 상위·하위 라우터의 의존성은 누적 적용. 다른 역할이 필요한 API를 `admin_router` 하위에 등록 금지.

### 사용자 ID와 리소스 ID

```mermaid
flowchart TD
    Start(["API 설계 · 어떤 데이터를 다루는가"]) --> Whose{"요청자 본인의 데이터인가"}

    Whose -->|예 · 내 정보·내 목록| Mine["URL에 사용자 ID 없음<br/>GET /api/enrollments/me<br/>서비스에 user.id 전달"]
    Whose -->|아니오| Kind{"무엇을 지정하는가"}

    Kind -->|다른 사용자 · 관리 기능| AdminTarget["URL에 대상 사용자 ID<br/>GET /api/admin/users/:user_id<br/>require_admin으로 제한"]
    Kind -->|강의·신고 등 리소스| Resource["URL에 리소스 ID<br/>GET /api/block-reports/:report_id"]
    Resource --> Relation{"서비스 · user.id와 관계 확인<br/>소유자·담당 강사·수강생"}
    Relation -->|관계 없음| Denied["403 · 도메인 오류 코드"]
    Relation -->|관계 있음| Allowed["처리 결과 응답"]

    Mine --> Allowed
    AdminTarget --> Allowed

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef business fill:#FFEDD5,stroke:#C2410C,color:#7C2D12
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Start request
    class Whose,Kind check
    class Mine,AdminTarget,Resource,Relation business
    class Allowed success
    class Denied failure
```

| 규칙 | 이유 |
| --- | --- |
| "누가"는 항상 `user.id` | 토큰으로 검증된 값. 클라이언트가 변경 불가 |
| URL·쿼리·본문으로 요청자 ID 받기 금지 | 숫자만 바꿔 다른 사용자 데이터에 접근하는 IDOR 취약점 발생 |
| "무엇을"은 URL의 리소스 ID | `course_id`, `report_id` 등 |
| 리소스 ID를 받으면 서비스에서 관계 확인 필수 | 역할 검사는 "수강생인가"까지만 확인. "이 신고의 작성자인가"는 미확인 |
| 관계 없음은 403 + 도메인 오류 코드 | 예 · `HARNESS_REPORT_FORBIDDEN` |

```python
# 금지 — 요청자 ID를 URL로 받음
@router.get("/users/{user_id}/enrollments")
def my_enrollments(user_id: int, user: Student, db: Db):
    return service.list_enrollments(db, user_id)

# 권장 — 본인 데이터는 토큰의 user.id 사용
@router.get("/enrollments/me")
def my_enrollments(user: Student, db: Db):
    return service.list_enrollments(db, user.id)

# 권장 — 리소스 ID + 서비스 관계 확인. 현재 차단 신고 조회 구현
@router.get("/{report_id}")
def get_block_report(report_id: int, user: Student, db: Db):
    return service.get_block_report(db, user.id, report_id)

# service.py
def get_block_report(db, user_id, report_id):
    report = repository.get_report(db, report_id)
    if report is None:
        raise AppException(HarnessErrorCode.HARNESS_REPORT_NOT_FOUND)
    if report.reporter_id != user_id:
        raise AppException(HarnessErrorCode.HARNESS_REPORT_FORBIDDEN)
```

### 테스트와 로컬 개발

> **요약.** 테스트나 로컬 실행에서 로그인을 생략하려면 `get_current_user` 하나를 테스트용 사용자로 대체. 보호 API를 `public_router`로 옮기는 방식 금지.

#### 왜 `get_current_user`를 대체하는가

`protected_router`에 등록된 API는 요청마다 아래 순서로 검사. 역할 검사(`require_*`)와 도메인 전용 인증 의존성도 내부에서 `get_current_user`를 먼저 호출. 따라서 가장 앞의 `get_current_user`를 대체하면 뒤의 검사가 모두 대체한 사용자 기준으로 동작.

```mermaid
flowchart TD
    Request(["테스트·로컬 요청<br/>Authorization 헤더 없음"]) --> Login{"1 · 로그인 검사<br/>get_current_user<br/>대체했는가"}

    Login -->|대체 안 함| NoLogin["401 · AUTH_REQUIRED<br/>protected_router에서 차단"]
    Login -->|대체함<br/>CurrentUser 1번 · ADMIN| Role{"2 · 역할 검사<br/>require_student · require_instructor · require_admin<br/>대체한 CurrentUser의 role로 비교"}

    Role -->|role 불일치| WrongRole["403 · AUTH_*_REQUIRED"]
    Role -->|role 일치 또는 역할 무관 API| Domain{"3 · 도메인 전용 의존성<br/>예 · RAG get_admin_user_id"}

    Domain -->|없음·연동 완료·대체함| Handler["라우터 함수 실행<br/>user.id = 대체한 사용자 ID"]
    Domain -->|미연동 상태에서 대체 안 함| DomainError["도메인 오류<br/>예 · 401 RAG_AUTH_NOT_CONFIGURED"]

    classDef request fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef check fill:#F3E8FF,stroke:#7E22CE,color:#3B0764
    classDef business fill:#FFEDD5,stroke:#C2410C,color:#7C2D12
    classDef success fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef failure fill:#FEE2E2,stroke:#B91C1C,color:#7F1D1D
    class Request request
    class Login,Role check
    class Domain business
    class Handler success
    class NoLogin,WrongRole,DomainError failure
```

| 대체한 의존성 | 결과 | 이유 |
| --- | --- | --- |
| 없음 | `401 / AUTH_REQUIRED` | 토큰 없는 요청을 `protected_router`가 차단 |
| `get_current_user` | 로그인·역할 검사 통과 | 역할 검사가 대체한 사용자의 `role` 사용 |
| 도메인 전용 의존성만 (예 · `get_admin_user_id`) | `401 / AUTH_REQUIRED` | 도메인 의존성보다 앞선 `get_current_user`에서 차단 |
| `get_current_user` + 도메인 전용 의존성 | 통과 | 미연동 도메인 의존성도 테스트 값으로 대체 |

#### pytest

`tests/conftest.py`의 `login` fixture 사용. 내부에서 `app.dependency_overrides[get_current_user]`를 테스트용 `CurrentUser`로 대체. 테스트 종료 시 `client` fixture가 대체 내용 초기화.

```python
# login(사용자 ID, 역할). 역할 생략 시 STUDENT
URL = "/api/tutor-conversations"


def test_student_starts_conversation(client, login, course):
    login(1)
    response = client.post(URL, json={"course_id": course.id})
    assert response.status_code == 201


def test_instructor_cannot_use_student_api(client, login, conversation_id):
    login(1, "INSTRUCTOR")
    response = client.get(f"{URL}/{conversation_id}/messages")
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_STUDENT_REQUIRED"


def test_other_student_cannot_read_conversation(client, login, conversation_id):
    login(2)  # 대화를 만든 1번이 아닌 2번 수강생
    assert client.get(f"{URL}/{conversation_id}/messages").status_code == 403


def test_anonymous_request_is_rejected(client):
    # login 호출 없음 — 비로그인 요청
    assert client.post(URL, json={"course_id": 1}).status_code == 401
```

`course`, `conversation_id`는 각 도메인 테스트에서 준비하는 fixture 예시. 실제 사용 예는 `tests/test_tutor.py` 참고.

| 상황 | 방법 |
| --- | --- |
| 역할별 동작 확인 | `login(사용자 ID, "STUDENT" · "INSTRUCTOR" · "ADMIN")` |
| 다른 사용자의 리소스 접근 확인 | 리소스를 만든 사용자와 다른 ID로 `login` 호출 후 403 확인 |
| 비로그인 동작 확인 | `login` 호출 없이 요청 |
| `client` fixture를 쓰지 않는 테스트 | `app.dependency_overrides[get_current_user] = lambda: CurrentUser(id, role)` 직접 설정, 테스트 종료 시 `app.dependency_overrides.clear()` |
| 도메인 전용 인증 의존성이 있는 API | `get_current_user`와 해당 의존성을 함께 대체 |

```python
# client fixture 없이 직접 설정하는 예시 — 도메인 전용 의존성까지 대체
from app.api.dependencies import CurrentUser, get_current_user
from app.domains.rag import router as rag_router
from app.main import app

app.dependency_overrides[get_current_user] = lambda: CurrentUser(admin_id, "ADMIN")
app.dependency_overrides[rag_router.get_admin_user_id] = lambda: admin_id
try:
    ...  # TestClient(app)로 요청
finally:
    app.dependency_overrides.clear()
```

#### 로컬 서버

| 목적 | 방법 |
| --- | --- |
| 실제 로그인 흐름 확인 | 회원가입 → 로그인 → Swagger의 Authorize에 토큰 입력 |
| 로그인 생략 | 커밋하지 않는 실행 파일에서 `get_current_user` 대체 |

실제 로그인 흐름

1. 환경 변수 설정 — `AUTH_ENVIRONMENT=development`, `AUTH_JWT_SECRET`(32바이트 이상 임의 문자열), `DATABASE_URL`. Redis 없이 프로세스 메모리 저장소 사용
2. 서버 실행 — `python -m uvicorn app.main:app --reload`
3. `http://localhost:8000/docs`에서 `POST /api/auth/signup`으로 수강생·강사 계정 생성. 관리자 계정은 [초기 계정](#로컬-검증-및-초기-계정-등록) 절차 사용
4. `POST /api/auth/login`으로 `access_token` 발급
5. Swagger 오른쪽 위 **Authorize** 버튼에 토큰 입력. 이후 Swagger 요청에 `Authorization: Bearer <token>` 자동 포함
6. 토큰 유효기간 15분. 만료 후 401이면 4번부터 반복

로그인 생략 실행

```python
# dev_main.py — 프로젝트 루트, 로컬 전용. 커밋 금지
from app.api.dependencies import CurrentUser, get_current_user
from app.main import app

# 모든 요청을 1번 사용자 · ADMIN으로 처리
app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=1, role="ADMIN")
```

```bash
python -m uvicorn dev_main:app --reload
```

- 역할을 바꿔 확인할 때는 `role` 값만 변경
- 서비스가 `user.id`로 DB를 조회하면 해당 ID의 사용자가 DB에 있어야 함
- `.gitignore`에 `dev_main.py` 추가 권장. `app/main.py`·`app/api/router.py`에 대체 코드 작성 금지

#### 금지

| 방식 | 문제 |
| --- | --- |
| 보호 API를 `public_router`로 임시 이동 | 되돌리기 누락 시 운영에서 로그인 없이 노출. `tests/test_api_access.py` 실패 |
| `app/main.py`·`app/api/router.py`에 `dependency_overrides` 작성 | 운영 서버에서도 인증 생략 |
| 테스트에서 도메인 전용 인증 의존성만 대체 | `get_current_user`에서 401 발생 |
| `PUBLIC_OPERATIONS`에 보호 API 추가로 테스트 통과 | 접근 정책 자동 검사 무력화 |

### 새 API 추가 체크리스트

PR 전에 모든 항목 확인. AI 도구로 작성한 코드도 동일 적용.

- [ ] 라우터를 `app/api/router.py`의 `protected_router`에 등록. 공개 API면 `public_router` + `PUBLIC_OPERATIONS` + PR에 공개 사유
- [ ] 역할 무관 API가 아니면 `require_student`·`require_instructor`·`require_admin` 중 하나를 선언
- [ ] 요청자 ID를 경로·쿼리·본문 파라미터로 받지 않음. `user.id` 사용
- [ ] 리소스 ID를 받으면 서비스에서 소유·담당·수강 관계 확인 후 불일치 시 403
- [ ] 다른 역할의 API를 같은 역할 전용 라우터(예 · `admin_router`)에 넣지 않음
- [ ] 테스트 — 비로그인 401, 다른 역할 403, 허용 역할 성공, 다른 사용자 리소스 403
- [ ] 테스트의 로그인 처리는 `login` fixture 또는 `get_current_user` 대체 사용. 도메인 전용 인증 의존성이 있으면 함께 대체
- [ ] `pytest` 통과. `tests/test_api_access.py`가 로그인 누락을 자동 검사

### 자동 검사와 한계

| 검사 | 방식 | 막는 것 | 막지 못하는 것 |
| --- | --- | --- | --- |
| 기본 로그인 필수 | `protected_router`의 `get_current_user` | 인증 누락으로 생기는 공개 API | 역할 검사 누락 |
| `tests/test_api_access.py` | `PUBLIC_OPERATIONS` 외 모든 `/api` 요청이 비로그인 401인지 확인 | 의도하지 않은 공개 API | 역할·업무 관계 누락 |
| 역할 의존성 | API별 `require_xxx` | 다른 역할의 접근 | 선언 누락. PR 리뷰로 확인 |
| 서비스 관계 검사 | 도메인 서비스 | 다른 사용자 리소스 접근 | 검사 누락. 테스트로 확인 |

| 장점 | 주의점 |
| --- | --- |
| 새 API는 등록만으로 로그인 필수 | 역할 검사는 API마다 직접 선언 필요 |
| 같은 역할 묶음은 라우터에 한 번 선언 | 상위·하위 의존성 누적. 역할이 다른 API는 별도 라우터 |
| 인증·역할 실패 응답과 흐름 통일 | 매 요청마다 토큰·계정 상태·역할 조회. 캐시는 한 요청 안에서만 적용 |
| 역할 변경·비활성화 즉시 반영 | 공개 API 추가 시 `PUBLIC_OPERATIONS` 동시 수정 필요 |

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
| 초기 계정 | 관리자 계정은 팀 DB 설정 이후 운영 접근이 허용된 환경에서 아래 예시 사용. 수강생·강사는 회원가입 API 사용. 이메일과 닉네임은 환경에 맞게 지정 |

```python
from getpass import getpass

from app.db.session import get_session_factory
from app.domains.auth.schemas import AccountRegistration
from app.domains.auth.service import register_account

registration = AccountRegistration(
    email="admin01@example.com",
    nickname="관리자",
    role="ADMIN",
    password=getpass("Password: "),
)

with get_session_factory()() as db:
    register_account(db, registration)
    db.commit()
```
