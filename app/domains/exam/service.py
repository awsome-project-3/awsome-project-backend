"""모의시험 도메인의 공개 서비스. 다른 도메인은 이 모듈의 함수만 호출한다(exam/decisions.md 1.4절)."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.domains.exam import repository as repo


def is_exam_in_progress(session: Session, user_id: int) -> bool:
    """사용자가 지금 모의시험을 응시 중인지 반환한다.

    기준: exam_sessions.status = 'IN_PROGRESS'이고 만료 시각 전인 세션이 있다.
    시험 중에 어떤 검색·답변을 막을지는 호출하는 쪽이 정한다.
    """
    return repo.has_in_progress_session(session, user_id, datetime.now(UTC))
