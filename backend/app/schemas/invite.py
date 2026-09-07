from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class InviteCreate(BaseModel):
    expires_at: datetime | None = None
    code: str | None = Field(default=None, min_length=4, max_length=64)


class InvitePublic(BaseModel):
    id: UUID
    code: str
    created_by: UUID
    used_by: UUID | None
    expires_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}
