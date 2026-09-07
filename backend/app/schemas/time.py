from datetime import datetime, timezone
from typing import Annotated

from pydantic import PlainSerializer


def to_iso(dt: datetime) -> str:
    """Always emit an offset so browsers do not treat naive strings as local time.

    SQLite drops tzinfo; values are stored in UTC.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


ISODateTime = Annotated[datetime, PlainSerializer(to_iso, return_type=str, when_used="json")]
