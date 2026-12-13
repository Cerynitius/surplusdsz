from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OpsLog(Base):
    """What the ops assistant (运维助手) saw and did: one row per run and per action."""
    __tablename__ = "ops_log"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    # run | ticket | booking | anomaly | idle | error
    kind: Mapped[str] = mapped_column(String(16), index=True)
    # what the row is about, e.g. "ticket:<id>", "booking:<id>", "instance:<id>", "machine:<id>"
    target: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # one line for the list, in Chinese
    summary: Mapped[str] = mapped_column(String(400))
    # model reasoning, tool arguments, error text, run statistics (JSON text)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
