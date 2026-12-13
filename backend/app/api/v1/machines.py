from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import get_current_user
from app.models import APPROVED_STATUSES, AvailabilityWindow, Booking, Machine, User
from app.schemas.machine import (
    AvailabilityPut,
    AvailabilityWindowPublic,
    BookingOnCalendar,
    MachineCreate,
    MachineDetail,
    MachinePublic,
    MachineUpdate,
)
from app.services.availability import is_within_windows, next_gap_start
from app.services.booking import BookingError, assert_no_approved_overlap, aware, pending_ahead

router = APIRouter(prefix="/machines", tags=["machines"])


def _to_public(
    machine: Machine,
    next_gap: datetime | None = None,
    include_connect: bool = False,
) -> MachinePublic:
    data = MachinePublic.model_validate(machine)
    updates: dict = {"next_gap": next_gap, "owner": machine.owner}
    if not include_connect:
        updates["how_to_connect"] = None
    return data.model_copy(update=updates)


def _validate_kind_fields(kind: str, gpu_model: str | None, gpu_count: int | None) -> None:
    if kind in ("gpu", "mixed") and (not gpu_model or not gpu_count):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="gpu/mixed 机器必须填写 GPU 型号和数量",
        )


@router.get("", response_model=list[MachinePublic])
def list_machines(
    kind: str | None = Query(default=None, pattern="^(cpu|gpu|mixed)$"),
    mine: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[MachinePublic]:
    stmt = (
        select(Machine)
        .options(
            joinedload(Machine.owner),
            selectinload(Machine.availability_windows),
            selectinload(Machine.bookings),
        )
        .order_by(Machine.created_at.desc())
    )
    if mine:
        stmt = stmt.where(Machine.owner_id == user.id)
    else:
        stmt = stmt.where(Machine.is_active.is_(True))
    if kind:
        stmt = stmt.where(Machine.kind == kind)
    machines = list(db.scalars(stmt).unique())
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=21)
    result: list[MachinePublic] = []
    for machine in machines:
        busy = [
            (aware(booking.start_at), aware(booking.end_at))
            for booking in machine.bookings
            if booking.status == "approved" and aware(booking.end_at) > now and aware(booking.start_at) < horizon
        ]
        gap = next_gap_start(list(machine.availability_windows), busy, from_dt=now)
        result.append(_to_public(machine, gap))
    return result


