# AWSome 백엔드 문서

공통 규칙과 도메인별 설계 결정을 모은 목차입니다.

## 공통

| 문서 | 내용 |
| --- | --- |
| [로컬 실행](local-development.md) | 설치, DB 준비, 서버 실행, 테스트 |
| [코드 구조와 계층 설계](architecture.md) | 디렉터리 구조, 계층별 역할, 공통 예외 처리 |
| [공통 개발 컨벤션](conventions.md) | 팀 공통 개발 규칙 |
| [API 명세](https://awsome-project-3.github.io/awsome-project-backend/) | 기능별 요청·응답, 권한, 오류 코드. `develop` 병합 시 자동 갱신 |

## 도메인별 설계

| 도메인 | 문서 | 내용 |
| --- | --- | --- |
| `auth` | [인증·인가](auth/decisions.md) | 회원가입, 로그인, 로그아웃, 역할별 접근 제어 |
| `learning` | [학습 진도](learning/decisions.md) | 수강 신청, 섹션 잠금, 진도와 학습 통계 |
| `tutor` | [AI 튜터](tutor/decisions.md) | LangGraph 질의응답 흐름, AWS 공식 문서 검색 |
| `harness` | [LLM 하네스](harness/decisions.md) · [차단 규칙과 근거](harness/HARNESS.md) | 모델 호출 관문, 규칙 관리, 차단 신고 검토 |
| `rag` | [RAG](rag/decisions.md) · [실행 절차](rag/runbook.md) · [검색 서비스](rag/search-proposal.md) | 자료 적재, 청킹, 임베딩, 벡터 검색 |
| `practice` | [AI 질문](practice/decisions.md) | 단원별 문제 풀이, 채점, 해설과 근거 |
| `appeal` | [이의신청](appeal/decisions.md) | AI 재평가, 강사 판단, 관리자 최종 결정 |
| `exam` | [모의시험·비전 관제](exam/decisions.md) | 응시, 답안 저장, 채점, 자리 확인 관제 |
| `yolo` | [YOLO 자리 확인 모델](yolo/decisions.md) | 평가 이미지, INT8 양자화, 모델 비교와 채택 근거 |
| `admin` | [관리자](admin/decisions.md) | 대시보드, AI 호출과 비용 기록, 감사 로그 |
| `monitoring` | [시스템 상태](monitoring/decisions.md) | 지표 수집과 조회, Grafana 중계 |

## 배포

| 문서 | 내용 |
| --- | --- |
| [이미지와 CI/CD](deploy/decisions.md) | 이미지 빌드, PR 검사, 자동 배포, 취약점 조치 |
