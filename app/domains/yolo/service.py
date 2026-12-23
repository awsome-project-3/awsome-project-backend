"""비전 관제 서비스(exam/decisions.md 2장).

수신(응시 PC → 서버):
- Heartbeat는 10초마다, 상태 이벤트는 자리·장치 상태가 바뀌는 즉시 보낸다.
- 세션 확인은 exam 도메인의 get_active_session이 한다: 본인 세션이 아니면 404, 끝났거나 시간이 지났으면 409.
- 응시 PC 시각(last_inference_at, occurred_at)은 sent_at과 서버 수신 시각의 차이로 보정해 서버 시계로 저장한다.
- vision_live_status는 세션당 1행을 갱신하고, vision_events에는 (seat_state, health)가 바뀔 때만 행을 추가한다.
- 장치 이상(health가 OK가 아님)이면 seat_state를 UNKNOWN으로 저장해 이탈(AWAY)과 구분한다.

서버 판정(관제 조회 시점 기준, 위에서부터 먼저 맞는 것):
- 연결 끊김(DISCONNECTED, 회색): Heartbeat가 30초 동안 오지 않음
- 카메라 오류(CAMERA_ERROR, 회색): 응시 PC가 카메라 권한 거부·입력 실패를 보고
- 추론 장애(INFERENCE_DOWN, 회색): Heartbeat는 오는데 마지막 추론 시각이 15초 넘게 갱신되지 않음(추론 실패 보고 포함)
- 자리 비움(AWAY, 빨강): 추론은 정상인데 사람이 10초 이어서 검출되지 않음
- 응시 중(IN_EXAM, 파랑): 그 밖. 자리 비움 10초 미만도 응시 중으로 표시
- 시험 종료: 세션이 닫히면 상태판에서 빠지고 이력만 남음
연결 끊김 이벤트는 끊긴 시점(마지막 수신 + 30초)으로 한 번만 남긴다. 응시 PC는 끊김을 알릴 수 없으므로
관제 조회에서 끊김을 판정한 때와, 끊겼다가 다시 수신된 때 중 먼저 오는 쪽이 기록한다.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.exam import service as exam_service
from app.domains.yolo import repository as repo
from app.domains.yolo.errors import YoloErrorCode
from app.domains.yolo.schemas import (
    BoardSummaryOut,
    CourseBoardOut,
    HeartbeatIn,
    LiveSessionOut,
    StateEventIn,
    ThresholdsOut,
    YoloBoardOut,
    YoloEventListOut,
    YoloEventOut,
)

DISCONNECT_AFTER = timedelta(seconds=30)
INFERENCE_DOWN_AFTER = timedelta(seconds=15)
AWAY_ALERT_AFTER = timedelta(seconds=10)

OK = "OK"
DISCONNECTED = "DISCONNECTED"
INFERENCE_DOWN = "INFERENCE_DOWN"
SEATED, AWAY, UNKNOWN = "SEATED", "AWAY", "UNKNOWN"
CAMERA_ERROR = "CAMERA_ERROR"
IN_EXAM = "IN_EXAM"


def _to_server_clock(client_time: datetime, sent_at: datetime, received_at: datetime) -> datetime:
    """응시 PC 시각을 서버 시계로 옮긴다. 미래 시각은 수신 시각으로 자른다."""
    corrected = client_time + (received_at - sent_at)
    return min(corrected, received_at)


def _reported_seat(seat_state: str, health: str) -> str:
    return seat_state if health == OK else UNKNOWN


def _apply_state(
    db: Session,
    session_id: str,
    live: repo.LiveStatus | None,
    seat_state: str,
    health: str,
    occurred_at: datetime,
    received_at: datetime,
    values: dict[str, object],
) -> None:
    """관제 상태를 갱신하고 바뀌었으면 이벤트를 남긴다. 끊겼다 다시 들어온 경우 끊김 이벤트를 먼저 남긴다."""
    previous = (live.seat_state, live.health) if live else None
    if live and live.last_heartbeat_at and received_at - live.last_heartbeat_at > DISCONNECT_AFTER:
        if live.health != DISCONNECTED:
            repo.add_event(db, session_id, UNKNOWN, DISCONNECTED, live.last_heartbeat_at + DISCONNECT_AFTER)
        previous = (UNKNOWN, DISCONNECTED)
    if previous != (seat_state, health):
        # 늦게 도착한 이벤트가 이력 순서를 뒤집지 않도록 직전 이벤트 이후로 자른다
        last_event_at = repo.get_last_event_at(db, session_id)
        if last_event_at is not None:
            occurred_at = max(occurred_at, last_event_at)
        repo.add_event(db, session_id, seat_state, health, occurred_at)

    values = {**values, "seat_state": seat_state, "health": health, "last_heartbeat_at": received_at}
    if live is None:
        repo.insert_live_status(db, session_id, values)
    else:
        repo.update_live_status(db, session_id, values)


def record_heartbeat(db: Session, user_id: int, session_id: str, body: HeartbeatIn) -> None:
    exam_service.get_active_session(db, user_id, session_id)
    model_version_id = repo.get_model_version_id(db, body.model_version)
    if model_version_id is None:
        raise AppException(YoloErrorCode.YOLO_UNKNOWN_MODEL_VERSION)

    received_at = datetime.now(UTC)
    live = repo.get_live_status(db, session_id)
    inference_at = (
        _to_server_clock(body.last_inference_at, body.sent_at, received_at) if body.last_inference_at else None
    )
    if inference_at is None and live is not None:
        inference_at = live.last_inference_at
    health: str = body.health
    # 화면은 살아 있지만 추론이 멈춘 경우. 다음 조회까지 기다리지 않고 이력에 남긴다
    if health == OK and (inference_at is None or received_at - inference_at > INFERENCE_DOWN_AFTER):
        health = INFERENCE_DOWN
    _apply_state(
        db,
        session_id,
        live,
        _reported_seat(body.seat_state, health),
        health,
        received_at,
        received_at,
        {
            "model_version_id": model_version_id,
            "fps": body.fps,
            "confidence": body.confidence,
            "last_inference_at": inference_at,
        },
    )
    db.commit()


def record_state_event(db: Session, user_id: int, session_id: str, body: StateEventIn) -> None:
    session = exam_service.get_active_session(db, user_id, session_id)
    received_at = datetime.now(UTC)
    occurred_at = max(_to_server_clock(body.occurred_at, body.sent_at, received_at), session.started_at)
    live = repo.get_live_status(db, session_id)
    _apply_state(
        db,
        session_id,
        live,
        _reported_seat(body.seat_state, body.health),
        body.health,
        occurred_at,
        received_at,
        {},
    )
    db.commit()


def judge(
    seat_state: str | None,
    health: str | None,
    last_heartbeat_at: datetime | None,
    last_inference_at: datetime | None,
    away_since: datetime | None,
    now: datetime,
) -> tuple[str, str, str, int | None]:
    """(판정 seat_state, 판정 health, 표시 상태, 자리 비움 초). 자리 비움 초는 AWAY 보고 중이면 10초 미만도 채운다."""
    seat = seat_state or UNKNOWN
    if last_heartbeat_at is None or now - last_heartbeat_at > DISCONNECT_AFTER:
        return seat, DISCONNECTED, DISCONNECTED, None
    if health == CAMERA_ERROR:
        return seat, CAMERA_ERROR, CAMERA_ERROR, None
    if last_inference_at is None or now - last_inference_at > INFERENCE_DOWN_AFTER:
        return seat, INFERENCE_DOWN, INFERENCE_DOWN, None
    if health != OK or seat == UNKNOWN:
        # 추론 실패 보고(INFERENCE_ERROR)나 자리 확인 결과가 없는 경우도 추론 장애로 표시
        return seat, health or INFERENCE_DOWN, INFERENCE_DOWN, None
    if seat == SEATED:
        return seat, OK, IN_EXAM, None
    away = max(timedelta(0), now - away_since) if away_since else timedelta(0)
    display = AWAY if away >= AWAY_ALERT_AFTER else IN_EXAM
    return seat, OK, display, int(away.total_seconds())


def _away_since(events: list[tuple[str, datetime]]) -> datetime | None:
    """마지막으로 이어진 AWAY 구간의 시작 시각."""
    since = None
    for seat_state, occurred_at in events:
        if seat_state == AWAY:
            since = since or occurred_at
        else:
            since = None
    return since


def _record_disconnect(db: Session, row: repo.BoardRow) -> None:
    """브라우저 강제 종료처럼 다시 접속하지 않는 경우에도 끊김 이벤트가 남도록 조회 시점에 기록한다."""
    if row.last_heartbeat_at is None or row.health == DISCONNECTED:
        return
    if repo.mark_disconnected(db, row.session_id, row.last_heartbeat_at):
        repo.add_event(db, row.session_id, UNKNOWN, DISCONNECTED, row.last_heartbeat_at + DISCONNECT_AFTER)


def _summary(counts: dict[str, int]) -> BoardSummaryOut:
    return BoardSummaryOut(
        total=sum(counts.values()),
        in_exam=counts[IN_EXAM],
        away=counts[AWAY],
        camera_error=counts[CAMERA_ERROR],
        inference_down=counts[INFERENCE_DOWN],
        disconnected=counts[DISCONNECTED],
    )


def _empty_counts() -> dict[str, int]:
    return {IN_EXAM: 0, AWAY: 0, CAMERA_ERROR: 0, INFERENCE_DOWN: 0, DISCONNECTED: 0}


def get_board(db: Session) -> YoloBoardOut:
    now = datetime.now(UTC)
    rows = repo.list_board_rows(db, now)
    events = repo.list_session_events(db, [r.session_id for r in rows])
    courses: dict[int, CourseBoardOut] = {}
    counts = _empty_counts()
    course_counts: dict[int, dict[str, int]] = {}
    for row in rows:
        seat, health, display, away_seconds = judge(
            row.seat_state,
            row.health,
            row.last_heartbeat_at,
            row.last_inference_at,
            _away_since(events.get(row.session_id, [])),
            now,
        )
        if display == DISCONNECTED:
            _record_disconnect(db, row)
        counts[display] += 1
        course_counts.setdefault(row.course_id, _empty_counts())[display] += 1
        board = courses.setdefault(
            row.course_id,
            CourseBoardOut(
                course_id=row.course_id, course_title=row.course_title, summary=_summary(_empty_counts()), sessions=[]
            ),
        )
        board.sessions.append(
            LiveSessionOut(
                session_id=row.session_id,
                user_id=row.user_id,
                student_name=row.student_name,
                student_email=row.student_email,
                exam_id=row.exam_id,
                exam_title=row.exam_title,
                started_at=row.started_at,
                expires_at=row.expires_at,
                display_state=display,
                seat_state=seat,
                health=health,
                away_seconds=away_seconds,
                last_heartbeat_at=row.last_heartbeat_at,
                last_inference_at=row.last_inference_at,
                model_version=row.model_version,
                fps=row.fps,
                confidence=row.confidence,
            )
        )
    for course_id, board in courses.items():
        board.summary = _summary(course_counts[course_id])
    db.commit()
    return YoloBoardOut(
        server_time=now,
        thresholds=ThresholdsOut(
            disconnect_seconds=int(DISCONNECT_AFTER.total_seconds()),
            inference_down_seconds=int(INFERENCE_DOWN_AFTER.total_seconds()),
            away_alert_seconds=int(AWAY_ALERT_AFTER.total_seconds()),
        ),
        summary=_summary(counts),
        courses=list(courses.values()),
    )


def list_events(db: Session, session_id: str | None, limit: int) -> YoloEventListOut:
    return YoloEventListOut(
        events=[
            YoloEventOut(
                event_id=e.event_id,
                session_id=e.session_id,
                session_status=e.session_status,
                student_name=e.student_name,
                course_title=e.course_title,
                exam_title=e.exam_title,
                seat_state=e.seat_state,
                health=e.health,
                occurred_at=e.occurred_at,
                received_at=e.received_at,
            )
            for e in repo.list_events(db, session_id, limit)
        ]
    )
