from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AvailabilityWindow(Base):
    __tablename__ = "availability_windows"
    __table_args__ = (
        UniqueConstraint("machine_id", "weekday", "start_time", "end_time", name="uq_window"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    machine_id: Mapped[UUID] = mapped_column(ForeignKey("machines.id"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)  # Monday=0 … Sunday=6; 7 = daily
    start_time: Mapped[str] = mapped_column(String(5))  # HH:MM
    end_time: Mapped[str] = mapped_column(String(5))  # HH:MM; equal to start = all day
    repeat: Mapped[str] = mapped_column(String(16), default="weekly", server_default="weekly")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")

    machine: Mapped["Machine"] = relationship(back_populates="availability_windows")
