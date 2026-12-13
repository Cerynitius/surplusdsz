from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.time import ISODateTime


class GpuSpec(BaseModel):
    """count > 1: whole cards. count == 1: mem_mib = 0 is a whole card, otherwise a
    slice of mem_mib MiB and sm_pct % of the SMs (0 = in proportion to memory).
    The node fills in the final sm_pct and frac (cards' worth, used for the price)."""
    count: int = Field(0, ge=0, le=16)
    mem_mib: int = Field(0, ge=0, le=1_000_000)
    sm_pct: int = Field(0, ge=0, le=100)
    share: int = Field(0, ge=0, le=64)      # older n/4 form, still accepted
    frac: float = Field(0, ge=0, le=16)


class InstanceSpec(BaseModel):
    # below 1: a CPU quota on a shared core (0.25 / 0.5 / 0.75); memory in 0.25 GB steps from 0.5
    cpus: float = Field(ge=0.25, le=512)
    mem_gb: float = Field(ge=0.5, le=4096)
    gpu: GpuSpec = GpuSpec()

    @field_validator("cpus")
    @classmethod
    def _cpus_step(cls, v: float) -> int | float:
        if v < 1 and not (v / 0.25).is_integer():
            raise ValueError("不到 1 个的 CPU 只能是 0.25、0.5、0.75")
        if v > 1 and not float(v).is_integer():
            raise ValueError("1 个以上的 CPU 要是整数")
        return int(v) if float(v).is_integer() else v

    @field_validator("mem_gb")
    @classmethod
    def _mem_step(cls, v: float) -> int | float:
        if not (v / 0.25).is_integer():
            raise ValueError("内存按 0.25 GB 递增")
        return int(v) if float(v).is_integer() else v
    disk_gb: int = Field(50, ge=1, le=10000)
    # a base image on the node (surplus/...) or one of your saved images (surplus-user/...);
    # empty = node default. create checks you may use it.
    image: str | None = Field(default=None, pattern=r"^surplus(-user)?/[a-z0-9._-]+:[A-Za-z0-9._-]+$")


class InstanceCreate(BaseModel):
    machine_id: UUID
    name: str = Field(min_length=1, max_length=60)
    spec: InstanceSpec
    workload: str | None = Field(None, max_length=40)
    ssh_pubkey: str | None = Field(None, max_length=4000)
    idle_stop_hours: float = Field(0, ge=0, le=720)
    start: bool = True


class InstanceStart(BaseModel):
    gpu_mode: str = Field("normal", pattern="^(normal|none)$")


class InstanceSettings(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    idle_stop_hours: float | None = Field(None, ge=0, le=720)


class InstancePublic(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: str | None = None
    node_down_since: ISODateTime | None = None
    node_error: str | None = None
    jupyter: bool | None = None
    user_id: UUID
    name: str
    spec: dict[str, Any]
    workload: str | None
    status: str
    gpu_mode: str
    alloc: dict[str, Any] | None
    ports: dict[str, Any] | None
    password: str | None = None
    note: str | None
    idle_stop_hours: float
    hourly_rate: float
    total_cost: float
    last_started_at: ISODateTime | None
    created_at: ISODateTime
    connect_hosts: list[str] = []
    usage: dict[str, Any] | None = None
    data_disk: dict[str, Any] | None = None
    visibility: str = "private"
    access: str = "owner"           # owner | shared (someone else's instance shared with you)
    owner_name: str | None = None
    stop_at: ISODateTime | None = None
    balloon: dict[str, Any] | None = None    # CPU threads borrowed / lent right now

    model_config = {"from_attributes": True}


class StopAtIn(BaseModel):
    """Shut down at this time (null cancels). At most 30 days ahead."""
    stop_at: datetime | None = None


class ImageSaveIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    note: str | None = Field(None, max_length=500)


class ImagePublic(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: str | None = None
    name: str
    note: str | None
    tag: str
    base_image: str | None
    source_instance_id: UUID | None
    source_name: str | None
    status: str
    size_gb: float | None
    error: str | None
    created_at: ISODateTime

    model_config = {"from_attributes": True}


class SharingIn(BaseModel):
    visibility: str = Field(pattern="^(private|users|members)$")
    emails: list[str] = Field(default_factory=list, max_length=50)


class SharedUser(BaseModel):
    id: UUID
    email: str
    display_name: str


class SharingPublic(BaseModel):
    visibility: str
    users: list[SharedUser]


class RecommendIn(BaseModel):
    machine_id: UUID
    workload: str
    params: dict[str, Any] = {}


class NodeConfig(BaseModel):
    on_demand: bool
    node_url: str | None = Field(None, max_length=255)
    node_token: str | None = Field(None, max_length=255)
    connect_hosts: str | None = Field(None, max_length=255)
    price_cpu: float = Field(0.02, ge=0, le=100)
    price_mem: float = Field(0.005, ge=0, le=100)
    price_gpu: float = Field(1.0, ge=0, le=1000)


class NodeConfigPublic(BaseModel):
    on_demand: bool
    node_url: str | None
    has_token: bool
    connect_hosts: str | None
    price_cpu: float
    price_mem: float
    price_gpu: float


class CreditGrant(BaseModel):
    email: str
    amount: float = Field(ge=-100000, le=100000)
    detail: str | None = Field(None, max_length=200)


class CreditTxnPublic(BaseModel):
    id: UUID
    kind: str
    amount: float
    balance_after: float
    instance_id: UUID | None
    detail: str | None
    created_at: ISODateTime

    model_config = {"from_attributes": True}


class CreditSummary(BaseModel):
    balance: float
    txns: list[CreditTxnPublic]
    spend_rate: float          # credits/hour of my running instances
    earn_rate: float           # credits/hour others pay for my machines right now
    as_of: datetime
