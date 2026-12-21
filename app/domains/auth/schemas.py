"""API request and response schemas for the auth domain."""

from string import ascii_letters, digits, punctuation
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
)


def normalize_email(email: str) -> str:
    return email.lower()


EmailAddress = Annotated[
    EmailStr, AfterValidator(normalize_email), Field(max_length=254)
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

    email: EmailAddress
    nickname: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
    ]
    role: Literal["STUDENT", "INSTRUCTOR", "ADMIN"]
    password: NewPassword


# 공개 회원가입으로 선택 가능한 역할. ADMIN은 운영자 사전 등록만 허용
SignupRole = Literal["STUDENT", "INSTRUCTOR"]


class SignupRequest(BaseModel):
    """공개 회원가입 요청. 역할은 STUDENT·INSTRUCTOR 중 선택."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    email: EmailAddress
    nickname: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
    ]
    role: SignupRole = Field(description="STUDENT 또는 INSTRUCTOR. ADMIN 선택 불가")
    password: NewPassword


class LoginRequest(BaseModel):
    email: EmailAddress
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class CurrentAccountResponse(BaseModel):
    id: int
    email: str
    nickname: str
    role: str


class SignupResponse(CurrentAccountResponse):
    pass
