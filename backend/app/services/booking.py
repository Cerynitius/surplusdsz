from datetime import datetime, timedelta, timezone
from logging import getLogger
from uuid import UUID, uuid4

from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models import APPROVED_STATUSES, Booking, Machine, User
from app.services.availability import as_local, is_within_windows
from app.services.notify import notify_owner_new_booking

logger = getLogger(__name__)
MAX_OCCURRENCES = 30


class BookingError(Exception):
    def __init__(self, detail: str, status_code: int = 422):
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)


def aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return as_local(dt)
    return dt.astimezone(timezone.utc)


def overlapping_query(
    machine_id: UUID,
    start_at: datetime,
    end_at: datetime,
    statuses: tuple[str, ...],
) -> Select[tuple[Booking]]:
    return (
        select(Booking)
        .where(Booking.machine_id == machine_id)
        .where(Booking.status.in_(statuses))
        .where(Booking.start_at < end_at)
        .where(Booking.end_at > start_at)
    )


def assert_no_approved_overlap(
    db: Session,
    machine_id: UUID,
    start_at: datetime,
    end_at: datetime,
    ignore_id: UUID | None = None,
) -> None:
    stmt = overlapping_query(machine_id, start_at, end_at, APPROVED_STATUSES)
    if ignore_id:
        stmt = stmt.where(Booking.id != ignore_id)
    clash = db.scalars(stmt.limit(1)).first()
    if clash:
        raise BookingError("该时段已被占用", status_code=409)


def pending_ahead(
    db: Session,
    machine_id: UUID,
    start_at: datetime,
    end_at: datetime,
    ignore_id: UUID | None = None,
    before: datetime | None = None,
) -> int:
    stmt = overlapping_query(machine_id, start_at, end_at, ("pending",))
    if ignore_id:
        stmt = stmt.where(Booking.id != ignore_id)
    if before is not None:
        stmt = stmt.where(Booking.created_at < before)
    return len(list(db.scalars(stmt)))


def expand_occurrences(
    start_at: datetime,
    end_at: datetime,
    repeat: str,
    until: datetime | None,
) -> list[tuple[datetime, datetime]]:
    start_at = aware(start_at)
    end_at = aware(end_at)
    duration = end_at - start_at
    slots = [(start_at, end_at)]
    if repeat not in {"daily", "weekly"}:
        return slots
    limit = aware(until) if until else start_at + timedelta(days=28 if repeat == "weekly" else 7)
    cursor = start_at
    step = timedelta(days=1 if repeat == "daily" else 7)
    while len(slots) < MAX_OCCURRENCES:
        cursor = cursor + step
        nxt_end = cursor + duration
        if cursor.date() > limit.date():
            break
        slots.append((cursor, nxt_end))
    return slots


def create_bookings(
    db: Session,
    machine: Machine,
    renter_id: UUID,
    start_at: datetime,
    end_at: datetime,
    note: str | None,
    repeat: str = "none",
    until: datetime | None = None,
) -> tuple[list[Booking], int]:
    if machine.owner_id == renter_id:
        raise BookingError("不能预约本人机器", status_code=422)
    if not machine.is_active:
        raise BookingError("这台机器已下架")
    if not machine.bookable:
        raise BookingError("这台机器不开放预约", status_code=409)

    slots = expand_occurrences(start_at, end_at, repeat, until)
    windows = list(machine.availability_windows)
    max_ahead = 0
    now = datetime.now(timezone.utc)
    for slot_start, slot_end in slots:
        if slot_end <= slot_start:
            raise BookingError("结束时间必须晚于开始时间")
        if slot_end <= now or slot_start < now - timedelta(minutes=10):
            raise BookingError("不能预约已经过去的时段")
        if not is_within_windows(slot_start, slot_end, windows):
            raise BookingError("不在可预约时段内")
        assert_no_approved_overlap(db, machine.id, slot_start, slot_end)
        max_ahead = max(max_ahead, pending_ahead(db, machine.id, slot_start, slot_end))

    series_id = uuid4() if len(slots) > 1 else None
    now = datetime.now(timezone.utc)
    created: list[Booking] = []
    for slot_start, slot_end in slots:
        ahead = pending_ahead(db, machine.id, slot_start, slot_end)
        auto = machine.auto_approve and ahead == 0
        booking = Booking(
            machine_id=machine.id,
            renter_id=renter_id,
            start_at=slot_start,
            end_at=slot_end,
            status="approved" if auto else "pending",
            note=note,
            series_id=series_id,
            decided_by=machine.owner_id if auto else None,
            decided_at=now if auto else None,
        )
        db.add(booking)
        created.append(booking)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BookingError("该时段已被占用", status_code=409)
    for booking in created:
        db.refresh(booking)

    owner = machine.owner or db.get(User, machine.owner_id)
    renter = db.get(User, renter_id)
    if owner is not None and renter is not None:
        try:
            notify_owner_new_booking(created[0], machine, renter, owner)
        except Exception:
            logger.exception("booking email hook failed")
    return created, max_ahead


def decide_booking(
    db: Session,
    booking: Booking,
    actor_id: UUID,
    approve: bool,
    is_admin: bool = False,
    note: str | None = None,
) -> Booking:
    if booking.machine.owner_id != actor_id and not is_admin:
        raise BookingError("只有这台机器的主人可以审批", status_code=403)
    if booking.status != "pending":
        raise BookingError("仅可审批待处理预约")
    if approve:
        earlier = pending_ahead(
            db,
            booking.machine_id,
            booking.start_at,
            booking.end_at,
            ignore_id=booking.id,
            before=booking.created_at,
        )
        if earlier:
            raise BookingError("存在更早提交的排队申请，请先处理", status_code=409)
        assert_no_approved_overlap(
            db, booking.machine_id, booking.start_at, booking.end_at, ignore_id=booking.id
        )
        booking.status = "approved"
    else:
        booking.status = "rejected"
    booking.decided_by = actor_id
    booking.decided_at = datetime.now(timezone.utc)
    booking.decision_note = note
    db.commit()
    db.refresh(booking)
    return booking


def cancel_booking(db: Session, booking: Booking, actor_id: UUID, is_admin: bool = False) -> Booking:
    is_owner = booking.machine.owner_id == actor_id
    is_renter = booking.renter_id == actor_id
    if not is_owner and not is_renter and not is_admin:
        raise BookingError("只有预约人或机主可以取消", status_code=403)
    if booking.status not in ("pending", "approved"):
        raise BookingError("这笔预约已经结束，不能再取消")
    booking.status = "cancelled"
    booking.decided_by = actor_id
    booking.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(booking)
    return booking


def bookings_for_user(db: Session, user_id: UUID, as_role: str) -> list[Booking]:
    stmt = select(Booking).options(
        joinedload(Booking.machine),
        joinedload(Booking.renter),
    )
    if as_role == "renter":
        stmt = stmt.where(Booking.renter_id == user_id)
    elif as_role == "host":
        stmt = stmt.join(Machine).where(Machine.owner_id == user_id)
    else:
        stmt = stmt.where(
            or_(Booking.renter_id == user_id, Booking.machine.has(owner_id=user_id))
        )
    stmt = stmt.order_by(Booking.start_at.desc())
    return list(db.scalars(stmt).unique())
