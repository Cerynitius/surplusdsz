"""On-demand container instances and the credit ledger."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

INSTANCE_STATUSES = ("running", "stopped", "error")
# who besides the owner may see an instance and log in to it
INSTANCE_VISIBILITY = ("private", "users", "members")


class Instance(Base):
    __tablename__ = "instances"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    machine_id: Mapped[UUID] = mapped_column(ForeignKey("machines.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    # {"cpus": int, "mem_gb": int, "gpu": {"count": int, "share": int}, "disk_gb": int, "image": str}
    spec: Mapped[dict[str, Any]] = mapped_column(JSON)
    workload: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="stopped")
    gpu_mode: Mapped[str] = mapped_column(String(8), default="normal")
    # allocation reported by the node while running (threads, NUMA nodes, GPU slices)
    alloc: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ports: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    password: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # stop by itself after this many idle hours (0 = never)
    idle_stop_hours: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    hourly_rate: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    total_cost: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    billed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idle_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # private: owner only; users: owner + the people in instance_shares; members: every signed-in user
    visibility: Mapped[str] = mapped_column(String(10), default="private", server_default="private")
    # one-shot scheduled shutdown (cleared when it fires or the instance is stopped)
    stop_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    machine: Mapped["Machine"] = relationship()
    user: Mapped["User"] = relationship()


class InstanceShare(Base):
    """A person an instance is shared with (visibility = "users")."""
    __tablename__ = "instance_shares"
    __table_args__ = (UniqueConstraint("instance_id", "user_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    instance_id: Mapped[UUID] = mapped_column(ForeignKey("instances.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CreditTxn(Base):
    __tablename__ = "credit_txns"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # grant (admin) | charge (instance usage) | earn (your machine was used) | adjust
    kind: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Float)
    balance_after: Mapped[float] = mapped_column(Float)
    instance_id: Mapped[UUID | None] = mapped_column(ForeignKey("instances.id"), nullable=True, index=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


IMAGE_STATUSES = ("saving", "ready", "failed")


class UserImage(Base):
    """An instance's system disk saved as an image ("my images"). It lives on the machine
    it was saved on; new instances on that machine can start from it."""

    __tablename__ = "user_images"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    machine_id: Mapped[UUID] = mapped_column(ForeignKey("machines.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    tag: Mapped[str] = mapped_column(String(120))
    base_image: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_instance_id: Mapped[UUID | None] = mapped_column(ForeignKey("instances.id"), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="saving")
    size_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    machine: Mapped["Machine"] = relationship()
