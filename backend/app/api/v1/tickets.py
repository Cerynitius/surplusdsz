"""Tickets (工单): a member asks for help; advanced users (高级用户) or admins handle it.

scope "handlers": every advanced user and every admin sees and may handle it.
scope "admins":   only admins. An advanced user can pass a ticket on to the admins (escalate).
A handler never handles a ticket they opened themselves (admins may)."""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user
from app.models import Booking, Instance, Machine, Ticket, TicketEvent, User
from app.schemas.time import ISODateTime
from app.services import notify

router = APIRouter(prefix="/tickets", tags=["tickets"])

Scope = Literal["handlers", "admins"]
Category = Literal["instance", "machine", "account", "request", "other"]
ACTIVE = ("open", "in_progress")


class TicketIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=8000)
    scope: Scope = "handlers"
    category: Category = "other"
    instance_id: UUID | None = None
    machine_id: UUID | None = None


class NoteIn(BaseModel):
    body: str | None = Field(default=None, max_length=8000)


class Person(BaseModel):
    id: UUID
    display_name: str


class TicketPublic(BaseModel):
    id: UUID
    title: str
    body: str
    category: str
    scope: str
    status: str
    creator: Person
    assignee: Person | None
    instance_id: UUID | None
    instance_name: str | None = None
    machine_id: UUID | None
    machine_name: str | None = None
    created_at: ISODateTime
    updated_at: ISODateTime
    closed_at: ISODateTime | None
    is_creator: bool = False
    can_handle: bool = False


class EventPublic(BaseModel):
    kind: str
    body: str | None
    author: Person
    created_at: ISODateTime


class TicketDetail(TicketPublic):
    events: list[EventPublic]


class Summary(BaseModel):
    todo_tickets: int
    pending_bookings: int
    mine_active: int


# ---- rules ------------------------------------------------------------------------
def can_handle(t: Ticket, u: User) -> bool:
    if u.is_admin:
        return True
    return t.scope == "handlers" and u.is_handler and t.creator_id != u.id


def can_view(t: Ticket, u: User) -> bool:
    return t.creator_id == u.id or can_handle(t, u) or (t.scope == "handlers" and u.is_handler)


def _todo_filter(u: User):
    """Active tickets this user may handle."""
    q = Ticket.status.in_(ACTIVE)
    if u.is_admin:
        return q
    if u.is_handler:
        return q & (Ticket.scope == "handlers") & (Ticket.creator_id != u.id)
    return Ticket.id.is_(None)


def _person(u: User | None) -> Person | None:
    return Person(id=u.id, display_name=u.display_name) if u else None


def _public(db: Session, t: Ticket, u: User, cls=TicketPublic, **extra):
    inst = db.get(Instance, t.instance_id) if t.instance_id else None
    mach = db.get(Machine, t.machine_id) if t.machine_id else None
    return cls(id=t.id, title=t.title, body=t.body, category=t.category, scope=t.scope, status=t.status,
               creator=_person(t.creator), assignee=_person(t.assignee), instance_id=t.instance_id,
               instance_name=inst.name if inst else None, machine_id=t.machine_id,
               machine_name=mach.name if mach else None, created_at=t.created_at, updated_at=t.updated_at,
               closed_at=t.closed_at, is_creator=t.creator_id == u.id, can_handle=can_handle(t, u), **extra)


def _load(db: Session, tid: UUID, u: User) -> Ticket:
    t = db.get(Ticket, tid)
    if t is None or not can_view(t, u):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "工单不存在")
    return t


def _event(db: Session, t: Ticket, u: User, kind: str, body: str | None = None) -> None:
    now = datetime.now(timezone.utc)
    db.add(TicketEvent(ticket_id=t.id, author_id=u.id, kind=kind, body=(body or "").strip() or None,
                       created_at=now))
    t.updated_at = now


def _detail(db: Session, t: Ticket, u: User) -> TicketDetail:
    evs = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id)
                     .order_by(TicketEvent.created_at)).all()
    return _public(db, t, u, TicketDetail, events=[
        EventPublic(kind=e.kind, body=e.body, author=_person(e.author), created_at=e.created_at) for e in evs])


# ---- mail (no-op until SMTP is configured) --------------------------------------------
KIND_TEXT = {"comment": "回复了", "claimed": "认领了", "resolved": "标记为已解决", "closed": "关闭了",
             "reopened": "重新打开了", "escalated": "转给了管理员", "released": "放回了待认领"}


def _mail(db: Session, t: Ticket, actor: User, kind: str, body: str | None) -> None:
    url = f"{get_settings().public_app_url.rstrip('/')}/tickets/{t.id}"
    if kind in ("created", "escalated"):
        who = User.is_admin.is_(True) if t.scope == "admins" else or_(User.is_admin.is_(True), User.is_handler.is_(True))
        targets = db.scalars(select(User).where(who, User.disabled.is_(False), User.id != actor.id)).all()
        subject = f"[surplusdsz] 新工单：{t.title}"
    else:
        targets = [u for u in {t.creator_id: t.creator, **({t.assignee_id: t.assignee} if t.assignee else {})}.values()
                   if u.id != actor.id]
        subject = f"[surplusdsz] {actor.display_name} {KIND_TEXT.get(kind, kind)}工单：{t.title}"
    text = f"{actor.display_name}：{body or t.body if kind == 'created' else body or ''}\n\n{url}\n"
    for u in targets:
        if u.notify_by_email:
            notify._send_async(u.email, subject, text)


