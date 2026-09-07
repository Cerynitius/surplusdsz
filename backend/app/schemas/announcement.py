from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AnnouncementPublic(BaseModel):
    id: UUID
    title: str
    body: str
    pinned: bool
    author_id: UUID
    created_at: datetime

    model_config = {"from_attributes": True}


class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False


class AnnouncementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    pinned: bool | None = None
