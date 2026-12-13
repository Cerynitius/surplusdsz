from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import get_current_user
from app.models import Booking, Machine, User
from app.schemas.booking import BookingAs, BookingCreate, BookingCreateResult, BookingDecision, BookingPublic
from app.services.booking import (
    BookingError,
    bookings_for_user,
    cancel_booking,
    create_bookings,
    decide_booking,
    pending_ahead,
)

router = APIRouter(prefix="/bookings", tags=["bookings"])


def _raise(exc: BookingError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


def _to_public(db: Session, booking: Booking, auto_approved: bool = False) -> BookingPublic:
    ahead = 0
    if booking.status == "pending":
        ahead = pending_ahead(
            db,
            booking.machine_id,
            booking.start_at,
            booking.end_at,
            ignore_id=booking.id,
            before=booking.created_at,
        )
    return BookingPublic(
        id=booking.id,
        machine_id=booking.machine_id,
        machine_name=booking.machine.name if booking.machine else None,
        machine_kind=booking.machine.kind if booking.machine else None,
        renter_id=booking.renter_id,
        renter_name=booking.renter.display_name if booking.renter else None,
        start_at=booking.start_at,
        end_at=booking.end_at,
        status=booking.status,  # type: ignore[arg-type]
        note=booking.note,
        decision_note=booking.decision_note,
        decided_by=booking.decided_by,
        decided_at=booking.decided_at,
        created_at=booking.created_at,
        auto_approved=auto_approved,
        series_id=booking.series_id,
        queue_ahead=ahead,
    )


def _load(db: Session, booking_id: UUID) -> Booking:
    booking = db.scalars(
        select(Booking)
        .options(joinedload(Booking.machine), joinedload(Booking.renter))
        .where(Booking.id == booking_id)
    ).unique().first()
    if booking is None:
        raise HTTPException(status_code=404, detail="找不到这笔预约")
    return booking


@router.get("", response_model=list[BookingPublic])
def list_bookings(
    as_role: BookingAs = Query(default="renter", alias="as"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BookingPublic]:
    return [_to_public(db, item) for item in bookings_for_user(db, user.id, as_role)]


@router.post("", response_model=BookingCreateResult, status_code=201)
def submit_booking(
    body: BookingCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingCreateResult:
    machine = db.scalars(
        select(Machine)
        .options(joinedload(Machine.availability_windows), joinedload(Machine.owner))
        .where(Machine.id == body.machine_id)
    ).unique().first()
    if machine is None:
        raise HTTPException(status_code=404, detail="找不到这台机器")
    try:
        created, ahead = create_bookings(
            db,
            machine=machine,
            renter_id=user.id,
            start_at=body.start_at,
            end_at=body.end_at,
            note=body.note,
            repeat=body.repeat,
            until=body.until,
        )
    except BookingError as exc:
        _raise(exc)
    items = [_to_public(db, _load(db, item.id), auto_approved=item.status == "approved") for item in created]
    return BookingCreateResult(bookings=items, queued=ahead > 0, ahead=ahead)


@router.post("/{booking_id}/approve", response_model=BookingPublic)
def approve_booking(
    booking_id: UUID,
    body: BookingDecision | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingPublic:
    booking = _load(db, booking_id)
    try:
        decide_booking(db, booking, user.id, approve=True, is_admin=user.is_admin,
                       note=(body.note or "").strip() or None if body else None)
    except BookingError as exc:
        _raise(exc)
    return _to_public(db, _load(db, booking_id))


@router.post("/{booking_id}/reject", response_model=BookingPublic)
def reject_booking(
    booking_id: UUID,
    body: BookingDecision | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingPublic:
    booking = _load(db, booking_id)
    try:
        decide_booking(db, booking, user.id, approve=False, is_admin=user.is_admin,
                       note=(body.note or "").strip() or None if body else None)
    except BookingError as exc:
        _raise(exc)
    return _to_public(db, _load(db, booking_id))


@router.post("/{booking_id}/cancel", response_model=BookingPublic)
def cancel(
    booking_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingPublic:
    booking = _load(db, booking_id)
    try:
        cancel_booking(db, booking, user.id, is_admin=user.is_admin)
    except BookingError as exc:
        _raise(exc)
    return _to_public(db, _load(db, booking_id))
