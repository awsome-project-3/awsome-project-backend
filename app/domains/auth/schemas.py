"""API request and response schemas for the auth domain."""

from string import ascii_letters, digits, punctuation
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints

LoginId = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{1,50}$")
]


def validate_password_characters(password: SecretStr) -> SecretStr:
    raw_password = password.get_secret_value()
    if not all(
        any(character in group for character in raw_password)
        for group in (ascii_letters, digits, punctuation)
    ):
        raise ValueError("비밀번호에는 영문, 숫자, 특수문자가 각각 1자 이상 필요합니다.")
    return password


NewPassword = Annotated[
    SecretStr,
    Field(
        min_length=15,
        max_length=128,
        description="영문, 숫자, ASCII 특수문자를 각각 1자 이상 포함합니다.",
    ),
    AfterValidator(validate_password_characters),
]


class AccountRegistration(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    login_id: LoginId
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    role: Literal["STUDENT", "INSTRUCTOR", "ADMIN"]
    password: NewPassword


class LoginRequest(BaseModel):
    login_id: LoginId
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class CurrentAccountResponse(BaseModel):
    id: int
    login_id: str
    display_name: str
    role: str