@router.post("", response_model=MachinePublic, status_code=status.HTTP_201_CREATED)
def create_machine(
    body: MachineCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MachinePublic:
    _validate_kind_fields(body.kind, body.gpu_model, body.gpu_count)
    payload = body.model_dump(exclude={"windows"})
    machine = Machine(owner_id=user.id, **payload)
    db.add(machine)
    db.flush()
    for window in body.windows:
        db.add(AvailabilityWindow(machine_id=machine.id, **window.model_dump()))
    db.commit()
    db.refresh(machine)
    machine.owner = user
    return _to_public(machine)


@router.get("/{machine_id}", response_model=MachineDetail)
def get_machine(
    machine_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MachineDetail:
    machine = db.scalars(
        select(Machine)
        .options(
            joinedload(Machine.owner),
            selectinload(Machine.availability_windows),
            selectinload(Machine.bookings).joinedload(Booking.renter),
        )
        .where(Machine.id == machine_id)
    ).unique().first()
    if machine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这台机器")

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=93)
    past = now - timedelta(days=31)
    raw = [
        booking
        for booking in machine.bookings
        if booking.status in ("pending", "approved", "completed")
        and aware(booking.end_at) > past
        and aware(booking.start_at) < horizon
    ]
    calendar: list[BookingOnCalendar] = []
    for booking in raw:
        ahead = 0
        if booking.status == "pending":
            ahead = sum(
                1
                for other in raw
                if other.status == "pending"
                and other.id != booking.id
                and aware(other.start_at) < aware(booking.end_at)
                and aware(other.end_at) > aware(booking.start_at)
                and aware(other.created_at or booking.created_at) < aware(booking.created_at or other.created_at)
            )
        calendar.append(
            BookingOnCalendar(
                id=booking.id,
                start_at=booking.start_at,
                end_at=booking.end_at,
                status=booking.status,
                renter_id=booking.renter_id,
                renter_name=booking.renter.display_name if booking.renter else None,
                # a booking's note is between the renter and the owner
                note=booking.note if user.id in (booking.renter_id, machine.owner_id) or user.is_admin else None,
                created_at=booking.created_at,
                queue_ahead=ahead,
            )
        )
    busy = [
        (aware(booking.start_at), aware(booking.end_at))
        for booking in machine.bookings
        if booking.status in APPROVED_STATUSES
    ]
    # how to connect: the owner, admins, and a renter only while one of their approved slots runs
    # (from 30 minutes before it starts); an old approval does not keep the door open
    soon = now + timedelta(minutes=30)
    can_see_connect = machine.owner_id == user.id or user.is_admin or any(
        booking.renter_id == user.id and booking.status == "approved"
        and aware(booking.start_at) <= soon and aware(booking.end_at) > now
        for booking in machine.bookings
    )
    public = _to_public(
        machine,
        next_gap_start(list(machine.availability_windows), busy, from_dt=now),
        include_connect=can_see_connect,
    )
    return MachineDetail(
        **public.model_dump(),
        windows=[AvailabilityWindowPublic.model_validate(w) for w in machine.availability_windows],
        bookings=calendar,
    )


@router.patch("/{machine_id}", response_model=MachinePublic)
def update_machine(
    machine_id: UUID,
    body: MachineUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MachinePublic:
    machine = db.get(Machine, machine_id)
    if machine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这台机器")
    if machine.owner_id != user.id and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只能改自己的机器")
    data = body.model_dump(exclude_unset=True)
    kind = data.get("kind", machine.kind)
    gpu_model = data.get("gpu_model", machine.gpu_model)
    gpu_count = data.get("gpu_count", machine.gpu_count)
    _validate_kind_fields(kind, gpu_model, gpu_count)
    if "is_active" in data:
        if user.is_admin:
            # an admin taking someone else's machine down locks it down; an admin putting it up unlocks
            if machine.owner_id != user.id:
                machine.admin_disabled = not data["is_active"]
            elif data["is_active"]:
                machine.admin_disabled = False
        elif data["is_active"] and machine.admin_disabled:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="这台机器被管理员下架了，要重新上架请联系管理员")
    for key, value in data.items():
        setattr(machine, key, value)
    db.commit()
    db.refresh(machine)
    return _to_public(machine)


@router.get("/{machine_id}/availability", response_model=list[AvailabilityWindowPublic])
def get_availability(
    machine_id: UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[AvailabilityWindow]:
    machine = db.get(Machine, machine_id)
    if machine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这台机器")
    return list(machine.availability_windows)


@router.put("/{machine_id}/availability", response_model=list[AvailabilityWindowPublic])
def put_availability(
    machine_id: UUID,
    body: AvailabilityPut,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AvailabilityWindow]:
    machine = db.get(Machine, machine_id)
    if machine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这台机器")
    if machine.owner_id != user.id and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只能改自己机器的窗口")
    machine.availability_windows.clear()
    db.flush()
    windows = [
        AvailabilityWindow(machine_id=machine.id, **window.model_dump())
        for window in body.windows
    ]
    db.add_all(windows)
    db.commit()
    return windows


@router.get("/{machine_id}/check")
def check_slot(
    machine_id: UUID,
    start_at: datetime,
    end_at: datetime,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    machine = db.scalars(
        select(Machine)
        .options(selectinload(Machine.availability_windows))
        .where(Machine.id == machine_id)
    ).first()
    if machine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这台机器")
    try:
        if machine.owner_id == user.id:
            raise BookingError("不能预约本人机器")
        if not machine.is_active:
            raise BookingError("这台机器已下架")
        start_at = aware(start_at)
        end_at = aware(end_at)
        if end_at <= start_at:
            raise BookingError("结束时间必须晚于开始时间")
        if not is_within_windows(start_at, end_at, list(machine.availability_windows)):
            raise BookingError("不在可预约时段内")
        assert_no_approved_overlap(db, machine.id, start_at, end_at)
    except BookingError as exc:
        return {"ok": False, "detail": exc.detail, "queued": False, "ahead": 0}
    ahead = pending_ahead(db, machine.id, start_at, end_at)
    warning = None
    if ahead:
        warning = f"该时段已有 {ahead} 条待审申请。先到先得，仅当前序申请未通过时才会考虑本次申请。"
    return {"ok": True, "detail": warning, "queued": ahead > 0, "ahead": ahead}
