from datetime import datetime

from pydantic import BaseModel, Field


class UserOut(BaseModel):
    id: int
    username: str
    bio: str = ""


class AuthStatus(BaseModel):
    authenticated: bool
    user: UserOut | None = None


class UpdateBioIn(BaseModel):
    bio: str = Field(..., max_length=280)


class DeleteAccountIn(BaseModel):
    confirm_username: str = Field(..., min_length=1, max_length=64)


class ApiTokenCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    scopes: list[str] = Field(..., min_length=1, max_length=3)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class ApiTokenOut(BaseModel):
    id: int
    name: str
    token_prefix: str
    scopes: list[str] = []
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class ApiTokenCreatedOut(ApiTokenOut):
    token: str
