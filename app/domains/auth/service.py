"""Business rules for the auth domain."""

from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.core.security import issue_access_token
from app.domains.auth import repository

password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("unused login fallback")


def login(db: Session, login_id: str, password: str) -> str | None:
    user = repository.get_user_by_login_id(db, login_id)
    password_hash = user.password_hash if user else _DUMMY_PASSWORD_HASH
    verified = password_hasher.verify(password, password_hash)
    if not verified or user is None or user.status != "ACTIVE":
        return None
    return issue_access_token(user.id)
