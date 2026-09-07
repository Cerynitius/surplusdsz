from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.models import AvailabilityWindow

SHANGHAI = ZoneInfo("Asia/Shanghai")
WEEK_MINUTES = 7 * 24 * 60


def site_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def as_local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SHANGHAI)
    return dt.astimezone(site_tz())


def parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _minutes_of_week(weekday: int, hhmm: str) -> int:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return weekday * 24 * 60 + hour * 60 + minute


def window_to_ranges(window: AvailabilityWindow) -> list[tuple[int, int]]:
    """Return half-open [start, end) ranges in minutes from Monday 00:00.

    start == end means all day. start > end means the window wraps past midnight.
    Daily windows are expanded across all seven weekdays.
    """
    weekdays = range(7) if getattr(window, "repeat", "weekly") == "daily" or window.weekday >= 7 else [window.weekday]
    ranges: list[tuple[int, int]] = []
    for weekday in weekdays:
        start = _minutes_of_week(int(weekday), window.start_time)
        end = _minutes_of_week(int(weekday), window.end_time)
        if window.start_time == window.end_time:
            end = start + 24 * 60
        elif end <= start:
            end += 24 * 60
        if end <= WEEK_MINUTES:
            ranges.append((start, end))
        else:
            ranges.append((start, WEEK_MINUTES))
            ranges.append((0, end - WEEK_MINUTES))
    return ranges


def _dt_to_week_minute(dt: datetime) -> tuple[int, datetime]:
    local = as_local(dt)
    week_start = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    minutes = int((local - week_start).total_seconds() // 60)
    return minutes, week_start


def booking_to_ranges(start_at: datetime, end_at: datetime) -> list[tuple[datetime, int, int]]:
    """Split a booking into per-week (week_start, start_min, end_min) pieces."""
    start_at = as_local(start_at)
    end_at = as_local(end_at)
    pieces: list[tuple[datetime, int, int]] = []
    cursor = start_at
    while cursor < end_at:
        minutes, week_start = _dt_to_week_minute(cursor)
        week_end = week_start + timedelta(days=7)
        chunk_end = min(end_at, week_end)
        end_minutes = minutes + int((chunk_end - cursor).total_seconds() // 60)
        pieces.append((week_start, minutes, end_minutes))
        cursor = chunk_end
    return pieces


def is_within_windows(
    start_at: datetime,
    end_at: datetime,
    windows: list[AvailabilityWindow],
) -> bool:
    if not windows:
        return False
    allowed: list[tuple[int, int]] = []
    for window in windows:
        allowed.extend(window_to_ranges(window))

    for _week_start, start_min, end_min in booking_to_ranges(start_at, end_at):
        covered = start_min
        while covered < end_min:
            matching = [
                rng for rng in allowed if rng[0] <= covered < rng[1]
            ]
            if not matching:
                return False
            covered = max(rng[1] for rng in matching)
    return True


def next_gap_start(
    windows: list[AvailabilityWindow],
    busy: list[tuple[datetime, datetime]],
    from_dt: datetime | None = None,
    horizon_days: int = 14,
) -> datetime | None:
    """Find the next moment a 1-hour slot could start inside a window."""
    if not windows:
        return None
    now = as_local(from_dt or datetime.now(tz=site_tz()))
    # Scan in 30-minute steps; good enough for the catalog card.
    step = timedelta(minutes=30)
    cursor = now.replace(second=0, microsecond=0)
    minute = cursor.minute
    if minute % 30:
        cursor += timedelta(minutes=(30 - minute % 30))
    limit = now + timedelta(days=horizon_days)
    slot = timedelta(hours=1)
    while cursor + slot <= limit:
        end = cursor + slot
        if is_within_windows(cursor, end, windows) and not any(
            b_start < end and b_end > cursor for b_start, b_end in busy
        ):
            return cursor
        cursor += step
    return None
