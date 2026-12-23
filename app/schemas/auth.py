from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field

from app.core.security import BCRYPT_MAX_BYTES
from app.models.user import FULL_NAME_MAX_LENGTH

MIN_PASSWORD_LENGTH = 8
NO_NUL_BYTES = r"^[^\x00]*$"

# One mailbox, one account: "Ana@x.com" and "ana@x.com" are the same user.
Email = Annotated[EmailStr, AfterValidator(str.lower)]


def _must_fit_bcrypt(password: str) -> str:
    if len(password.encode()) > BCRYPT_MAX_BYTES:
        msg = f"Password must be at most {BCRYPT_MAX_BYTES} bytes"
        raise ValueError(msg)
    return password


NewPassword = Annotated[
    str, Field(min_length=MIN_PASSWORD_LENGTH), AfterValidator(_must_fit_bcrypt)
]


class LoginRequest(BaseModel):
    email: Email
    password: str


class RegisterRequest(BaseModel):
    email: Email
    password: NewPassword
    full_name: str = Field(
        default="", max_length=FULL_NAME_MAX_LENGTH, pattern=NO_NUL_BYTES
    )


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool

    model_config = {"from_attributes": True}
