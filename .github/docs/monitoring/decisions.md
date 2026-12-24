# 시스템 상태 설계 결정

관리자 `시스템 상태` 화면에 운영 지표를 모아 제공하는 기능.

| 항목 | 내용 |
| --- | --- |
| 코드 위치 | `app/domains/monitoring/`, 지표 수집은 `app/core/metrics.py` |
| 테이블 | 없음. `cost_daily`, 하네스 기록, `alembic_version` 조회만 |

## API

| 메서드와 경로 | 권한 | 용도 |
| --- | --- | --- |
| `GET /api/admin/monitoring/overview?range=1h` | 관리자 | 시스템 상태 전체. `range`는 `15m`, `1h`, `6h`, `24h` |
| `GET /api/admin/monitoring/prompts` | 관리자 | AI 튜터에 입력한 최근 질문 50개. 최신순 |
| `POST /api/admin/monitoring/grafana-session` | 관리자 | 1시간 동안 Grafana를 볼 수 있는 쿠키 발급 |
| `GET·POST /api/admin/grafana/*` | 위에서 받은 쿠키 | Grafana 읽기 전용 중계 |

## 구조

```mermaid
%%{init: {"flowchart": {"curve": "basis", "nodeSpacing": 55, "rankSpacing": 75, "padding": 20, "diagramPadding": 24, "htmlLabels": true}, "themeVariables": {"fontSize": "15px"}}}%%
flowchart LR
  UI["<b>시스템 상태 화면</b>"] ==> S["<b>service.py</b><br/>화면 항목으로 계산"]
  S --> R["<b>collector.py · repository.py</b><br/>외부 조회 · 실패 시 값 없음"]
  R --> P["<b>Prometheus</b><br/>파드 · API · AI 모델"]
  R --> C["<b>CloudWatch</b><br/>ALB · RDS · Lambda · Bedrock"]
  R --> RE[("<b>Redis</b><br/>메모리 · 적중률")]
  S --> DB[("<b>PostgreSQL</b><br/>비용 · 차단 기록")]
  M["<b>metrics.py</b><br/>지표 전용 포트"] -->|"15초마다 수집"| P

  class UI edge
  class S,R,M comp
  class P,C ops
  class RE,DB data
  classDef edge fill:#E6F1FB,stroke:#185FA5,color:#0C447C,stroke-width:1.5px
  classDef ops fill:#E1F5EE,stroke:#0F6E56,color:#085041,stroke-width:1.5px
  classDef comp fill:#EEEDFE,stroke:#534AB7,color:#3C3489,stroke-width:1.5px
  classDef data fill:#FAEEDA,stroke:#854F0B,color:#633806,stroke-width:1.5px
```

**범례** 파랑 = 화면 · 보라 = 백엔드 코드 · 초록 = 지표 저장소 · 주황 = 데이터 · 굵은 선: 관리자 요청

### 파일별 역할

공통 구조 `router → service → repository`를 따르고, 조회 항목과 화면 계산이 많아 필요한 파일만 추가

| 파일 | 역할 | 수정하는 경우 |
| --- | --- | --- |
| `router.py`, `schemas.py` | API 경로와 응답 형식 | 화면에 새 항목 추가 |
| `service.py` | 결과 조립, 10초 재사용 | 항목 구성 변경 |
| `repository.py` | Prometheus, CloudWatch, Redis, DB 접속 | 접속 방식 변경 |
| `collector.py` | 조회식 정의, 지표와 알람 동시 조회 | 새 지표나 알람 추가 |
| `infra_status.py` | 워크로드, AWS 서비스, 서비스 연결 계산 | 인프라 영역의 표시 값 변경 |
| `usage_status.py` | 요약, 핵심 지표, 추이, 튜터, LLM 비용 계산 | 사용 현황 영역의 표시 값 변경 |
| `grafana.py` | Grafana 쿠키 발급과 중계 | 중계 범위 변경 |
| `settings.py`, `values.py` | 조회 대상과 기준값, 공통 계산 | 지연 기준이나 인프라 이름 변경 |

## 결정 사항

