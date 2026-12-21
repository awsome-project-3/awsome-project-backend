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
