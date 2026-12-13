from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.time import ISODateTime

MachineKind = Literal["cpu", "gpu", "mixed"]


class AvailabilityWindowIn(BaseModel):
    weekday: int = Field(ge=0, le=7)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    repeat: Literal["weekly", "daily"] = "weekly"

    @model_validator(mode="after")
    def daily_weekday(self):
        if self.repeat == "daily":
            self.weekday = 7
        elif self.weekday > 6:
            raise ValueError("每周时段需指定星期")
        return self


class AvailabilityWindowPublic(AvailabilityWindowIn):
    id: UUID
    timezone: str = "Asia/Shanghai"

    model_config = {"from_attributes": True}


class MachineBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: MachineKind
    cpu_model: str = Field(min_length=1, max_length=120)
    cpu_cores: int = Field(ge=1, le=512)
    memory_gb: int = Field(ge=1, le=2048)
    gpu_model: str | None = None
    gpu_count: int | None = Field(default=None, ge=1, le=16)
    location: str | None = Field(default=None, max_length=120)
    timezone: str = "Asia/Shanghai"
    auto_approve: bool = False
    bookable: bool = True
    disk: str | None = None
    os_name: str | None = None
    notes: str | None = None
    how_to_connect: str | None = None
    specs: dict[str, Any] | None = None
    cuda_version: str | None = Field(default=None, max_length=40)
    is_vps: bool = False
    has_python: bool = False
    has_conda: bool = False
    has_cuda: bool = False

    @model_validator(mode="after")
    def kind_matches_specs(self):
        if self.kind in ("gpu", "mixed"):
            if not self.gpu_model or not self.gpu_count:
                raise ValueError("gpu/mixed 机器必须填写 GPU 型号和数量")
        return self


class MachineCreate(MachineBase):
    windows: list[AvailabilityWindowIn] = Field(default_factory=list)


class MachineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: MachineKind | None = None
    cpu_model: str | None = None
    cpu_cores: int | None = Field(default=None, ge=1, le=512)
    memory_gb: int | None = Field(default=None, ge=1, le=2048)
    gpu_model: str | None = None
    gpu_count: int | None = Field(default=None, ge=1, le=16)
    location: str | None = None
    timezone: str | None = None
    auto_approve: bool | None = None
    bookable: bool | None = None
    is_active: bool | None = None
    disk: str | None = None
    os_name: str | None = None
    notes: str | None = None
    how_to_connect: str | None = None
    specs: dict[str, Any] | None = None
    cuda_version: str | None = Field(default=None, max_length=40)
    is_vps: bool | None = None
    has_python: bool | None = None
    has_conda: bool | None = None
    has_cuda: bool | None = None


class OwnerPublic(BaseModel):
    id: UUID
    display_name: str
    bio: str | None = None
    contact_email: str | None = None
    wechat: str | None = None
    wechat_group_nick: str | None = None
    contact_other: str | None = None

    model_config = {"from_attributes": True}


class MachinePublic(BaseModel):
    id: UUID
    owner_id: UUID
    owner: OwnerPublic | None = None
    name: str
    kind: MachineKind
    cpu_model: str
    cpu_cores: int
    memory_gb: int
    gpu_model: str | None
    gpu_count: int | None
    location: str | None
    timezone: str
    auto_approve: bool
    bookable: bool = True
    is_active: bool
    admin_disabled: bool = False
    disk: str | None
    os_name: str | None
    notes: str | None
    how_to_connect: str | None
    specs: dict[str, Any] | None
    cuda_version: str | None = None
    is_vps: bool = False
    has_python: bool = False
    has_conda: bool = False
    has_cuda: bool = False
    created_at: ISODateTime
    next_gap: ISODateTime | None = None
    on_demand: bool = False
    price_cpu: float | None = None
    price_mem: float | None = None
    price_gpu: float | None = None
    node_down_since: ISODateTime | None = None
    node_error: str | None = None

    model_config = {"from_attributes": True}


class BookingOnCalendar(BaseModel):
    id: UUID
    start_at: ISODateTime
    end_at: ISODateTime
    status: str
    renter_id: UUID
    renter_name: str | None = None
    note: str | None = None
    created_at: ISODateTime | None = None
    queue_ahead: int = 0

    model_config = {"from_attributes": True}


class MachineDetail(MachinePublic):
    windows: list[AvailabilityWindowPublic] = Field(default_factory=list)
    bookings: list[BookingOnCalendar] = Field(default_factory=list)


class AvailabilityPut(BaseModel):
    windows: list[AvailabilityWindowIn]
