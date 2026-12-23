"""시스템 상태 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class MonitoringErrorCode(ErrorCode):
    GRAFANA_SESSION_REQUIRED = (401, "관리자 화면의 Grafana 버튼으로 다시 열어 주세요.")
    GRAFANA_NOT_ALLOWED = (403, "관리자 화면에서는 조회만 할 수 있습니다.")
    GRAFANA_UNAVAILABLE = (503, "Grafana에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")
