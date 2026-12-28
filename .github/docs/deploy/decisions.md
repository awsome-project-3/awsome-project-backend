# 이미지와 CI/CD 설계

API와 RAG Lambda를 이미지로 만들어 AWS에 올리는 과정의 구성과 결정 기록. AWS 리소스와 클러스터 배포는 인프라 저장소에서 관리.

## 범위

| 저장소 | 담당 |
| --- | --- |
| 백엔드 (이 저장소) | 이미지 정의, PR 검사, ECR 업로드, DB 마이그레이션 파일 |
| 인프라 | ECR, 배포 역할, 비밀값·환경 변수 주입, Argo CD 배포, 마이그레이션 실행 |

```mermaid
%%{init: {"flowchart": {"curve": "basis", "nodeSpacing": 55, "rankSpacing": 75, "padding": 20, "diagramPadding": 24, "htmlLabels": true}, "themeVariables": {"fontSize": "15px"}}}%%
flowchart LR
  subgraph B["백엔드 저장소"]
    PR["<b>PR</b>"] --> CI["<b>CI</b><br/>테스트 · 마이그레이션 · 이미지 빌드"]
    CI --> M["<b>develop 병합</b>"] --> D["<b>Deploy</b><br/>이미지 2종 빌드"]
  end
  D ==> ECR[("<b>ECR</b><br/>태그: 커밋 해시")]
  ECR -->|"운영 버전 자동 변경"| INFRA["<b>인프라 저장소</b><br/>Argo CD가 API 배포"]
  ECR ==>|"자동 갱신"| L["<b>RAG Lambda</b>"]

  class PR,CI,M,D edge
  class ECR data
  class INFRA comp
  class L ops
  classDef edge fill:#E6F1FB,stroke:#185FA5,color:#0C447C,stroke-width:1.5px
  classDef ops fill:#E1F5EE,stroke:#0F6E56,color:#085041,stroke-width:1.5px
  classDef comp fill:#EEEDFE,stroke:#534AB7,color:#3C3489,stroke-width:1.5px
  classDef data fill:#FAEEDA,stroke:#854F0B,color:#633806,stroke-width:1.5px
  style B fill:#F7FAFE,stroke:#B5D0EC,color:#0C447C
```

**범례** 파랑 = 백엔드 CI/CD · 주황 = 이미지 저장소 · 보라 = 인프라 저장소 · 초록 = 실행 환경 · 굵은 선: 자동 진행

## 파일

| 파일 | 역할 |
| --- | --- |
| `Dockerfile` | API 이미지. 포트 8000, 관리자 권한 없는 사용자. 마이그레이션도 같은 이미지로 실행 |
| `Dockerfile.lambda` | RAG Lambda 이미지. 핸들러 `app.domains.rag.lambda_handler.handler` |
| `.dockerignore` | 필요한 폴더만 포함. `.env`, 테스트, 로컬 자료 제외 |
| `constraints.txt` | 라이브러리 버전 고정 |
| `alembic.ini`, `migrations/` | DB 구조 변경 이력 |
| `app/core/origin.py` | CloudFront 비밀 헤더 검증 |
| `.github/workflows/ci.yml` | PR 검사 |
| `.github/workflows/deploy.yml` | `develop` 병합 시 ECR 업로드 |
| `.github/workflows/api-docs.yml` | `develop` 병합 시 공개용 API 명세 갱신 |

## CI/CD

| 워크플로 | 실행 시점 | 작업 | AWS 권한 |
| --- | --- | --- | --- |
| CI `verify` | `develop`·`main` 대상 PR | 전체 테스트(RAG는 전용 DB), 빈 DB에 마이그레이션 적용 | 없음 |
| CI `image` | `develop`·`main` 대상 PR | 이미지 2종 빌드, API `/health` 응답과 Lambda 핸들러 로드 확인 | 없음 |
| Deploy `image` | `develop` push, 수동 실행 | 이미지 2종 빌드 후 ECR 업로드, RAG Lambda 코드 갱신 | 배포 역할 |
| API Docs | `develop` push(코드 변경 시), 수동 실행 | API 명세 생성 후 GitHub Pages 공개. 운영 배포와 분리 | 없음 |

### GitHub 설정

| 항목 | 값 |
| --- | --- |
| Secrets | `AWS_DEPLOY_ROLE_ARN`. 계정 ID가 들어 있어 Variables 사용 금지 |
| `develop` 룰셋 | `verify`, `image` 통과 필수 |

## 결정 사항

