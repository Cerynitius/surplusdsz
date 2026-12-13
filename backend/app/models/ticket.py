from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# who may handle a ticket: "handlers" = advanced users and admins, "admins" = admins only
TICKET_SCOPES = ("handlers", "admins")
# open -> in_progress (claimed) -> resolved | closed; resolved/closed -> open (reopen by creator)
TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")
TICKET_CATEGORIES = ("instance", "machine", "account", "request", "other")


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(16), default="other", server_default="other")
    scope: Mapped[str] = mapped_column(String(16), default="handlers", server_default="handlers", index=True)
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open", index=True)
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    assignee_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    instance_id: Mapped[UUID | None] = mapped_column(ForeignKey("instances.id"), nullable=True)
    machine_id: Mapped[UUID | None] = mapped_column(ForeignKey("machines.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    creator: Mapped["User"] = relationship(foreign_keys=[creator_id])
    assignee: Mapped["User | None"] = relationship(foreign_keys=[assignee_id])


class TicketEvent(Base):
    """The ticket's thread: replies and every state change, oldest first."""
    __tablename__ = "ticket_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(ForeignKey("tickets.id"), index=True)
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    # comment | created | claimed | resolved | closed | reopened | escalated | released
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    author: Mapped["User"] = relationship()