| 결정 | 이유 |
| --- | --- |
| 지표는 `METRICS_PORT`의 별도 포트로 제공 | 로드밸런서가 연결하지 않아 외부에서 볼 수 없음. 로컬에서는 비워 두면 실행하지 않음 |
| 지표에는 주소 대신 경로 형식 기록 | ID마다 지표가 늘어나는 상황과 개인정보 기록 방지 |
| 조회 실패는 `null`, 상태는 `unknown` | 한 곳이 멈춰도 나머지 표시. 예시 값이나 0으로 오해하지 않음 |
| 결과를 10초 동안 재사용 | 여러 관리자가 봐도 AWS 호출이 늘지 않음 |
| 알람 기준은 인프라 저장소에서 읽음 | 화면과 실제 알람의 기준이 달라지지 않음 |
| 이미지 주소는 태그만 응답 | 주소에 AWS 계정 ID 포함 |

### Grafana 중계

- 새 탭은 로그인 토큰을 보내지 못해 별도 쿠키로 확인. `public_router`에 등록하지만 모든 요청에서 쿠키를 검사하고, 쿠키는 관리자에게만 발급
- 쿠키는 Grafana 경로에서만 전송, 화면 코드에서 읽을 수 없음, 다른 사이트의 요청에는 전송하지 않음
- 로그인·관리 경로는 차단. 로그인 토큰, 쿠키, 비밀 헤더는 Grafana에 전달하지 않음
- 선택 이유와 비교는 인프라 저장소 `docs/decisions/D-015-grafana-access.md` 참조

### 최근 사용자 질문

| 항목 | 결정 | 이유 |
| --- | --- | --- |
| 목적 | AWS 학습과 관련 없는 질문을 찾아 하네스 규칙을 만들 때 참고 | AWS 학습 질문만 받는 서비스 |
| 조회 범위 | `tutor_messages`에서 `role = USER`인 최근 50개 | 답변 제외 |
| 제공 값 | 메시지 ID, 질문 내용, 작성 시각 | 작성자를 알 수 있는 닉네임, 사용자 ID, 대화 ID 제외 |
| 개인정보 | 저장할 때 가려진 연락처와 이메일을 그대로 사용 | 이름 등 다른 정보는 가려지지 않으므로 관리자만 조회 |
| 별도 API | `overview`와 분리 | 운영 대시보드도 `overview`를 사용하므로 질문 내용이 불필요하게 전달되는 것 방지 |

## 값의 기준

| 값 | 기준 |
| --- | --- |
| 가용성, 서버 오류 비율 | 로드밸런서의 요청 수와 5xx. 정상 파드가 없어 로드밸런서가 직접 응답한 오류 포함 |
| API 응답 시간, AI 응답 시간 | 요청 100번 중 95번이 끝나는 시간(p95). API는 AI 답변 제외 |
| 화면 표현 | `p95`, `5xx` 대신 `응답 시간`, `서버 오류`로 표시하고 그래프에 설명 추가 |
| 임베딩, 문서 처리, 모델 호출 수 | 화면에서 고른 기간(15분~24시간) 동안의 합계. 같은 기간으로 세어 서로 비교 가능 |
| 모델 호출 수 계산 | 파드별 마지막 값에서 기간 시작 값을 뺌. `increase`는 배포로 새로 시작한 파드의 첫 호출을 세지 않음 |
| 튜터 응답 구간 | 조회 기간 질문의 구간별 시간 합계 ÷ 질문 수 |
| 모델별 호출 비중 | 고른 기간의 기능별 호출 수, 오류율, 응답 시간. 모델 이름은 `cost_daily`의 마지막 기록 사용 |
| 서비스 요약 (`services`) | 운영 대시보드 카드용. API·튜터·RAG·LiteLLM은 최근 24시간 p95, 버전은 실행 중인 이미지와 라이브러리에서 읽음 |
| CloudFront, S3 | 응답이 CloudFront를 거쳐 표시되므로 정상으로 고정 |

## 남은 한계

- 로컬에는 Prometheus가 없어 대부분 "값 없음"으로 표시
- API 파드가 재시작되면 그 파드의 누적 값이 0부터 다시 시작. 증가량 계산에는 영향이 작음
- Bedrock 값은 같은 AWS 계정의 Titan 호출 전체
- API가 모두 중단되면 이 화면도 볼 수 없음. Grafana로 확인
