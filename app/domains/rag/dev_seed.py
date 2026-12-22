"""로컬 전용 커리큘럼 시드 (명세 2절: 강의 1 → 대단원 4 → 섹션 14).

단원·섹션 이름은 SAA-C03 시험 안내서의 콘텐츠 도메인·작업 이름을 그대로 쓴다.

[합의 필요] 강의·단원·섹션 데이터의 소유자는 learning(공통) 담당이다. 이 시드는 로컬 DB와
테스트에서만 쓰고 공유 DB에는 넣지 않는다. 실제 커리큘럼이 있으면 manifest의 task를
resolve_task()로 실제 section_id에 매핑하고, 맞지 않으면 그 자료를 거부한다.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

CURRICULUM: list[tuple[int, str, list[str]]] = [
    (1, "보안 아키텍처 설계", [
        "AWS 리소스에 대한 보안 액세스 설계",
        "안전한 워크로드 및 애플리케이션 설계",
        "적합한 데이터 보안 제어 결정",
    ]),
    (2, "복원력을 갖춘 아키텍처 설계", [
        "확장 가능하고 느슨하게 결합된 아키텍처 설계",
        "고가용성 및 내결함성 아키텍처 설계",
    ]),
    (3, "고성능 아키텍처 설계", [
        "고성능 및 확장 가능한 스토리지 솔루션 결정",
        "고성능의 탄력적인 컴퓨팅 솔루션 설계",
        "고성능 데이터베이스 솔루션 결정",
        "고성능 및 확장 가능한 네트워크 아키텍처 결정",
        "고성능 데이터 수집 및 변환 솔루션 결정",
    ]),
    (4, "비용에 최적화된 아키텍처 설계", [
        "비용에 최적화된 스토리지 솔루션 설계",
        "비용에 최적화된 컴퓨팅 솔루션 설계",
        "비용에 최적화된 데이터베이스 솔루션 설계",
        "비용에 최적화된 네트워크 아키텍처 설계",
    ]),
]

DEV_ADMIN_EMAIL = "admin@example.com"
DEV_INSTRUCTOR_EMAIL = "instructor@example.com"

# (역할, 이메일, 닉네임). password_hash가 Argon2id 해시가 아니므로 로그인 불가한 데이터 등록용 계정
DEV_USERS = [
    ("ADMIN", DEV_ADMIN_EMAIL, "관리자"),
    ("INSTRUCTOR", DEV_INSTRUCTOR_EMAIL, "강사"),
]


def seed_dev(session: Session, course_code: str = "AWS-SAA") -> int:
    """역할, 개발용 사용자 2명(자료 등록자 ADMIN, 강의 담당 INSTRUCTOR), SAA 커리큘럼이 없으면 넣는다. 강의 id를 반환한다."""
    for code, name in (("STUDENT", "일반 사용자"), ("INSTRUCTOR", "강사"), ("ADMIN", "관리자")):
        session.execute(
            text("INSERT INTO roles (code, name) VALUES (:c, :n) ON CONFLICT (code) DO NOTHING"),
            {"c": code, "n": name},
        )
    for role, email, nickname in DEV_USERS:
        session.execute(
            text(
                "INSERT INTO users (role_id, email, password_hash, nickname) "
                "SELECT id, :email, 'dev-only-not-a-hash', :nickname FROM roles WHERE code = :role "
                "ON CONFLICT (email) DO NOTHING"
            ),
            {"email": email, "nickname": nickname, "role": role},
        )
    course_id = session.execute(text("SELECT id FROM courses WHERE code = :c"), {"c": course_code}).scalar()
    if course_id is None:
        course_id = session.execute(
            text(
                "INSERT INTO courses (instructor_id, code, title) "
                "SELECT id, :code, 'AWS Certified Solutions Architect - Associate' FROM users "
                "WHERE email = :instructor RETURNING id"
            ),
            {"code": course_code, "instructor": DEV_INSTRUCTOR_EMAIL},
        ).scalar_one()
        for chapter_no, title, sections in CURRICULUM:
            chapter_id = session.execute(
                text("INSERT INTO chapters (course_id, chapter_no, title) VALUES (:c, :n, :t) RETURNING id"),
                {"c": course_id, "n": chapter_no, "t": title},
            ).scalar_one()
            for order, section_title in enumerate(sections, start=1):
                session.execute(
                    text("INSERT INTO sections (chapter_id, sort_order, title) VALUES (:c, :o, :t)"),
                    {"c": chapter_id, "o": order, "t": section_title},  # 번호는 sort_order로 표시한다
                )
    return int(course_id)
