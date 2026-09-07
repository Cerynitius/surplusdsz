from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, field_validator

from app.schemas.machine import MachinePublic


def _as_email(value: str) -> str:
    text = value.strip().lower()
    if text.count("@") != 1 or " " in text:
        raise ValueError("邮箱格式不对")
    local, domain = text.split("@")
    if not local or not domain:
        raise ValueError("邮箱格式不对")
    return text


Email = Annotated[str, AfterValidator(_as_email)]


class RegisterRequest(BaseModel):
    invite_code: str = Field(min_length=4, max_length=64)
    email: Email
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)


class LoginRequest(BaseModel):
    email: Email
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ContactFields(BaseModel):
    bio: str | None = None
    contact_email: str | None = None
    wechat: str | None = None
    wechat_group_nick: str | None = None
    contact_other: str | None = None


class UserPublic(ContactFields):
    id: UUID
    email: Email
    display_name: str
    is_admin: bool
    notify_by_email: bool = True
    created_at: datetime

    model_config = {"from_attributes": True}


class PersonPublic(ContactFields):
    id: UUID
    display_name: str
    created_at: datetime
    machines: list[MachinePublic] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    bio: str | None = Field(default=None, max_length=500)
    contact_email: Email | None = None
    wechat: str | None = Field(default=None, max_length=80)
    wechat_group_nick: str | None = Field(default=None, max_length=80)
    contact_other: str | None = Field(default=None, max_length=500)
    notify_by_email: bool | None = None

    @field_validator(
        "bio",
        "contact_email",
        "wechat",
        "wechat_group_nick",
        "contact_other",
        mode="before",
    )
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value
