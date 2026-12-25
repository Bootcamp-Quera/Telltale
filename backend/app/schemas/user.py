from pydantic import Field

from app.models.enums import UserRole
from app.schemas.base import RequestModel, ResponseModel


class LoginRequest(RequestModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(ResponseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(ResponseModel):
    id: int
    username: str
    display_name: str
    role: UserRole


class UserSummary(ResponseModel):
    """The part of a user that other people may see."""

    id: int
    display_name: str
