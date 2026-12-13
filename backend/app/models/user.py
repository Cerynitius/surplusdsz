from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Float, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(80))
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wechat: Mapped[str | None] = mapped_column(String(80), nullable=True)
    wechat_group_nick: Mapped[str | None] = mapped_column(String(80), nullable=True)
    contact_other: Mapped[str | None] = mapped_column(Text, nullable=True)
    notify_by_email: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # account-level SSH public keys, one per line; added to every new instance
    ssh_pubkeys: Mapped[str | None] = mapped_column(Text, nullable=True)
    credits: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    # tokens issued before this moment are refused (set when the password changes)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # advanced user: may handle tickets addressed to handlers (admins handle every ticket)
    is_handler: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    machines: Mapped[list["Machine"]] = relationship(back_populates="owner")
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="renter", foreign_keys="Booking.renter_id"
    )
