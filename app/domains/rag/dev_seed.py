"""로컬 전용 커리큘럼 시드 (명세 2절: 강의 1 → 대단원 4 → 섹션 14).

[합의 필요] 강의·단원·섹션 데이터의 소유자는 learning(공통) 담당이다. 이 시드는 로컬 DB와
테스트에서만 쓰고 공유 DB에는 넣지 않는다. 실제 커리큘럼이 있으면 manifest의 task를
resolve_task()로 실제 section_id에 매핑하고, 맞지 않으면 그 자료를 거부한다.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

CURRICULUM: list[tuple[int, str, list[str]]] = [
    (1, "보안", ["접근 권한", "워크로드와 네트워크 보호", "데이터 보안"]),
    (2, "복원력", ["확장성과 느슨한 결합", "고가용성과 내결함성"]),
    (3, "고성능", ["스토리지", "탄력적 컴퓨팅", "DB", "네트워크", "수집·변환"]),
    (4, "비용 최적화", ["스토리지", "컴퓨팅", "DB", "네트워크"]),
]

DEV_USERS = [
    ("ADMIN", "admin", "관리자"),
    ("INSTRUCTOR", "instructor", "강사"),
]


def seed_dev(session: Session, course_code: str = "AWS-SAA") -> int:
    """역할, 개발용 사용자 2명(자료 등록자 ADMIN, 강의 담당 INSTRUCTOR), SAA 커리큘럼이 없으면 넣는다. 강의 id를 반환한다."""
    for code, name in (("STUDENT", "일반 사용자"), ("INSTRUCTOR", "강사"), ("ADMIN", "관리자")):
        session.execute(
            text("INSERT INTO roles (code, name) VALUES (:c, :n) ON CONFLICT (code) DO NOTHING"),
            {"c": code, "n": name},
        )
    for role, login, name in DEV_USERS:
        session.execute(
            text(
                "INSERT INTO users (role_id, login_id, password_hash, display_name) "
                "SELECT id, :login, 'dev-only-not-a-hash', :name FROM roles WHERE code = :role "
                "ON CONFLICT (login_id) DO NOTHING"
            ),
            {"login": login, "name": name, "role": role},
        )
    course_id = session.execute(text("SELECT id FROM courses WHERE code = :c"), {"c": course_code}).scalar()
    if course_id is None:
        course_id = session.execute(
            text(
                "INSERT INTO courses (instructor_id, code, title) "
                "SELECT id, :code, 'AWS Certified Solutions Architect - Associate' FROM users "
                "WHERE login_id = 'instructor' RETURNING id"
            ),
            {"code": course_code},
        ).scalar_one()
        for chapter_no, title, sections in CURRICULUM:
            chapter_id = session.execute(
                text("INSERT INTO chapters (course_id, chapter_no, title) VALUES (:c, :n, :t) RETURNING id"),
                {"c": course_id, "n": chapter_no, "t": title},
            ).scalar_one()
            for order, section_title in enumerate(sections, start=1):
                session.execute(
                    text("INSERT INTO sections (chapter_id, sort_order, title) VALUES (:c, :o, :t)"),
                    {"c": chapter_id, "o": order, "t": f"{chapter_no}.{order} {section_title}"},
                )
    return int(course_id)
