"""Database access for the auth domain."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import Role, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def get_role_id(db: Session, code: str) -> int | None:
    return db.scalar(select(Role.id).where(Role.code == code))


def add_user(
    db: Session, *, role_id: int, email: str, nickname: str, password_hash: str
) -> User:
    user = User(
        role_id=role_id,
        email=email,
        nickname=nickname,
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
