"""Per-minute metering: sync instance state from each node, charge running time,
pay the machine owner, stop instances that ran out of credits or sat idle."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import CreditTxn, Instance, Machine, User
from app.services import node_client, pricing

log = logging.getLogger("metering")
INTERVAL_S = 60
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


def meter_machine(db: Session, machine: Machine, now: datetime) -> None:
    try:
        views = {v["id"]: v for v in node_client.call(machine, "GET", "/v1/instances", timeout=20)}
    except node_client.NodeError as e:
        log.warning("node %s unreachable: %s", machine.name, e.detail)
        return
    insts = db.scalars(select(Instance).where(Instance.machine_id == machine.id, Instance.deleted.is_(False))).all()
    for inst in insts:
        v = views.get(str(inst.id))
        if v is None:
            inst.status = "error"
            inst.note = "节点上找不到这个实例"
            continue
        was_running = inst.status == "running"
        apply_node_view(inst, v)
        start = _aware(inst.billed_until) or _aware(inst.last_started_at)
        if was_running and start:
            # charge up to now if still running, else up to the last sync (stopped in between)
            end = now
            secs = max(0.0, (end - start).total_seconds())
            # bill what the node actually handed out (no-GPU start => no GPU in alloc)
            basis = ({"cpus": len(inst.alloc["cpus"]), "mem_gb": inst.alloc["mem_gb"],
                      "gpus": inst.alloc.get("gpus", [])} if inst.alloc else inst.spec)
            rate = pricing.hourly_rate(machine, basis, inst.gpu_mode)
            inst.hourly_rate = rate
            cost = rate * secs / 3600
            if cost > 0 and inst.user_id != machine.owner_id:
                user = db.get(User, inst.user_id)
                owner = db.get(User, machine.owner_id)
                post_txn(db, user, "charge", -cost, f"{inst.name} @ {machine.name}，{rate:g} 积分/小时",
                         inst, timedelta(hours=1))
                post_txn(db, owner, "earn", cost, f"{user.display_name} 使用 {machine.name}", inst,
                         timedelta(hours=1))
                inst.total_cost = round((inst.total_cost or 0) + cost, 6)
            inst.billed_until = now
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
    user = db.get(User, inst.user_id)
    if inst.user_id != machine.owner_id and (user.credits or 0) <= 0:
        _stop(machine, inst, "积分用完，已自动关机")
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