| 결정 | 이유 |
| --- | --- |
| AWS Access Key 대신 GitHub OIDC 역할 사용 | 장기 키를 저장하지 않음. 역할은 `develop` 브랜치에서만 사용 가능 |
| 이미지 태그는 커밋 해시 | 배포된 코드를 바로 확인. ECR에서 태그 덮어쓰기를 금지해 `latest` 사용 불가 |
| 이미지 업로드 후 인프라 저장소의 운영 버전을 자동 변경 | `develop` 병합만으로 운영까지 배포. 배포 승인은 코드와 테스트를 볼 수 있는 백엔드 PR에서 1번 |
| 최신 커밋일 때만 운영 버전 변경 | 이전 워크플로를 다시 실행해도 운영이 옛 버전으로 돌아가지 않음 |
| 인프라 저장소 접근은 GitHub App 단기 토큰 | 개인 계정에 묶이지 않고 권한을 인프라 저장소의 파일 쓰기로 제한 |
| 빌드를 마친 뒤 AWS 권한 획득 | 외부 패키지 설치 과정에 권한이 노출되지 않음 |
| `requirements.txt`는 유지, 버전은 `constraints.txt`에서 고정 | 로컬 설치 방법을 바꾸지 않고 운영 버전만 고정 |
| Lambda 이미지는 `--provenance=false`로 빌드 | 부가 정보가 붙은 이미지는 Lambda에서 사용 불가 |
| Lambda의 DB 주소는 Secrets Manager에서 읽음 | 환경 변수에 비밀번호를 평문으로 두지 않음. `DATABASE_SECRET_ID`에 보관함 이름만 전달 |
| `/health`는 DB를 확인하지 않음 | DB 장애 때 파드가 반복 재시작되는 상황 방지 |

### CloudFront 비밀 헤더

운영에서는 CloudFront → 로드밸런서 구간이 HTTP라서 `request.url.scheme`이 `http`로 보이고, 운영 모드 로그인이 거부됨. CloudFront만 아는 값을 `X-Origin-Verify` 헤더로 받아 일치할 때만 HTTPS 접속으로 인정

| 상황 | 동작 |
| --- | --- |
| `ORIGIN_VERIFY_SECRET` 비어 있음 (로컬) | 검증하지 않음 |
| 헤더 일치 | HTTPS로 인정, 접속자 IP는 `X-Forwarded-For` 끝에서 두 번째 값 사용 |
| 헤더 불일치·누락 | 403 `ORIGIN_FORBIDDEN` |
| `/health` | 검증 제외 |

## API 명세 공개

공개 주소: [AWSome API 명세](https://awsome-project-3.github.io/awsome-project-backend/)

| 구분 | 사용 목적 |
| --- | --- |
| Swagger (`localhost:8000/docs`) | 개발 중 API 직접 실행 |
| 공개 페이지 (GitHub Pages) | 외부에서 보는 읽기 전용 명세 |

1. PR에서 명세가 만들어지는지 검사
2. `develop` 병합 시 `api-docs.yml`이 `tools/api-docs/build.py` 실행
3. FastAPI 코드에서 요청·응답, 권한, 오류 코드를 읽어 HTML 생성
4. GitHub Pages에 공개

- 생성한 HTML은 커밋하지 않음. 코드와 명세가 달라지는 상황 방지
- 운영 배포와 분리. 명세 생성에 실패해도 서버 배포는 계속 진행
- 새 도메인의 API는 "기타" 메뉴에 표시. 메뉴 위치는 `build.py`의 `GROUPS`에서 지정

## 작업 방법

| 작업 | 방법 |
| --- | --- |
| 라이브러리 추가 | `requirements.txt`에 이름 추가, `constraints.txt`에 확인한 버전 추가 |
| 운영과 같은 버전 설치 | `pip install -r requirements-dev.txt -c constraints.txt` |
| DB 구조 변경 | `alembic revision -m "설명"`으로 파일 생성 후 PR에 포함. 적용은 배포 시 자동 실행 |
| 컬럼 삭제·이름 변경 | 새 컬럼 추가 → 코드 전환 → 다음 배포에서 기존 컬럼 삭제 |

## 이미지 취약점 조치

ECR이 업로드된 이미지의 OS 패키지를 공개 취약점 목록(CVE)과 자동 비교. 2026-12-23 첫 업로드에서 기본 이미지의 OS 패키지에 CRITICAL·HIGH 발견

| 이미지 | 발견 위치 | 현재 판단 |
| --- | --- | --- |
| API | `perl`, `util-linux` | 우리 코드가 직접 사용하지 않는 OS 패키지 |
| RAG Lambda | `glibc`, `krb5`, `sqlite` 등 | AWS 공식 이미지에 포함. 외부 직접 접속 경로 없음 |

- 패키지 종류를 기준으로 한 판단이며 취약점별 상세 분석은 미실시
- 피해를 줄이는 현재 설정: API는 관리자 권한 없는 사용자로 실행, CloudFront를 거친 요청만 허용, 최소 AWS 권한

### 조치 순서

1. 기본 이미지 업데이트: 최신 `python:3.14-slim`, `public.ecr.aws/lambda/python:3.14`로 다시 빌드
2. 해결되지 않으면 OS 패키지 업데이트를 라이브러리 설치 전에 추가

   | 파일 | 추가할 명령 |
   | --- | --- |
   | `Dockerfile` | `RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*` |
   | `Dockerfile.lambda` | `RUN dnf upgrade -y && dnf clean all` |

3. 사용하지 않는 패키지 제거 또는 더 작은 기본 이미지 검토
4. PR의 CI `image` 통과 확인 후 병합, ECR 검사 결과 재확인

- 조치 시점: 발표 후. 실사용자 공개 전 필수
- 검사 결과 확인 방법은 인프라 저장소의 확장 계획 문서 참조


## 남은 작업

- [ ] 기본 이미지 취약점 조치 ([조치 순서](#조치-순서))
- [ ] `develop` 룰셋에 `verify`, `image` 통과 필수 추가
- [ ] 운영 버전 자동 변경(`release-api`)의 첫 실행 확인
- [x] Lambda 생성 후 `update-function-code` 단계 추가
