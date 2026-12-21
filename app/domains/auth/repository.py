"""Database access for the auth domain."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User


def get_user_by_login_id(db: Session, login_id: str) -> User | None:
    return db.scalar(select(User).where(User.login_id == login_id))
