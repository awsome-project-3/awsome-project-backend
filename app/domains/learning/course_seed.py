"""강의 목록·검색 확인용 예시 강의를 DB에 넣는 명령줄 도구(로컬·개발 DB 전용).

    python -m app.domains.learning.course_seed [--instructor-email 강사이메일]

- 강의(courses)와 단원(chapters)·섹션(sections) 제목을 넣는다. 섹션 본문은 없어서 학습 화면에서는 '준비 중'으로 보인다.
- 수강 신청을 받는 상태(ACTIVE)로 넣는다.
- 강의 코드(courses.code)가 이미 있으면 강의는 건너뛴다. 단원이 하나도 없는 강의에만 목차를 넣는다.
  여러 번 실행해도 결과가 같다.
- 담당 강사는 --instructor-email로 고르고, 생략하면 강사(INSTRUCTOR) 중 ID가 가장 작은 사용자다.
"""

import argparse
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import column, select, table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.session import get_session_factory

ROOT = Path(__file__).resolve().parents[3]

courses_t = table("courses", column("id"), column("instructor_id"), column("code"), column("title"), column("status"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"), column("title"))
sections_t = table("sections", column("id"), column("chapter_id"), column("sort_order"), column("title"))
users_t = table("users", column("id"), column("email"), column("role_id"))
roles_t = table("roles", column("id"), column("code"))

# (강의 코드, 강의 이름). 검색 확인을 위해 영문 자격증 이름과 한글 입문 강의를 섞었다
SAMPLE_COURSES: list[tuple[str, str]] = [
    ("AWS-CLF", "AWS Certified Cloud Practitioner"),
    ("AWS-DVA", "AWS Certified Developer - Associate"),
    ("AWS-SOA", "AWS Certified SysOps Administrator - Associate"),
    ("AWS-SAP", "AWS Certified Solutions Architect - Professional"),
    ("AWS-BASIC", "AWS 클라우드 기초: EC2·S3 시작하기"),
    ("AWS-NET", "AWS 네트워크 입문: VPC와 서브넷 설계"),
    ("AWS-SEC", "IAM으로 시작하는 AWS 보안"),
]

# 강의 코드별 목차: [(단원 이름, [섹션 이름, ...]), ...]. 단원 번호와 섹션 순서는 목록 순서
CURRICULA: dict[str, list[tuple[str, list[str]]]] = {
    "AWS-CLF": [
        ("클라우드 개념", ["AWS 클라우드의 이점", "클라우드 설계 원칙", "클라우드로 마이그레이션하는 이점과 전략"]),
        ("보안 및 규정 준수", ["AWS 공동 책임 모델", "보안·거버넌스·규정 준수 개념", "AWS 액세스 관리 기능"]),
        ("클라우드 기술 및 서비스", ["AWS 배포 및 운영 방법", "AWS 글로벌 인프라", "컴퓨팅·데이터베이스·네트워크 서비스", "스토리지 서비스"]),
        ("결제, 요금 및 지원", ["요금 모델 비교", "결제·예산·비용 관리 도구", "기술 리소스와 AWS Support 플랜"]),
    ],
    "AWS-DVA": [
        ("AWS 서비스를 사용한 개발", ["AWS에서 호스팅되는 애플리케이션 코드 작성", "AWS Lambda 코드 작성", "애플리케이션 개발에서 데이터 저장소 사용"]),
        ("보안", ["애플리케이션과 AWS 서비스의 인증·권한 부여", "AWS 서비스를 사용한 암호화", "애플리케이션 코드의 민감한 데이터 관리"]),
        ("배포", ["애플리케이션 아티팩트 준비", "개발 환경에서 애플리케이션 테스트", "배포 테스트 자동화", "AWS CI/CD 서비스로 코드 배포"]),
        ("문제 해결 및 최적화", ["근본 원인 분석", "관찰 가능성을 위한 코드 계측", "AWS 서비스와 기능을 사용한 애플리케이션 최적화"]),
    ],
    "AWS-SOA": [
        ("모니터링, 로깅 및 문제 해결", ["지표와 로그 수집·모니터링", "문제 식별과 해결"]),
        ("안정성 및 비즈니스 연속성", ["확장성과 탄력성 구현", "고가용성과 복원력 환경 구현", "백업과 복원 전략 구현"]),
        ("배포, 프로비저닝 및 자동화", ["클라우드 리소스 프로비저닝·유지 관리", "수동·반복 프로세스 자동화"]),
        ("보안 및 규정 준수", ["보안·규정 준수 정책 구현", "데이터·인프라 보호 전략 구현"]),
        ("네트워킹 및 콘텐츠 전송", ["네트워킹 기능과 연결 구현", "도메인·DNS·콘텐츠 전송 구성", "네트워크 연결 문제 해결"]),
    ],
    "AWS-SAP": [
        ("조직 복잡성을 고려한 솔루션 설계", ["네트워크 연결 전략 설계", "보안 제어 정하기", "복원력 있는 아키텍처 설계", "다중 계정 AWS 환경 설계"]),
        ("새로운 솔루션 설계", ["배포 전략 설계", "비즈니스 연속성 보장", "보안 제어 결정", "성능 요구 사항 충족 전략"]),
        ("기존 솔루션의 지속적 개선", ["운영 우수성 개선", "보안 개선", "성능 개선", "비용 최적화 기회 파악"]),
        ("워크로드 마이그레이션 및 현대화", ["마이그레이션 대상 워크로드 선택", "마이그레이션 접근 방식 결정", "새 아키텍처 결정", "현대화 기회 파악"]),
    ],
    "AWS-BASIC": [
        ("클라우드와 AWS 시작하기", ["클라우드 컴퓨팅이란", "AWS 계정 만들기와 콘솔 둘러보기", "리전과 가용 영역"]),
        ("EC2로 서버 만들기", ["EC2 인스턴스 시작하기", "키 페어와 SSH 접속", "인스턴스 유형과 요금", "EBS 볼륨 사용하기"]),
        ("S3로 파일 저장하기", ["버킷과 객체", "버전 관리와 수명 주기", "정적 웹 사이트 호스팅"]),
    ],
    "AWS-NET": [
        ("VPC 기초", ["VPC와 CIDR 블록", "기본 VPC와 사용자 지정 VPC"]),
        ("서브넷과 라우팅", ["퍼블릭·프라이빗 서브넷", "라우팅 테이블", "인터넷 게이트웨이와 NAT 게이트웨이"]),
        ("트래픽 보안", ["보안 그룹", "네트워크 ACL", "VPC 흐름 로그"]),
        ("VPC 연결", ["VPC 피어링", "Transit Gateway", "VPC 엔드포인트"]),
    ],
    "AWS-SEC": [
        ("IAM 기초", ["루트 사용자와 IAM 사용자", "그룹으로 권한 관리", "MFA 설정"]),
        ("IAM 정책 작성", ["정책 구조와 평가 논리", "자격 증명 기반·리소스 기반 정책", "최소 권한 원칙 적용"]),
        ("역할과 임시 자격 증명", ["IAM 역할과 AssumeRole", "EC2·Lambda에 역할 연결", "교차 계정 액세스"]),
        ("계정 보안 모니터링", ["CloudTrail로 API 기록 남기기", "IAM Access Analyzer", "자격 증명 보고서와 정기 점검"]),
    ],
}


def _instructor_id(session: Session, email: str | None) -> int:
    stmt = select(users_t.c.id).join(roles_t, roles_t.c.id == users_t.c.role_id).where(roles_t.c.code == "INSTRUCTOR")
    if email:
        stmt = stmt.where(users_t.c.email == email)
    instructor_id = session.scalar(stmt.order_by(users_t.c.id).limit(1))
    if instructor_id is None:
        raise SystemExit(f"강사 계정이 없습니다: {email or 'INSTRUCTOR 역할 사용자'}")
    return instructor_id


def _add_curricula(session: Session) -> list[str]:
    """단원이 하나도 없는 예시 강의에 목차를 넣고, 목차를 넣은 강의 코드를 돌려준다."""
    added: list[str] = []
    for code, chapters in CURRICULA.items():
        course_id = session.scalar(select(courses_t.c.id).where(courses_t.c.code == code))
        if course_id is None:
            continue
        has_chapters = session.scalar(select(chapters_t.c.id).where(chapters_t.c.course_id == course_id).limit(1))
        if has_chapters is not None:
            continue
        for chapter_no, (chapter_title, sections) in enumerate(chapters, start=1):
            chapter_id = session.scalar(
                insert(chapters_t)
                .values(course_id=course_id, chapter_no=chapter_no, title=chapter_title)
                .returning(chapters_t.c.id)
            )
            session.execute(
                insert(sections_t),
                [
                    {"chapter_id": chapter_id, "sort_order": order, "title": title}
                    for order, title in enumerate(sections, start=1)
                ],
            )
        added.append(code)
    return added


def seed_courses(session: Session, instructor_email: str | None = None) -> tuple[list[str], list[str]]:
    """예시 강의와 목차를 넣고 (새로 넣은 강의 코드, 목차를 넣은 강의 코드)를 돌려준다."""
    instructor_id = _instructor_id(session, instructor_email)
    created = session.scalars(
        insert(courses_t)
        .values(
            [
                {"instructor_id": instructor_id, "code": code, "title": title, "status": "ACTIVE"}
                for code, title in SAMPLE_COURSES
            ]
        )
        .on_conflict_do_nothing(index_elements=["code"])
        .returning(courses_t.c.code)
    ).all()
    curricula = _add_curricula(session)
    session.commit()
    return list(created), curricula


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description="강의 목록·검색 확인용 예시 강의 7개와 목차를 넣는다(로컬·개발 DB 전용)")
    parser.add_argument("--instructor-email", help="담당 강사 이메일. 생략하면 ID가 가장 작은 강사")
    args = parser.parse_args()
    with get_session_factory()() as session:
        created, curricula = seed_courses(session, args.instructor_email)
    skipped = len(SAMPLE_COURSES) - len(created)
    print(f"강의 {len(created)}개 추가: {', '.join(created) or '없음'} (이미 있어 건너뜀 {skipped}개)")
    print(f"목차 추가: {', '.join(curricula) or '없음'}")


if __name__ == "__main__":
    main()
