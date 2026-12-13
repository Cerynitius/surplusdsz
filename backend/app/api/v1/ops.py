"""Ops assistant (运维助手) support: one read-only snapshot of everything it watches, and its audit log.

The assistant itself (app/ops_agent) runs on the platform host from a systemd timer, as an admin
account, and acts only through the normal API endpoints (tickets, bookings, instances)."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_admin_user
from app.models import Booking, Instance, Machine, OpsLog, Ticket, TicketEvent, User, UserImage
from app.schemas.time import ISODateTime
from app.services import node_client
from app.services.availability import as_local, is_within_windows, next_gap_start
from app.services.booking import pending_ahead

router = APIRouter(prefix="/admin/ops", tags=["ops"])
OPS_BOT_EMAIL = "ops-bot@surplus.local"


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return as_local(dt).strftime("%Y-%m-%d %H:%M")


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


@router.get("/snapshot")
def snapshot(db: Session = Depends(get_db), _: User = Depends(get_admin_user)) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    users = {u.id: u for u in db.scalars(select(User)).all()}
    bot = next((u for u in users.values() if u.email == OPS_BOT_EMAIL), None)
    name = lambda uid: users[uid].display_name if uid in users else None  # noqa: E731

    machines, usage = [], {}
    for m in db.scalars(select(Machine)).all():
        row: dict[str, Any] = {
            "id": str(m.id), "name": m.name, "kind": m.kind, "active": m.is_active,
            "owner": name(m.owner_id), "owner_is_admin": bool(users.get(m.owner_id) and users[m.owner_id].is_admin),
            "ondemand": bool(m.node_url), "node_down_since": _iso(m.node_down_since), "node_error": m.node_error,
        }
        if m.node_url and m.node_token and m.is_active and not m.node_down_since:
            try:
                node = node_client.node_info(m, timeout=10)
                row["gpus"] = [{k: g.get(k) for k in ("index", "name", "memory_mib", "tenants", "free_mem_mib",
                                                     "free_sm_pct", "whole_card_free", "external_mib")} for g in node.get("gpus", [])]
                guard = node_client.call(m, "GET", "/v1/guard", timeout=10)
                row["memory"] = {k: guard.get(k) for k in ("mem_available_gb", "mem_total_gb", "floor_gb",
                                                           "psi_full_avg10", "strikes")}
                # a node speaks only for instances on its own machine
                own = {str(i) for i in db.scalars(select(Instance.id).where(Instance.machine_id == m.id))}
                for x in node_client.call(m, "GET", "/v1/metrics", timeout=10) or []:
                    if str(x.get("id")) in own:
                        usage[str(x.get("id"))] = x.get("usage")
            except node_client.NodeError as e:
                row["node_probe_error"] = e.detail
        windows = list(m.availability_windows or [])
        row["has_availability_windows"] = bool(windows)
        machines.append(row)

    instances = []
    for i in db.scalars(select(Instance).where(Instance.deleted.is_(False))).all():
        gpu = (i.spec or {}).get("gpu") or {}
        idle_since = _aware(i.idle_since)
        instances.append({
            "id": str(i.id), "name": i.name, "owner": name(i.user_id), "owner_id": str(i.user_id),
            "machine": i.machine.name if i.machine else None,
            "status": i.status, "gpu_mode": i.gpu_mode, "gpu": gpu, "image": (i.spec or {}).get("image"),
            "note": i.note, "idle_since": _iso(idle_since),
            "idle_hours": round((now - idle_since).total_seconds() / 3600, 1) if idle_since else 0,
            "idle_stop_hours": i.idle_stop_hours, "stop_at": _iso(i.stop_at),
            "last_started_at": _iso(i.last_started_at), "usage_15min": usage.get(str(i.id)),
        })

    bookings = []
    horizon = now + timedelta(days=14)
    rows = db.scalars(select(Booking).where(Booking.status.in_(("pending", "approved")),
                                            Booking.end_at >= now, Booking.start_at <= horizon)
                      .order_by(Booking.start_at)).all()
    for b in rows:
        item: dict[str, Any] = {
            "id": str(b.id), "machine": b.machine.name if b.machine else None, "machine_id": str(b.machine_id),
            "machine_owner": name(b.machine.owner_id) if b.machine else None,
            "machine_owner_is_admin": bool(b.machine and users.get(b.machine.owner_id)
                                           and users[b.machine.owner_id].is_admin),
            "renter": name(b.renter_id), "start": _iso(b.start_at), "end": _iso(b.end_at),
            "hours": round((_aware(b.end_at) - _aware(b.start_at)).total_seconds() / 3600, 1),
            "status": b.status, "note": b.note, "created": _iso(b.created_at),
        }
        if b.status == "pending" and b.machine:
            windows = list(b.machine.availability_windows or [])
            overlaps = [o for o in rows if o.status == "approved" and o.machine_id == b.machine_id
                        and o.start_at < b.end_at and b.start_at < o.end_at]
            item["inside_availability_windows"] = (is_within_windows(_aware(b.start_at), _aware(b.end_at), windows)
                                                 if windows else None)
            item["overlaps_approved"] = [f"{name(o.renter_id)} {_iso(o.start_at)}–{_iso(o.end_at)}" for o in overlaps]
            item["earlier_pending_ahead"] = pending_ahead(db, b.machine_id, b.start_at, b.end_at,
                                                          ignore_id=b.id, before=b.created_at)
            item["already_started"] = _aware(b.start_at) <= now
            busy = [(_aware(o.start_at), _aware(o.end_at)) for o in rows
                    if o.status == "approved" and o.machine_id == b.machine_id]
            gap = next_gap_start(windows, busy, from_dt=max(now, _aware(b.start_at))) if windows else None
            item["next_free_slot_start"] = _iso(gap)
        bookings.append(item)

    tickets = []
    for t in db.scalars(select(Ticket).where(Ticket.status.in_(("open", "in_progress")))
                        .order_by(Ticket.updated_at)).all():
        last = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id)
                          .order_by(TicketEvent.created_at.desc()).limit(1)).first()
        tickets.append({
            "id": str(t.id), "title": t.title, "scope": t.scope, "status": t.status, "category": t.category,
            "creator": name(t.creator_id), "creator_id": str(t.creator_id),
            "created_by_bot": bool(bot and t.creator_id == bot.id),
            "assignee": name(t.assignee_id) if t.assignee_id else None,
            "assigned_to_bot": bool(bot and t.assignee_id == bot.id),
            "created": _iso(t.created_at), "updated": _iso(t.updated_at),
            "minutes_since_update": round((now - _aware(t.updated_at)).total_seconds() / 60),
            "last_event": {"kind": last.kind, "by": name(last.author_id),
                           "by_bot": bool(bot and last.author_id == bot.id)} if last else None,
        })

    images = [{"id": str(im.id), "name": im.name, "owner": name(im.user_id), "status": im.status,
               "error": im.error, "created": _iso(im.created_at)}
              for im in db.scalars(select(UserImage).where(UserImage.deleted.is_(False),
                                                           UserImage.status != "ready")).all()]
    return {"now": _iso(now), "bot_user_id": str(bot.id) if bot else None, "machines": machines,
            "instances": instances, "bookings": bookings, "tickets": tickets, "images_not_ready": images}


class LogIn(BaseModel):
    kind: str = Field(max_length=16)
    target: str | None = Field(default=None, max_length=80)
    summary: str = Field(max_length=400)
    detail: Any = None
    ok: bool = True
    dry_run: bool = False


class LogOut(BaseModel):
    id: UUID
    created_at: ISODateTime
    kind: str
    target: str | None
    summary: str
    detail: str | None
    ok: bool
    dry_run: bool


@router.post("/log", response_model=LogOut, status_code=201)
def add_log(body: LogIn, db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    detail = body.detail if isinstance(body.detail, str) or body.detail is None \
        else json.dumps(body.detail, ensure_ascii=False, default=str)
    row = OpsLog(kind=body.kind, target=body.target, summary=body.summary[:400], detail=(detail or None),
                 ok=body.ok, dry_run=body.dry_run, created_at=datetime.now(timezone.utc))
    db.add(row)
    # keep the log bounded: the newest 5000 rows
    old = db.scalars(select(OpsLog.id).order_by(OpsLog.created_at.desc()).offset(5000)).all()
    for oid in old:
        db.delete(db.get(OpsLog, oid))
    db.commit()
    db.refresh(row)
    return row


@router.get("/log", response_model=list[LogOut])
def list_log(kind: str | None = None, limit: int = Query(200, ge=1, le=1000),
             db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    q = select(OpsLog).order_by(OpsLog.created_at.desc()).limit(limit)
    if kind:
        q = q.where(OpsLog.kind == kind)
    return db.scalars(q).all()
