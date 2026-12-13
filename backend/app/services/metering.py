"""Per-minute sync: instance state from each node, node reachability, scheduled and
idle auto-stop. (Credits were removed 2026-12: nothing is charged.)"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import CreditTxn, Instance, Machine, User
from app.services import node_client, notify

log = logging.getLogger("metering")
INTERVAL_S = 60
NODE_ALERT_AFTER = timedelta(minutes=5)   # mail the machine owner once a node is down this long
IDLE_CPU_PCT = 5.0       # whole instance below 5% of one thread
IDLE_GPU_SM_PCT = 1.0


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def post_txn(db: Session, user: User, kind: str, amount: float, detail: str,
             instance: Instance | None = None, merge_window: timedelta | None = None) -> None:
    """Change a balance and record it. Small periodic charges fold into the last
    row of the same kind for the same instance inside `merge_window` (one row per hour)."""
    user.credits = round((user.credits or 0.0) + amount, 6)
    if merge_window and instance is not None:
        last = db.scalars(
            select(CreditTxn).where(CreditTxn.user_id == user.id, CreditTxn.instance_id == instance.id,
                                    CreditTxn.kind == kind)
            .order_by(CreditTxn.created_at.desc()).limit(1)
        ).first()
        if last and _aware(last.created_at) > datetime.now(timezone.utc) - merge_window:
            last.amount = round(last.amount + amount, 6)
            last.balance_after = user.credits
            last.detail = detail
            return
    db.add(CreditTxn(user_id=user.id, kind=kind, amount=round(amount, 6), balance_after=user.credits,
                     instance_id=instance.id if instance else None, detail=detail,
                     created_at=datetime.now(timezone.utc)))


def apply_node_view(inst: Instance, view: dict) -> None:
    # a node only speaks for the instance it was asked about
    if not isinstance(view, dict) or str(view.get("id")) != str(inst.id):
        return
    inst.status = "running" if view.get("running") else "stopped"
    inst.gpu_mode = view.get("gpu_mode") or inst.gpu_mode
    inst.alloc = view.get("alloc")
    inst.ports = view.get("ports") or inst.ports
    if view.get("note"):
        inst.note = view["note"]


def _node_down(db: Session, machine: Machine, now: datetime, detail: str) -> None:
    machine.node_error = detail[:300]
    if machine.node_down_since is None:
        machine.node_down_since = now
    elif not machine.node_alerted and now - _aware(machine.node_down_since) >= NODE_ALERT_AFTER:
        machine.node_alerted = True
        notify.node_status_changed(machine, db.get(User, machine.owner_id), down=True)


def _node_up(db: Session, machine: Machine, now: datetime) -> None:
    if machine.node_down_since is None:
        return
    if machine.node_alerted:
        notify.node_status_changed(machine, db.get(User, machine.owner_id), down=False)
    machine.node_down_since = None
    machine.node_error = None
    machine.node_alerted = False


def meter_machine(db: Session, machine: Machine, now: datetime) -> None:
    try:
        views = {v["id"]: v for v in node_client.call(machine, "GET", "/v1/instances", timeout=20)}
    except node_client.NodeError as e:
        log.warning("node %s unreachable: %s", machine.name, e.detail)
        _node_down(db, machine, now, e.detail)
        return
    _node_up(db, machine, now)
    insts = db.scalars(select(Instance).where(Instance.machine_id == machine.id, Instance.deleted.is_(False))).all()
    for inst in insts:
        v = views.get(str(inst.id))
        if v is None:
            inst.status = "error"
            inst.note = "节点上找不到这个实例"
            continue
        was_running = inst.status == "running"
        apply_node_view(inst, v)
        if inst.status == "running" and not was_running:
            inst.last_started_at = now
            inst.billed_until = now
        if inst.status == "running":
            _check_limits(db, machine, inst, v, now)
        else:
            inst.idle_since = None
            inst.stop_at = None


def _check_limits(db: Session, machine: Machine, inst: Instance, view: dict, now: datetime) -> None:
    if inst.stop_at and _aware(inst.stop_at) <= now:
        at = _aware(inst.stop_at).astimezone().strftime("%m-%d %H:%M")
        inst.stop_at = None
        _stop(machine, inst, f"已按定时关机（{at}）")
        return
    usage = view.get("usage") or {}
    busy = (usage.get("cpu_pct", {}).get("now", 100) > IDLE_CPU_PCT
            or usage.get("gpu_sm_pct", {}).get("now", 100) > IDLE_GPU_SM_PCT)
    if busy or not usage:
        inst.idle_since = None
        return
    inst.idle_since = _aware(inst.idle_since) or now
    if inst.idle_stop_hours and now - inst.idle_since >= timedelta(hours=inst.idle_stop_hours):
        _stop(machine, inst, f"空闲超过 {inst.idle_stop_hours:g} 小时，已自动关机")


def _stop(machine: Machine, inst: Instance, note: str) -> None:
    try:
        node_client.call(machine, "POST", f"/v1/instances/{inst.id}/stop", timeout=60)
        inst.status = "stopped"
        inst.note = note
        inst.idle_since = None
    except node_client.NodeError as e:
        log.warning("auto-stop %s failed: %s", inst.id, e.detail)


def meter_once() -> None:
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        for m in db.scalars(select(Machine).where(Machine.on_demand.is_(True))).all():
            meter_machine(db, m, now)
            db.commit()
    except Exception:
        db.rollback()
        log.exception("metering failed")
    finally:
        db.close()


_lock = threading.Lock()


def meter_lock() -> threading.Lock:
    """Held by metering and by API calls that start/stop, so charges never double count."""
    return _lock


def start_background() -> threading.Event:
    stop = threading.Event()

    def loop():
        while not stop.wait(INTERVAL_S):
            with _lock:
                meter_once()

    threading.Thread(target=loop, daemon=True, name="metering").start()
    return stop
