from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.time import ISODateTime

BookingStatus = Literal["pending", "approved", "rejected", "cancelled", "completed"]
BookingAs = Literal["renter", "host"]
BookingRepeat = Literal["none", "daily", "weekly"]


class BookingCreate(BaseModel):
    machine_id: UUID
    start_at: datetime
    end_at: datetime
    note: str | None = Field(default=None, max_length=2000)
    repeat: BookingRepeat = "none"
    until: datetime | None = None

    @model_validator(mode="after")
    def range_ok(self):
        if self.end_at <= self.start_at:
            raise ValueError("结束时间必须晚于开始时间")
        return self


class BookingPublic(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: str | None = None
    machine_kind: str | None = None
    renter_id: UUID
    renter_name: str | None = None
    start_at: ISODateTime
    end_at: ISODateTime
    status: BookingStatus
    note: str | None
    decision_note: str | None = None
    decided_by: UUID | None
    decided_at: ISODateTime | None
    created_at: ISODateTime
    auto_approved: bool = False
    series_id: UUID | None = None
    queue_ahead: int = 0

    model_config = {"from_attributes": True}


class BookingCreateResult(BaseModel):
    bookings: list[BookingPublic]
    queued: bool = False
    ahead: int = 0


class BookingDecision(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
