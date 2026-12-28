# 로컬 실행

새 환경에서 백엔드 서버를 실행하는 순서. 명령은 저장소 최상단에서 PowerShell로 실행하는 기준.

## 준비물

| 항목 | 용도 |
| --- | --- |
| Python 3.14 | 서버 실행 |
| Docker Desktop | PostgreSQL + pgvector, Redis 실행 |
| OpenAI API 키 (선택) | AI 튜터 답변과 이의신청 AI 의견 |

OpenAI API 키가 없어도 회원가입, 학습, AI 질문 풀이는 사용 가능

## 1. 가상환경과 라이브러리 설치

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt -c constraints.txt
```

macOS·Linux는 `python3.14 -m venv .venv`, `source .venv/bin/activate` 사용

## 2. DB와 Redis 실행

```powershell
docker run -d --name awsome-pgvector -e POSTGRES_USER=awsome -e POSTGRES_PASSWORD=awsome -e POSTGRES_DB=awsome -p 5433:5432 pgvector/pgvector:pg17
docker run -d --name awsome-redis -p 6379:6379 redis:7-alpine
```

이미 만든 컨테이너는 `docker start awsome-pgvector awsome-redis`로 다시 실행

## 3. 환경 변수 설정

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`.env`에서 아래 값만 입력. 나머지는 기본값 사용

| 변수 | 값 |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://awsome:awsome@localhost:5433/awsome` |
| `AUTH_JWT_SECRET` | 위 명령으로 만든 무작위 문자열 |
| `OPENAI_API_KEY` | AI 튜터를 사용할 때만 입력 |

`.env`는 커밋 금지

## 4. DB 구조와 초기 데이터 준비

먼저 `.env` 값을 현재 터미널에 적용. 터미널을 새로 열 때마다 다시 실행

```powershell
Get-Content .env | ForEach-Object { if ($_ -match '^([A-Z_]+)=(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2] } }
$env:PYTHONUTF8 = "1"
```

macOS·Linux는 이 단계를 생략하고 아래 `python`, `uvicorn` 명령 앞에 `dotenv run --` 추가

아래 명령은 처음 한 번만 순서대로 실행

```powershell
python -m alembic upgrade head
python -m app.domains.harness.review
python -m app.domains.rag.cli seed-dev
python -m app.domains.rag.cli build-content
python -m app.domains.rag.cli ingest --manifest data/rag/upload/content/manifest.jsonl --input-dir data/rag/upload/content
python -m app.domains.practice.seed
python -m app.domains.harness.default_rules 1
```

| 명령 | 준비되는 것 |
| --- | --- |
| `alembic upgrade head` | 테이블 |
| `harness.review` | 이의신청과 차단 신고의 진행 상태를 저장할 테이블 |
| `seed-dev` | 역할, AWS SAA 강의와 목차, 자료 등록용 계정 |
| `build-content`, `ingest` | 튜터가 검색할 학습 자료 |
| `practice.seed` | AI 질문 12문제 |
| `default_rules 1` | 하네스 기본 규칙. `1`은 새 DB에서 `seed-dev`가 만든 관리자 ID |