def _act(db: Session, t: Ticket, u: User, kind: str, body: str | None = None) -> TicketDetail:
    _event(db, t, u, kind, body)
    db.commit()
    db.refresh(t)
    _mail(db, t, u, kind, body)
    return _detail(db, t, u)


# ---- endpoints --------------------------------------------------------------------
@router.get("/summary", response_model=Summary)
def summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    todo = len(db.scalars(select(Ticket.id).where(_todo_filter(user))).all())
    bookings = len(db.scalars(select(Booking.id).join(Machine)
                              .where(Machine.owner_id == user.id, Booking.status == "pending")).all())
    mine = len(db.scalars(select(Ticket.id).where(Ticket.creator_id == user.id, Ticket.status.in_(ACTIVE))).all())
    return Summary(todo_tickets=todo, pending_bookings=bookings, mine_active=mine)


@router.get("", response_model=list[TicketPublic])
def list_tickets(box: Literal["todo", "mine", "handled", "all"] = Query("todo"),
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if box == "todo":
        where = _todo_filter(user)
    elif box == "mine":
        where = Ticket.creator_id == user.id
    elif box == "handled":
        where = (Ticket.assignee_id == user.id) & Ticket.status.notin_(ACTIVE)
        rows = db.scalars(select(Ticket).where(where).order_by(Ticket.updated_at.desc()).limit(300)).all()
        # a handler whose role was taken away keeps no window into tickets they may no longer see
        return [_public(db, t, user) for t in rows if can_view(t, user)]
    else:
        if not user.is_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "需要管理员权限")
        where = Ticket.id.is_not(None)
    rows = db.scalars(select(Ticket).where(where).order_by(Ticket.updated_at.desc()).limit(300)).all()
    return [_public(db, t, user) for t in rows]


@router.post("", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def create_ticket(body: TicketIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if body.instance_id:
        inst = db.get(Instance, body.instance_id)
        if inst is None or inst.deleted or (inst.user_id != user.id and not user.is_admin):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "只能关联自己的实例")
    if body.machine_id and db.get(Machine, body.machine_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "机器不存在")
    now = datetime.now(timezone.utc)
    t = Ticket(title=body.title.strip(), body=body.body.strip(), scope=body.scope, category=body.category,
               creator_id=user.id, instance_id=body.instance_id, machine_id=body.machine_id,
               created_at=now, updated_at=now)
    db.add(t)
    db.flush()
    return _act(db, t, user, "created")


@router.get("/{tid}", response_model=TicketDetail)
def get_ticket(tid: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _detail(db, _load(db, tid, user), user)


@router.post("/{tid}/comments", response_model=TicketDetail)
def comment(tid: UUID, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _load(db, tid, user)
    if not (body.body or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "回复不能为空")
    return _act(db, t, user, "comment", body.body)


def _handler(t: Ticket, u: User) -> None:
    if not can_handle(t, u):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "这张工单只有管理员能处理" if t.scope == "admins" else "你没有处理这张工单的权限")
    # claimed by another advanced user: theirs until they release it (admins may still step in)
    if t.assignee_id not in (None, u.id) and not u.is_admin:
        raise HTTPException(status.HTTP_409_CONFLICT, "这张工单已经有人认领了")


def _active(t: Ticket) -> None:
    if t.status not in ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "工单已经结束；提交人可以重新打开")


@router.post("/{tid}/claim", response_model=TicketDetail)
def claim(tid: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _load(db, tid, user)
    _handler(t, user)
    _active(t)
    if t.assignee_id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "你已经认领了")
    t.assignee_id, t.status = user.id, "in_progress"
    return _act(db, t, user, "claimed")


@router.post("/{tid}/release", response_model=TicketDetail)
def release(tid: UUID, body: NoteIn = NoteIn(), db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    t = _load(db, tid, user)
    _active(t)
    if t.assignee_id != user.id and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有认领人或管理员可以放回")
    t.assignee_id, t.status = None, "open"
    return _act(db, t, user, "released", body.body)


@router.post("/{tid}/resolve", response_model=TicketDetail)
def resolve(tid: UUID, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _load(db, tid, user)
    _handler(t, user)
    _active(t)
    t.status, t.closed_at = "resolved", datetime.now(timezone.utc)
    t.assignee_id = t.assignee_id or user.id
    return _act(db, t, user, "resolved", body.body)


@router.post("/{tid}/close", response_model=TicketDetail)
def close(tid: UUID, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Handler: decline it. Creator: withdraw it."""
    t = _load(db, tid, user)
    _active(t)
    if t.creator_id != user.id:
        _handler(t, user)
        if not (body.body or "").strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "驳回要写明原因")
    t.status, t.closed_at = "closed", datetime.now(timezone.utc)
    return _act(db, t, user, "closed", body.body)


@router.post("/{tid}/reopen", response_model=TicketDetail)
def reopen(tid: UUID, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _load(db, tid, user)
    if t.creator_id != user.id and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有提交人可以重新打开")
    if t.status in ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "工单还没结束")
    t.status, t.closed_at = ("in_progress" if t.assignee_id else "open"), None
    return _act(db, t, user, "reopened", body.body)


@router.post("/{tid}/escalate", response_model=TicketDetail)
def escalate(tid: UUID, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Advanced user (or the creator) hands the ticket to the admins."""
    t = _load(db, tid, user)
    _active(t)
    if t.scope == "admins":
        raise HTTPException(status.HTTP_409_CONFLICT, "已经是管理员处理")
    if t.creator_id != user.id:
        _handler(t, user)
    t.scope, t.assignee_id, t.status = "admins", None, "open"
    return _act(db, t, user, "escalated", body.body)
