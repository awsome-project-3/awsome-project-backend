from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status


@dataclass(frozen=True)
class CurrentUser:
    id: int
    role: str


def get_current_user() -> CurrentUser:
    """임시 구현. auth 도메인의 인증 기능 연결 전까지 모든 요청 거부."""
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "로그인이 필요합니다.")


def require_student(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    if user.role != "STUDENT":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "수강생만 이용할 수 있습니다.")
    return user
