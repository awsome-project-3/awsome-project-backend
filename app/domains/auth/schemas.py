"""API request and response schemas for the auth domain."""

from typing import Annotated, Literal

from pydantic import BaseModel, SecretStr, StringConstraints

LoginId = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{1,50}$")
]


class LoginRequest(BaseModel):
    login_id: LoginId
    password: SecretStr


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class CurrentAccountResponse(BaseModel):
    id: int
    login_id: str
    display_name: str
    role: str
