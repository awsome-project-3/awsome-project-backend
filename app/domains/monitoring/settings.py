"""조회 대상, 기준값, 화면 이름. 인프라 이름이나 기준이 바뀌면 이 파일만 수정"""

from app.domains.monitoring import repository
from app.domains.monitoring.schemas import TimeRange

RANGES: dict[TimeRange, tuple[int, int]] = {  # 분, 그래프 간격(초)
    "15m": (15, 60),
    "1h": (60, 300),
    "6h": (360, 1800),
    "24h": (1440, 7200),
}
DAY_MINUTES = 1440

# 화면에서 지연으로 표시하는 기준. 알람 기준은 인프라 저장소에서 관리
API_LATENCY_LIMIT_MS = 1000
LLM_LATENCY_LIMIT_S = 8
TUTOR_LATENCY_LIMIT_S = 20
SEARCH_LATENCY_LIMIT_S = 3
ERROR_RATE_LIMIT = 1
AVAILABILITY_GOAL = 99.9

# CloudWatch 조회 대상
RDS = {"DBInstanceIdentifier": f"{repository.NAME_PREFIX}-rds"}
LAMBDA = {"FunctionName": f"{repository.NAME_PREFIX}-rag-ingest"}
TITAN = {"ModelId": "amazon.titan-embed-text-v2:0"}

FEATURE_LABELS = {"TUTOR": "AI 튜터", "JUDGE": "답변 검사"}
PROVIDER_LABELS = {"openai": "OpenAI", "bedrock": "Bedrock"}

# 발생하면 서비스를 사용할 수 없는 알람
CRITICAL_CLOUDWATCH = {f"{repository.NAME_PREFIX}-alb-no-healthy-target"}

# 화면 이름, 네임스페이스, 파드 이름 앞부분, 버전을 읽을 컨테이너
WORKLOADS = (
    ("api · FastAPI", "awsome", "api-", "api"),
    ("redis", "awsome", "redis-", "redis"),
    ("argocd", "argocd", "argocd-", "server"),
    ("prometheus·grafana", "monitoring", "", "prometheus"),
    ("external-secrets", "external-secrets", "external-secrets", "external-secrets"),
    ("alb-controller", "kube-system", "aws-load-balancer-controller", "aws-load-balancer-controller"),
)