AI 튜터를 사용하려면 [튜터 설계의 모델 초기값 SQL](tutor/decisions.md#로컬-실행-준비)도 실행

## 5. 서버 실행

```powershell
uvicorn app.main:app --reload
```

| 주소 | 확인할 것 |
| --- | --- |
| `http://localhost:8000/health` | `{"status": "ok"}` 응답 |
| `http://localhost:8000/docs` | Swagger에서 API를 직접 실행하며 확인 (개발용) |

화면까지 함께 확인하려면 [프론트엔드 저장소](https://github.com/awsome-project-3/awsome-project-frontend)를 실행. `/api` 요청은 기본으로 `http://127.0.0.1:8000`에 전달

공개용 API 명세는 `develop`에 병합하면 자동으로 갱신. 미리 보려면 아래 명령 실행 후 `site/index.html` 열기

```powershell
python tools/api-docs/build.py
```

## 6. 계정 만들기

| 역할 | 방법 |
| --- | --- |
| 수강생·강사 | 회원가입 화면 또는 `POST /api/auth/signup` |
| 관리자 | [초기 계정 등록 코드](auth/decisions.md#로컬-검증-및-초기-계정-등록) 실행 |

`seed-dev`가 만든 `admin@example.com`, `instructor@example.com`은 자료 등록용이며 로그인 불가

## 기능별 추가 설정

| 기능 | 필요한 설정 | 없을 때 |
| --- | --- | --- |
| AI 튜터 답변 | `OPENAI_API_KEY`, 모델 초기값 | 답변 실패 (503) |
| 실제 의미 기반 자료 검색 | AWS 로그인, `RAG_EMBEDDING_BACKEND=bedrock`으로 학습 자료를 다시 처리 | 단어가 겹치는 정도로만 검색 |
| 모의시험 | 비공개 S3의 문항 파일 등록, [자리 확인 모델 등록](exam/decisions.md#20-실행-위치) | 시험 목록이 비어 있음 |
| 시스템 상태 지표 | Prometheus와 CloudWatch 연결 | 해당 값만 비어 있음 |

OpenAI와 Bedrock 호출에는 비용 발생. Bedrock 전환 방법은 [RAG 실행 절차](rag/runbook.md#5-실서비스aws-전환) 참조

## 테스트

테스트는 테이블을 지우고 다시 만들기 때문에 **개발용 DB와 다른 DB 사용**

```powershell
docker exec awsome-pgvector createdb -U awsome awsome_test
docker exec awsome-pgvector createdb -U awsome awsome_rag_test
```

일반 테스트

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://awsome:awsome@localhost:5433/awsome_test"
python -m pytest -q --ignore=tests/rag
```

RAG 테스트

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://awsome:awsome@localhost:5433/awsome_rag_test"
$env:RAG_MIGRATION_DIR = "."
python -m pytest -q tests/rag
```

## 문제가 생겼을 때

아래 오류가 나오면 해결 방법대로 조치한 뒤 다시 실행

| 이런 오류가 나오면 | 원인 | 이렇게 해결 |
| --- | --- | --- |
| 명령이나 서버 실행 중 `KeyError: 'DATABASE_URL'` | 현재 터미널에 `.env` 값이 적용되지 않음 | [4단계](#4-db-구조와-초기-데이터-준비)의 `.env` 적용 명령을 다시 실행 |
| DB 접속 중 `Connection refused` | PostgreSQL 컨테이너가 꺼져 있음 | `docker start awsome-pgvector` 실행 |
| 컨테이너 로그에 `exec format error` | 내려받은 Docker 이미지를 실행할 수 없음 | `docker rm awsome-pgvector`, `docker pull pgvector/pgvector:pg17` 실행 후 [2단계](#2-db와-redis-실행)부터 다시 진행 |
| 회원가입·로그인에서 503 `AUTH_UNAVAILABLE` | `AUTH_JWT_SECRET`이 비어 있거나 32바이트보다 짧음 | [3단계](#3-환경-변수-설정)의 명령으로 값을 새로 만들어 `.env`에 입력하고, 다시 적용한 뒤 서버 재시작 |
| 위 값을 고쳐도 회원가입에서 503 `AUTH_UNAVAILABLE` | DB에 역할 데이터가 없음 | `python -m app.domains.rag.cli seed-dev` 실행 |
| 회원가입·로그인에서 400 `AUTH_HTTPS_REQUIRED` | 운영 환경 설정으로 실행됨 | `.env`에 `AUTH_ENVIRONMENT=development` 입력 후 다시 적용하고 서버 재시작 |
| 모의시험에서 503 `EXAM_ANSWER_STORE_UNAVAILABLE` | Redis가 꺼져 있거나 주소가 다름 | `docker start awsome-redis` 실행. 계속되면 `.env`의 `EXAM_REDIS_URL`을 `redis://localhost:6379/0`으로 수정 |
| 튜터 답변에서 503 `TUTOR_UNAVAILABLE` | OpenAI API 키가 없거나 잘못됨 | `.env`에 `OPENAI_API_KEY` 입력 후 다시 적용하고 서버 재시작 |
| 튜터 질문에서 500 오류 | 모델 초기값이 DB에 없음 | [모델 초기값 SQL](tutor/decisions.md#로컬-실행-준비) 실행 |
