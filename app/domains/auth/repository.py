"""Database access for the auth domain."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import Role, User


def get_user_by_login_id(db: Session, login_id: str) -> User | None:
    return db.scalar(select(User).where(User.login_id == login_id))


def get_role_id(db: Session, code: str) -> int | None:
    return db.scalar(select(Role.id).where(Role.code == code))


def add_user(
    db: Session, *, role_id: int, login_id: str, display_name: str, password_hash: str
) -> User:
    user = User(
        role_id=role_id,
        login_id=login_id,
        display_name=display_name,
        password_hash=password_hash,
    )
    db.add(user)
    db.flush()
    return user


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
