from datetime import datetime
from typing import Annotated
from uuid import UUID

import re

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


class EncryptedPassword(BaseModel):
    """See app.login_crypto: RSA-OAEP-wrapped AES-GCM key + encrypted payload, base64."""
    kid: str = Field(max_length=64)
    k: str = Field(max_length=2048)
    iv: str = Field(max_length=64)
    d: str = Field(max_length=4096)


class RegisterRequest(BaseModel):
    invite_code: str = Field(min_length=4, max_length=64)
    email: Email
    # plaintext only when the server allows it (REQUIRE_ENCRYPTED_PASSWORD=false); else `enc`
    password: str | None = Field(default=None, min_length=8, max_length=128)
    enc: EncryptedPassword | None = None
    display_name: str = Field(min_length=1, max_length=80)


class LoginRequest(BaseModel):
    email: Email
    password: str | None = Field(default=None, max_length=128)
    enc: EncryptedPassword | None = None


class PasswordChange(BaseModel):
    old_password: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, max_length=128)
    old_enc: EncryptedPassword | None = None
    new_enc: EncryptedPassword | None = None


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
    is_handler: bool = False
    notify_by_email: bool = True
    ssh_pubkeys: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class PersonPublic(ContactFields):
    id: UUID
    display_name: str
    created_at: datetime
    machines: list[MachinePublic] = Field(default_factory=list)

    model_config = {"from_attributes": True}


SSH_KEY_RE = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ssh-dss|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|"
    r"sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]{40,}( [\x20-\x7e]{0,200})?$")


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    bio: str | None = Field(default=None, max_length=500)
    contact_email: Email | None = None
    wechat: str | None = Field(default=None, max_length=80)
    wechat_group_nick: str | None = Field(default=None, max_length=80)
    contact_other: str | None = Field(default=None, max_length=500)
    notify_by_email: bool | None = None
    ssh_pubkeys: str | None = Field(default=None, max_length=8000)

    @field_validator(
        "bio",
        "contact_email",
        "wechat",
        "wechat_group_nick",
        "contact_other",
        "ssh_pubkeys",
        mode="before",
    )
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("ssh_pubkeys")
    @classmethod
    def check_keys(cls, value: str | None) -> str | None:
        """One OpenSSH public key per line; they end up in authorized_keys of new instances."""
        if value is None:
            return None
        keys = []
        for line in value.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if not SSH_KEY_RE.match(line):
                raise ValueError(f"这一行不是 SSH 公钥：{line[:40]}…（要以 ssh-ed25519 / ssh-rsa / ecdsa-sha2-… 开头）")
            keys.append(line)
        if len(keys) > 20:
            raise ValueError("最多 20 个公钥")
        return "\n".join(keys) or None
