"""초기 규칙 등록. 실행: python -m app.domains.harness.default_rules <관리자 사용자 ID>"""

import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.domains.harness import repository
from app.domains.harness.models import HarnessConfigVersion, HarnessRule

DEFAULT_RULES = json.loads(
    Path(__file__).with_suffix(".json").read_text(encoding="utf-8")
)


def register_default_rules(db: Session, created_by: int) -> list[str]:
    """DB에 없는 규칙만 등록하고 등록한 코드 반환. 기존 운영값은 변경하지 않음."""
    existing = repository.get_rules(db)
    added = [
        HarnessRule(**rule, enabled=True)
        for rule in DEFAULT_RULES
        if rule["rule_code"] not in existing
    ]
    if not added:
        return []

    db.add_all(added)
    db.add(
        HarnessConfigVersion(
            version_no=repository.get_latest_version_no(db) + 1,
            snapshot={
                rule.rule_code: {"enabled": rule.enabled, "threshold": rule.threshold}
                for rule in [*existing.values(), *added]
            },
            created_by=created_by,
            reason="초기 규칙 등록",
        )
    )
    db.commit()
    return [rule.rule_code for rule in added]


if __name__ == "__main__":
    with get_session_factory()() as session:
        print("등록:", register_default_rules(session, int(sys.argv[1])))
