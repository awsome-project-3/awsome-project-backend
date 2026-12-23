from sqlalchemy import select

from app.domains.harness import repository
from app.domains.harness.default_rules import register_default_rules
from app.domains.harness.models import HarnessConfigVersion

ADMIN = 1


def test_registers_every_rule_the_gateway_uses(db):
    added = register_default_rules(db, ADMIN)
    assert added == [
        "PII-MASK",
        "PROMPT-INJECTION",
        "EXAM-ANSWER",
        "EXAM-SCOPE",
        "ATTACK-CONTENT",
        "SYSTEM-LEAK",
        "TOKEN-LIMIT",
        "DAILY-LIMIT",
    ]

    version = db.scalars(select(HarnessConfigVersion)).one()
    assert (version.version_no, version.created_by) == (1, ADMIN)
    assert version.snapshot["TOKEN-LIMIT"]["enabled"]
    assert version.snapshot["TOKEN-LIMIT"]["threshold"]["max_tokens"] == 8000


def test_existing_rules_are_kept(db):
    register_default_rules(db, ADMIN)
    rules = repository.get_rules(db)
    rules["TOKEN-LIMIT"].threshold = {"max_tokens": 8000}
    rules["EXAM-ANSWER"].enabled = False
    db.delete(rules["DAILY-LIMIT"])
    db.commit()

    assert register_default_rules(db, ADMIN) == ["DAILY-LIMIT"]
    rules = repository.get_rules(db)
    assert rules["TOKEN-LIMIT"].threshold == {"max_tokens": 8000}
    assert not rules["EXAM-ANSWER"].enabled
    assert repository.get_latest_version_no(db) == 2

    assert register_default_rules(db, ADMIN) == []
    assert repository.get_latest_version_no(db) == 2
