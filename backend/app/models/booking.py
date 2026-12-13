from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

BOOKING_STATUSES = ("pending", "approved", "rejected", "cancelled", "completed")
ACTIVE_STATUSES = ("pending", "approved")
APPROVED_STATUSES = ("approved",)


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    machine_id: Mapped[UUID] = mapped_column(ForeignKey("machines.id"), index=True)
    renter_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # why it was approved / rejected (shown to the renter)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    series_id: Mapped[UUID | None] = mapped_column(index=True, nullable=True)
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    machine: Mapped["Machine"] = relationship(back_populates="bookings")
    renter: Mapped["User"] = relationship(foreign_keys=[renter_id], back_populates="bookings")
    decider: Mapped["User | None"] = relationship(foreign_keys=[decided_by])
