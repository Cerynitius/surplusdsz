from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Machine(Base):
    __tablename__ = "machines"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16), index=True)
    cpu_model: Mapped[str] = mapped_column(String(120))
    cpu_cores: Mapped[int] = mapped_column(Integer)
    memory_gb: Mapped[int] = mapped_column(Integer)
    gpu_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gpu_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    specs: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # false: listed (specs, owner, status) but nobody can book it
    bookable: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # an admin took it off the list: only an admin can put it back
    admin_disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    disk: Mapped[str | None] = mapped_column(String(120), nullable=True)
    os_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    how_to_connect: Mapped[str | None] = mapped_column(Text, nullable=True)
    cuda_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_vps: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    has_python: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    has_conda: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    has_cuda: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # On-demand instances: the machine runs surplus-node and hands out containers.
    on_demand: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    node_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    node_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # addresses members use to reach instance ports, comma separated (LAN IP, tailnet name ...)
    connect_hosts: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # credits per hour: per CPU thread, per GB RAM, per whole GPU (slices pay pro rata)
    price_cpu: Mapped[float] = mapped_column(Float, default=0.02, server_default="0.02")
    price_mem: Mapped[float] = mapped_column(Float, default=0.005, server_default="0.005")
    price_gpu: Mapped[float] = mapped_column(Float, default=1.0, server_default="1.0")
    # set by the metering loop: when the node agent stopped answering, and why
    node_down_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    node_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    node_alerted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    owner: Mapped["User"] = relationship(back_populates="machines")
    availability_windows: Mapped[list["AvailabilityWindow"]] = relationship(
        back_populates="machine", cascade="all, delete-orphan"
    )
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="machine", cascade="all, delete-orphan"
    )
