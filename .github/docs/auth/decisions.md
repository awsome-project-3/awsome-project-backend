# 인증·인가 설계

## 범위

자체 로그인, 내 정보 조회, 기존 차단 신고 생성·조회에 공통 인증을 연결한다. 계정은 운영자가 사전에 등록한다. 액세스 토큰의 유효기간은 15분이며, 만료 시 다시 로그인한다. 회원가입, 토큰 갱신, 서버 세션 및 로그아웃 API는 후속 작업이다.

## API

| 메서드와 경로 | 인증·권한 | 성공 | 오류 |
| --- | --- | --- | --- |
| `POST /api/auth/login` | 공개 | 200, 액세스 토큰 | 401 계정 없음·비밀번호 불일치·비활성 계정, 422 입력 검증 |
| `GET /api/auth/me` | 활성 사용자 | 200, 본인의 사용자 정보 | 401 유효한 인증 정보 없음 |
| `POST /api/block-reports` | STUDENT, 본인 차단 이벤트 | 201, 신고 생성 | 401 인증 실패, 403 역할·소유권 불일치, 404 이벤트 없음, 409 중복 신고, 422 입력 검증 |
| `GET /api/block-reports/{report_id}` | STUDENT, 본인 신고 | 200, 신고 상세 | 401 인증 실패, 403 역할·소유권 불일치, 404 신고 없음, 422 경로 값 검증 |

- 로그인 JSON 요청은 `login_id`와 `password`다. 로그인 ID는 앞뒤 공백을 제거하고 ASCII 영문 소문자로 정규화한다. 저장 형식은 영문 소문자, 숫자, 점, 밑줄, 하이픈으로 1~50자다. 비밀번호는 공백을 포함한 입력 그대로 1~1024자를 받는다.
- 로그인 응답은 `{"access_token":"…","token_type":"bearer","expires_in":900}`이다. 인증 실패 사유는 공통 401 메시지로 반환한다.
- 내 정보 조회 응답 예시는 `{"id":1,"login_id":"student01","display_name":"학습자","role":"STUDENT"}`이다. 요청의 `Authorization: Bearer <access_token>` 헤더를 사용한다. 401에는 `WWW-Authenticate: Bearer`를 포함한다.
- 차단 신고 생성 요청은 `event_id`와 `reason`을 받는다. 차단 신고 요청·응답 구조는 [하네스 설계](../harness/decisions.md)를 따른다.

## 계층과 권한 판단

- `auth/router.py`에서 HTTP 요청·응답을 처리한다. `auth/schemas.py`의 Pydantic 모델에서 입력을 검증한다. `auth/service.py`에서 계정 등록, 비밀번호 확인, 토큰 발급·검증, 계정 활성 여부를 다룬다. `auth/repository.py`에서 사용자와 역할을 조회하고 사용자 레코드를 저장한다.
- `app/api/dependencies.py`의 `get_current_user`가 보호 API의 공통 인증 진입점이다. `HTTPBearer`로 토큰을 받고 PyJWT로 서명과 `sub`, `iat`, `exp`, `iss`, `aud`를 검증한다. 토큰의 `sub`는 문자열 형태의 사용자 ID다. 비밀번호는 `pwdlib[argon2]`로 검증한다.
- 보호 요청마다 DB에서 현재 계정 상태와 역할을 조회한다. 비활성화와 역할 변경은 다음 요청부터 적용된다. `require_student`로 역할을 확인하고, 차단 신고의 소유권은 하네스 서비스에서 검사한다. `ADMIN`과 `INSTRUCTOR`는 학생 전용 API 접근 권한을 상속하지 않는다. 강의 담당자나 수강 여부처럼 리소스에 따라 달라지는 권한은 각 도메인에서 검사한다.

## 비밀번호 검증과 저장

- 새 계정의 비밀번호는 15~128자이며, 영문 대·소문자 중 하나, 숫자, ASCII 특수문자를 각각 한 자 이상 포함해야 한다. Pydantic의 `Field`로 길이를 확인하고 `AfterValidator`로 문자 구성을 검사한다.
- 계정 등록 시 서버가 입력한 비밀번호를 솔트가 포함된 Argon2id 해시로 저장한다. 로그인 시 클라이언트는 HTTPS로 비밀번호를 전달하고, 서버는 DB의 해시를 읽어 `pwdlib`의 검증 함수에 입력값과 함께 전달한다.
- 문자 구성 규칙은 새 비밀번호를 정할 때 적용한다. 로그인은 기존 비밀번호와의 호환을 위해 1~1024자 입력을 그대로 검증한다. 비밀번호의 앞뒤 공백은 제거하지 않는다. 로그인 입력 검증 오류의 HTTP 상태는 422다.

## 스키마와 적용

- `users.role_id`는 `roles.id`를 참조하는 필수 FK다. 사용자당 역할 하나를 사용한다. `roles.code`는 UNIQUE이며 `STUDENT`, `INSTRUCTOR`, `ADMIN`을 마이그레이션에서 등록한다.
- `users.login_id`는 NOT NULL, UNIQUE이며 정규화된 형식만 저장한다. `users.status`는 `ACTIVE` 또는 `INACTIVE`를 허용하고 기본값은 `ACTIVE`다. 생성·수정 시각은 PostgreSQL의 시간대 포함 타입을 사용한다. `updated_at`은 SQLAlchemy에서 갱신한다.
- 이 마이그레이션은 인증 테이블과 역할 초기 데이터의 적용 단위다. 새 DB에서 차단 신고까지 호출하려면 하네스 테이블과 테스트용 차단 이벤트도 준비해야 한다. 기존 하네스 테이블의 사용자 참조 FK를 연결하는 작업은 기존 데이터 정합성과 생성 순서를 확인한 뒤 별도 마이그레이션으로 수행한다.
- PowerShell에서 `py -3.14 -m venv .venv`, `.\.venv\Scripts\Activate.ps1`, `python -m pip install -r requirements-dev.txt` 순으로 실행한다. `DATABASE_URL`과 `AUTH_JWT_SECRET`을 프로세스 환경 변수로 주입하고, `python -m alembic upgrade head`로 적용한 다음 `python -m uvicorn app.main:app`으로 실행한다. 서명 키는 환경별로 독립된 무작위 값으로 생성하고 최소 32바이트를 사용한다. 예시는 `python -c "import secrets; print(secrets.token_urlsafe(48))"`이다.
- 초기 계정은 운영 접근이 허용된 환경에서 아래처럼 등록할 수 있다. 예시 ID와 이름은 환경에 맞게 수정한다.

```python
from getpass import getpass

from app.db.session import get_session_factory
from app.domains.auth.schemas import AccountRegistration
from app.domains.auth.service import register_account

registration = AccountRegistration(
    login_id="student01",
    display_name="학습자",
    role="STUDENT",
    password=getpass("Password: "),
)

with get_session_factory()() as db:
    register_account(db, registration)
    db.commit()
```
