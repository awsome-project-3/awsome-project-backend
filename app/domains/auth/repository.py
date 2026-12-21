"""Database access for the auth domain."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import Role, User


def get_user_by_login_id(db: Session, login_id: str) -> User | None:
    return db.scalar(select(User).where(User.login_id == login_id))


def get_active_user_with_role(db: Session, user_id: int) -> tuple[User, str] | None:
    row = db.execute(
        select(User, Role.code)
        .join(Role, User.role_id == Role.id)
        .where(User.id == user_id, User.status == "ACTIVE")
    ).one_or_none()
    if row is None:
        return None
    user, role = row
    return user, role
