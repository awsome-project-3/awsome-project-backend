"""모의시험 도메인의 공개 서비스. 다른 도메인은 이 모듈의 함수만 호출한다(exam/decisions.md 1.4절).

응시 시작 규칙(exam/decisions.md 1.1절):
- 공개(PUBLISHED)된 시험만, 그 강의에 수강 등록한 수강생만 시작할 수 있다. 역할 검사는 라우터의 require_student가 한다.
- 카메라·자리 확인을 통과해야 시작한다. 카메라와 YOLO는 응시자 PC에서 돌고 서버는 그 결과만 받는다.
  camera_status가 OK이고 seat_state가 UNKNOWN이 아니며, 확인 시각이 최근이어야 한다.
- 학생·시험마다 진행 중 세션은 하나다. 만료된 IN_PROGRESS 세션도 채점·종료 처리 전에는 새로 시작할 수 없다.
- 세션과 비전 관제 초기 상태(vision_live_status, vision_events)는 한 트랜잭션에서 만든다.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.exam import repository as repo
from app.domains.exam.errors import ExamErrorCode
from app.domains.exam.schemas import CameraCheckIn, ExamSessionOut

PUBLISHED = "PUBLISHED"
# 자리 확인 결과를 받아들이는 기간. 확인 직후 시작 버튼을 누르는 흐름을 기준으로 잡는다
CAMERA_CHECK_MAX_AGE = timedelta(seconds=30)
# 응시자 PC 시계가 서버보다 조금 빠른 경우를 허용한다
CAMERA_CHECK_CLOCK_SKEW = timedelta(seconds=5)
CAMERA_OK = "OK"
HEALTH_OK = "OK"
SEAT_UNKNOWN = "UNKNOWN"


def is_exam_in_progress(session: Session, user_id: int) -> bool:
    """사용자가 지금 모의시험을 응시 중인지 반환한다.

    기준: exam_sessions.status = 'IN_PROGRESS'이고 만료 시각 전인 세션이 있다.
    시험 중에 어떤 검색·답변을 막을지는 호출하는 쪽이 정한다.
    """
    return repo.has_in_progress_session(session, user_id, datetime.now(UTC))


def _check_camera(camera: CameraCheckIn, now: datetime) -> None:
    if camera.camera_status != CAMERA_OK or camera.seat_state == SEAT_UNKNOWN:
        raise AppException(ExamErrorCode.EXAM_CAMERA_REQUIRED)
    checked_at = camera.checked_at.astimezone(UTC)
    if checked_at < now - CAMERA_CHECK_MAX_AGE or checked_at > now + CAMERA_CHECK_CLOCK_SKEW:
        raise AppException(ExamErrorCode.EXAM_CAMERA_CHECK_EXPIRED)


def start_exam_session(db: Session, user_id: int, exam_id: int, camera: CameraCheckIn) -> ExamSessionOut:
    exam = repo.get_exam(db, exam_id)
    if exam is None or exam.status != PUBLISHED:
        raise AppException(ExamErrorCode.EXAM_NOT_FOUND)
    if not repo.is_enrolled(db, user_id, exam.course_id):
        raise AppException(ExamErrorCode.EXAM_NOT_ENROLLED)
    if repo.exam_session_in_progress_exists(db, exam_id, user_id):
        raise AppException(ExamErrorCode.EXAM_SESSION_IN_PROGRESS)

    now = datetime.now(UTC)
    _check_camera(camera, now)
    model_version_id = repo.get_model_version_id(db, camera.model_version)
    if model_version_id is None:
        raise AppException(ExamErrorCode.EXAM_UNKNOWN_MODEL_VERSION)

    session_id = str(uuid.uuid4())
    expires_at = now + timedelta(minutes=exam.time_limit_min)
    try:
        repo.add_exam_session(db, session_id, exam_id, user_id, now, expires_at)
        repo.add_initial_vision_status(
            db,
            session_id,
            model_version_id,
            seat_state=camera.seat_state,
            health=HEALTH_OK,
            checked_at=camera.checked_at,
            received_at=now,
        )
        db.commit()
    except IntegrityError:
        # 동시에 들어온 시작 요청은 부분 유니크 인덱스(uq_exam_sessions_in_progress)가 하나만 통과시킨다
        db.rollback()
        raise AppException(ExamErrorCode.EXAM_SESSION_IN_PROGRESS) from None

    return ExamSessionOut(
        session_id=session_id,
        exam_id=exam_id,
        status=repo.IN_PROGRESS,
        started_at=now,
        expires_at=expires_at,
        time_limit_min=exam.time_limit_min,
    )
