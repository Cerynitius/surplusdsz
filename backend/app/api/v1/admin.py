"""Admin console: every member, instance, machine and booking on the site.

Changes to single objects go through the normal endpoints, which accept an admin for
anything (instances: start/stop/spec/delete; machines: edit, availability, node config;
bookings: approve/reject/cancel). This module adds the site-wide lists and member
management that have no owner-side equivalent."""

import logging
import secrets
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.v1 import bookings as bookings_api
from app.api.v1 import images as images_api
from app.api.v1 import instances as instances_api
from app.api.v1 import machines as machines_api
from app.database import get_db
from app.deps import get_admin_user
from app.models import Booking, Instance, Machine, User, UserImage
from app.schemas.booking import BookingPublic
from app.schemas.instance import ImagePublic, InstancePublic
from app.schemas.machine import MachinePublic
from app.schemas.time import ISODateTime
from app.security import hash_password
from app.services import metering, node_client

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])


class AdminUser(BaseModel):
    id: UUID
    email: str
    display_name: str
    is_admin: bool
    is_handler: bool = False
    disabled: bool
    created_at: ISODateTime
    machines: int = 0
    instances: int = 0
    running: int = 0


class AdminUserUpdate(BaseModel):
    is_admin: bool | None = None
    is_handler: bool | None = None
    disabled: bool | None = None


def _stop_running(db: Session, user: User) -> list[str]:
    """Stop a member's running instances (when the account is disabled); names that failed."""
    failed = []
    insts = db.scalars(select(Instance).where(Instance.user_id == user.id, Instance.deleted.is_(False),
                                              Instance.status == "running")).all()
    with metering.meter_lock():
        for inst in insts:
            try:
                node_client.call(inst.machine, "POST", f"/v1/instances/{inst.id}/stop", timeout=60)
                inst.status = "stopped"
                inst.note = "账号被管理员停用，已关机"
            except node_client.NodeError as e:
                log.warning("stop %s for disabled user failed: %s", inst.id, e.detail)
                failed.append(inst.name)
    return failed


@router.get("/users", response_model=list[AdminUser])
def list_users(db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    def counts(stmt):
        return dict(db.execute(stmt).all())

    machines = counts(select(Machine.owner_id, func.count()).group_by(Machine.owner_id))
    live = Instance.deleted.is_(False)
    insts = counts(select(Instance.user_id, func.count()).where(live).group_by(Instance.user_id))
    running = counts(select(Instance.user_id, func.count())
                     .where(live, Instance.status == "running").group_by(Instance.user_id))
    users = db.scalars(select(User).order_by(User.created_at)).all()
    return [AdminUser(id=u.id, email=u.email, display_name=u.display_name, is_admin=u.is_admin,
                      is_handler=bool(u.is_handler),
                      disabled=bool(u.disabled), created_at=u.created_at, machines=machines.get(u.id, 0),
                      instances=insts.get(u.id, 0), running=running.get(u.id, 0)) for u in users]


@router.patch("/users/{user_id}", response_model=AdminUser)
def update_user(user_id: UUID, body: AdminUserUpdate, db: Session = Depends(get_db),
                admin: User = Depends(get_admin_user)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "成员不存在")
    if user.id == admin.id and (body.is_admin is False or body.disabled):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "不能撤销或停用自己的管理员账号")
    if body.is_admin is not None:
        user.is_admin = body.is_admin
    if body.is_handler is not None:
        user.is_handler = body.is_handler
    if body.disabled is not None:
        user.disabled = body.disabled
    db.commit()
    failed = _stop_running(db, user) if body.disabled else []
    db.commit()
    if failed:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            f"账号已停用，但这些实例没能关机：{'、'.join(failed)}")
    return next(u for u in list_users(db, admin) if u.id == user.id)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: UUID, db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    """A random new password, shown once; every login of the account is signed out."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "成员不存在")
    password = secrets.token_urlsafe(12)
    user.hashed_password = hash_password(password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    return {"password": password}


@router.get("/instances", response_model=list[InstancePublic])
def list_instances(db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    insts = db.scalars(select(Instance).where(Instance.deleted.is_(False))
                       .order_by(Instance.created_at.desc())).all()
    return [instances_api._public(i, None, show_password=False) for i in insts]


@router.get("/machines", response_model=list[MachinePublic])
def list_machines(db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    """All machines, also the ones their owners took off the list."""
    ms = db.scalars(select(Machine).options(joinedload(Machine.owner)).order_by(Machine.created_at)).unique().all()
    return [machines_api._to_public(m, include_connect=True) for m in ms]


@router.get("/bookings", response_model=list[BookingPublic])
def list_bookings(db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    rows = db.scalars(select(Booking).options(joinedload(Booking.machine), joinedload(Booking.renter))
                      .order_by(Booking.start_at.desc()).limit(500)).unique().all()
    return [bookings_api._to_public(db, b) for b in rows]


class AdminImage(ImagePublic):
    owner_name: str | None = None


@router.get("/images", response_model=list[AdminImage])
def list_images(db: Session = Depends(get_db), _admin: User = Depends(get_admin_user)):
    imgs = db.scalars(select(UserImage).where(UserImage.deleted.is_(False))
                      .order_by(UserImage.created_at.desc())).all()
    owners = {u.id: u.display_name for u in db.scalars(select(User)).all()}
    return [AdminImage(**images_api._public(i).model_dump(), owner_name=owners.get(i.user_id)) for i in imgs]
