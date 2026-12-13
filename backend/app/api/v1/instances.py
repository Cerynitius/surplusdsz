"""On-demand instances, recommendations and node config."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ratelimit
from app.database import get_db
from app.deps import get_current_user
from app.models import Instance, InstanceShare, Machine, User
from app.schemas.instance import (
    SharingIn,
    SharingPublic,
    InstanceCreate,
    InstancePublic,
    InstanceSettings,
    InstanceSpec,
    InstanceStart,
    NodeConfig,
    StopAtIn,
    NodeConfigPublic,
    RecommendIn,
)
from app.api.v1 import images as image_api
from app.services import metering, node_client, pricing, recommend

router = APIRouter(tags=["instances"])



def _node_error(e: node_client.NodeError) -> HTTPException:
    return HTTPException(status_code=e.status, detail=e.detail)


def _machine(db: Session, machine_id: UUID, need_on_demand: bool = True) -> Machine:
    m = db.get(Machine, machine_id)
    if m is None or not m.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "机器不存在")
    if need_on_demand and not m.on_demand:
        raise HTTPException(status.HTTP_409_CONFLICT, "这台机器没有开按量实例")
    return m


def _mine(db: Session, iid: UUID, user: User) -> Instance:
    """Owner (or admin) only: everything that changes the instance or spends credits."""
    inst = db.get(Instance, iid)
    if inst is None or inst.deleted or (inst.user_id != user.id and not user.is_admin):
        if inst is not None and not inst.deleted and _shared_with(db, inst, user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "这是别人共享给你的实例，只能连接，不能操作")
        raise HTTPException(status.HTTP_404_NOT_FOUND, "实例不存在")
    return inst


def _shared_with(db: Session, inst: Instance, user: User) -> bool:
    if inst.user_id == user.id:
        return False
    if inst.visibility == "members":
        return True
    if inst.visibility == "users":
        return db.scalars(select(InstanceShare).where(InstanceShare.instance_id == inst.id,
                                                      InstanceShare.user_id == user.id)).first() is not None
    return False


def _visible(db: Session, iid: UUID, user: User) -> tuple[Instance, str]:
    """(instance, "owner" | "shared") for anyone allowed to see and log in to it."""
    inst = db.get(Instance, iid)
    if inst is None or inst.deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "实例不存在")
    if inst.user_id == user.id or user.is_admin:
        return inst, "owner"
    if _shared_with(db, inst, user):
        return inst, "shared"
    raise HTTPException(status.HTTP_404_NOT_FOUND, "实例不存在")


def _sharing(db: Session, inst: Instance) -> dict:
    users = db.scalars(select(User).join(InstanceShare, InstanceShare.user_id == User.id)
                       .where(InstanceShare.instance_id == inst.id).order_by(User.email)).all()
    return {"visibility": inst.visibility,
            "users": [{"id": u.id, "email": u.email, "display_name": u.display_name} for u in users]}


def _public(inst: Instance, view: dict | None = None, show_password: bool = True,
            access: str = "owner") -> InstancePublic:
    p = InstancePublic.model_validate(inst)
    hosts = [h.strip() for h in (inst.machine.connect_hosts or "").split(",") if h.strip()]
    upd = {"machine_name": inst.machine.name, "connect_hosts": hosts,
           "node_down_since": inst.machine.node_down_since, "node_error": inst.machine.node_error,
           "owner_name": inst.user.display_name if inst.user else None, "access": access}
    if view:
        upd["usage"] = view.get("usage")
        upd["data_disk"] = view.get("data_disk")
        upd["balloon"] = view.get("balloon")
        upd["jupyter"] = view.get("jupyter")
    if not show_password:
        upd["password"] = None
    return p.model_copy(update=upd)


# ---- machine-level ----------------------------------------------------------
@router.get("/machines/{machine_id}/ondemand")
def ondemand_info(machine_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = _machine(db, machine_id)
    try:
        node = node_client.node_info(m, timeout=15)
    except node_client.NodeError as e:
        raise _node_error(e)
    return {
        "node": node,
        "workloads": {k: v["label"] for k, v in recommend.WORKLOADS.items()},
        "is_owner": m.owner_id == user.id,
    }


@router.get("/machines/{machine_id}/node", response_model=NodeConfigPublic)
def get_node_config(machine_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = _machine(db, machine_id, need_on_demand=False)
    if m.owner_id != user.id and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有机主能看")
    return NodeConfigPublic(on_demand=m.on_demand, node_url=m.node_url, has_token=bool(m.node_token),
                            connect_hosts=m.connect_hosts, price_cpu=m.price_cpu, price_mem=m.price_mem,
                            price_gpu=m.price_gpu)


@router.put("/machines/{machine_id}/node", response_model=NodeConfigPublic)
def put_node_config(machine_id: UUID, body: NodeConfig, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    m = _machine(db, machine_id, need_on_demand=False)
    # the platform calls the node address with the node token from inside its own network:
    # only admins may point it anywhere (a member could otherwise probe internal services)
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "节点配置只有管理员能改；要接入按量实例请提交工单")
    m.on_demand = body.on_demand
    url = None
    if body.node_url:
        try:
            url = node_client.normalize_node_url(body.node_url)
        except ValueError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    if url != m.node_url and not body.node_token:
        m.node_token = None              # never send the old token to a new address
    m.node_url = url
    if body.node_token:                  # write-only; empty keeps the old one (same address only)
        m.node_token = body.node_token
    m.connect_hosts = body.connect_hosts
    m.price_cpu, m.price_mem, m.price_gpu = body.price_cpu, body.price_mem, body.price_gpu
    if m.on_demand:
        try:
            node_client.node_info(m, timeout=15)
        except node_client.NodeError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"节点程序验证失败：{e.detail}")
    db.commit()
    return get_node_config(machine_id, db, user)


@router.post("/recommend")
def recommend_spec(body: RecommendIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = _machine(db, body.machine_id)
    try:
        node = node_client.node_info(m, timeout=15)
        rec = recommend.recommend(body.workload, body.params, node, m.gpu_model or "")
    except node_client.NodeError as e:
        raise _node_error(e)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return rec


# ---- instances --------------------------------------------------------------
@router.get("/instances", response_model=list[InstancePublic])
def list_instances(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    insts = db.scalars(select(Instance).where(Instance.user_id == user.id, Instance.deleted.is_(False))
                       .order_by(Instance.created_at.desc())).all()
    shared_ids = select(InstanceShare.instance_id).where(InstanceShare.user_id == user.id)
    shared = db.scalars(select(Instance).where(
        Instance.deleted.is_(False), Instance.user_id != user.id,
        (Instance.visibility == "members") | ((Instance.visibility == "users") & Instance.id.in_(shared_ids)),
    ).order_by(Instance.created_at.desc())).all()
    own_ids = {i.id for i in insts}
    insts = list(insts) + list(shared)
    views: dict[str, dict] = {}
    for m in {i.machine for i in insts}:
        # a node only speaks for instances that live on its own machine
        mine = {str(i.id) for i in insts if i.machine_id == m.id}
        try:
            got = node_client.call(m, "GET", "/v1/instances", timeout=10)
        except node_client.NodeError:
            continue
        if not isinstance(got, list):
            continue
        for v in got:
            if isinstance(v, dict) and str(v.get("id")) in mine:
                views[str(v["id"])] = v
    out = []
    for i in insts:
        v = views.get(str(i.id))
        if v:
            metering.apply_node_view(i, v)
        out.append(_public(i, v, access="owner" if i.id in own_ids else "shared"))
    db.commit()
    return out


@router.get("/instances/{iid}")
def get_instance(iid: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    inst, access = _visible(db, iid, user)
    view, events, node = None, [], None
    try:
        view = node_client.call(inst.machine, "GET", f"/v1/instances/{iid}", timeout=10)
        events = node_client.call(inst.machine, "GET", f"/v1/instances/{iid}/events", timeout=10)
        node = node_client.node_info(inst.machine, timeout=10)
        metering.apply_node_view(inst, view)
        db.commit()
    except node_client.NodeError:
        pass
    suggestions = (recommend.rightsize(inst.spec, (view or {}).get("usage"), node or {})
                   if view and access == "owner" else [])
    return {
        "instance": _public(inst, view, access=access),
        "events": events,
        "sharing": _sharing(db, inst) if access == "owner" else None,
        "suggestions": suggestions,
        "card_mib": recommend.card_mib_of(node),
        "gpu_limits": (node or {}).get("gpu_limits"),
        "n_cards": len((node or {}).get("gpus") or []),
    }


@router.post("/instances", response_model=InstancePublic, status_code=status.HTTP_201_CREATED)
def create_instance(body: InstanceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = _machine(db, body.machine_id)
    spec = body.spec.model_dump(exclude_none=True)
    image_api.check_image(db, m, user, spec.get("image"))
    # keys given for this instance plus the account's keys
    keys = [k.strip() for k in ((body.ssh_pubkey or "") + "\n" + (user.ssh_pubkeys or "")).splitlines() if k.strip()]
    ssh_pubkey = "\n".join(dict.fromkeys(keys)) or None
    iid = uuid4()
    with metering.meter_lock():
        # create stopped first and record it, so a failed start never leaves an
        # instance on the node that the platform does not know about
        try:
            view = node_client.call(m, "POST", "/v1/instances", {
                "id": str(iid), "name": body.name, "spec": spec, "ssh_pubkey": ssh_pubkey,
                "start": False,
            }, timeout=600)
        except node_client.NodeError as e:
            raise _node_error(e)
        now = datetime.now(timezone.utc)
        spec = view.get("spec") or spec       # the node's normalized form (exact limits + frac)
        inst = Instance(id=iid, machine_id=m.id, user_id=user.id, name=body.name, spec=spec,
                        workload=body.workload, password=view["password"], idle_stop_hours=body.idle_stop_hours,
                        hourly_rate=pricing.hourly_rate(m, spec), created_at=now)
        metering.apply_node_view(inst, view)
        db.add(inst)
        db.commit()
        db.refresh(inst)
        if body.start:
            try:
                view = node_client.call(m, "POST", f"/v1/instances/{iid}/start", {"gpu_mode": "normal"}, timeout=1800)
                metering.apply_node_view(inst, view)
                inst.last_started_at = inst.billed_until = datetime.now(timezone.utc)
            except node_client.NodeError as e:
                inst.note = f"已创建但未能开机：{e.detail}"
            db.commit()
    return _public(inst, view)


@router.post("/instances/{iid}/start", response_model=InstancePublic)
def start_instance(iid: UUID, body: InstanceStart = InstanceStart(), db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    with metering.meter_lock():
        try:
            view = node_client.call(inst.machine, "POST", f"/v1/instances/{iid}/start",
                                    {"gpu_mode": body.gpu_mode}, timeout=1800)
        except node_client.NodeError as e:
            raise _node_error(e)
        was_running = inst.status == "running"
        metering.apply_node_view(inst, view)
        inst.note = None
        if not was_running:
            inst.last_started_at = inst.billed_until = datetime.now(timezone.utc)
        db.commit()
    return _public(inst, view)


class StopIn(BaseModel):
    # shown on the instance page, e.g. why an admin or the ops assistant stopped it
    note: str | None = Field(default=None, max_length=300)


@router.post("/instances/{iid}/stop", response_model=InstancePublic)
def stop_instance(iid: UUID, body: StopIn | None = None, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    with metering.meter_lock():
        # bill up to now before the node forgets the allocation
        metering.meter_machine(db, inst.machine, datetime.now(timezone.utc))
        try:
            view = node_client.call(inst.machine, "POST", f"/v1/instances/{iid}/stop", timeout=120)
        except node_client.NodeError as e:
            raise _node_error(e)
        metering.apply_node_view(inst, view)
        inst.stop_at = None
        if body and body.note and body.note.strip():
            inst.note = body.note.strip()
        db.commit()
    return _public(inst, view)


@router.post("/instances/{iid}/password")
def rotate_password(iid: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """New root password and Jupyter token: whoever had the old one (e.g. people the instance
    was shared with) can no longer log in. Running sessions are not cut, and SSH keys others
    added stay until removed: the answer counts keys other than the owner's own."""
    inst = _mine(db, iid, user)
    try:
        r = node_client.call(inst.machine, "POST", f"/v1/instances/{iid}/password", timeout=180)
    except node_client.NodeError as e:
        raise _node_error(e)
    return {"jupyter_restarted": bool(r.get("jupyter_restarted")), "running": bool(r.get("running")),
            "other_ssh_keys": int(r.get("other_ssh_keys") or 0)}


@router.put("/instances/{iid}/spec", response_model=InstancePublic)
def resize_instance(iid: UUID, body: InstanceSpec, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    spec = body.model_dump(exclude_none=True)
    try:
        view = node_client.call(inst.machine, "PUT", f"/v1/instances/{iid}/spec", spec, timeout=600)
    except node_client.NodeError as e:
        raise _node_error(e)
    inst.spec = view["spec"]
    inst.hourly_rate = pricing.hourly_rate(inst.machine, inst.spec)
    metering.apply_node_view(inst, view)
    db.commit()
    return _public(inst, view)


@router.patch("/instances/{iid}", response_model=InstancePublic)
def patch_instance(iid: UUID, body: InstanceSettings, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    if body.name is not None:
        inst.name = body.name
    if body.idle_stop_hours is not None:
        inst.idle_stop_hours = body.idle_stop_hours
    db.commit()
    return _public(inst)


@router.put("/instances/{iid}/stop-at", response_model=InstancePublic)
def set_stop_at(iid: UUID, body: StopAtIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Scheduled shutdown: once, at this time (null cancels)."""
    inst = _mine(db, iid, user)
    if body.stop_at is not None:
        at = body.stop_at if body.stop_at.tzinfo else body.stop_at.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if at <= now + timedelta(minutes=1):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "定时关机的时间要在至少 1 分钟之后")
        if at > now + timedelta(days=30):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "定时关机最多设在 30 天内")
        if inst.status != "running":
            raise HTTPException(status.HTTP_409_CONFLICT, "实例没开机，不需要定时关机")
        inst.stop_at = at
    else:
        inst.stop_at = None
    db.commit()
    return _public(inst)


# ---- files on the data disk (/root/data) -------------------------------------
UPLOAD_CHUNK_MAX = 16 << 20


@router.get("/instances/{iid}/files")
def list_instance_files(iid: UUID, path: str = "", db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """A directory of the instance's data disk (owner only; works while it is off too)."""
    inst = _mine(db, iid, user)
    try:
        return node_client.call(inst.machine, "GET", f"/v1/instances/{iid}/files?path={quote(path, safe='')}",
                                timeout=30)
    except node_client.NodeError as e:
        raise _node_error(e)


@router.put("/instances/{iid}/files")
def upload_instance_file(iid: UUID, path: str, offset: int, total: int, overwrite: bool = False,
                         chunk: bytes = Body(b"", media_type="application/octet-stream"),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """One chunk of an upload into the data disk: chunks go in order, offset = bytes sent so far;
    the chunk that reaches `total` puts the file in place (see node surplus_node/files.py)."""
    inst = _mine(db, iid, user)
    if len(chunk) > UPLOAD_CHUNK_MAX:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "单个分块太大")
    q = f"path={quote(path, safe='')}&offset={offset}&total={total}&overwrite={'true' if overwrite else 'false'}"
    try:
        return node_client.call(inst.machine, "PUT", f"/v1/instances/{iid}/files?{q}", raw=chunk, timeout=120)
    except node_client.NodeError as e:
        raise _node_error(e)


@router.delete("/instances/{iid}/files/upload", status_code=status.HTTP_204_NO_CONTENT)
def cancel_instance_upload(iid: UUID, path: str, db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    try:
        node_client.call(inst.machine, "DELETE", f"/v1/instances/{iid}/files/upload?path={quote(path, safe='')}",
                         timeout=30)
    except node_client.NodeError as e:
        raise _node_error(e)


@router.get("/instances/{iid}/series")
def instance_series(iid: UUID, window_s: int = 3600, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """CPU / memory / GPU usage over time for the monitoring charts."""
    inst, _access = _visible(db, iid, user)
    try:
        s = node_client.call(inst.machine, "GET", f"/v1/instances/{iid}/series?window_s={int(window_s)}&points=120",
                             timeout=15)
    except node_client.NodeError as e:
        raise _node_error(e)
    alloc = inst.alloc or {}
    s["limits"] = {"cpus": alloc.get("cpu_quota") or len(alloc.get("cpus") or []) or (inst.spec or {}).get("cpus"),
                   "mem_gb": alloc.get("mem_gb") or (inst.spec or {}).get("mem_gb"),
                   "gpu_mem_mib": sum((g.get("mem_limit_mib") or 0) for g in alloc.get("gpus") or []) or None}
    return s


@router.put("/instances/{iid}/sharing", response_model=SharingPublic)
def set_sharing(iid: UUID, body: SharingIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Owner chooses who else may see the instance and its login details."""
    inst = _mine(db, iid, user)
    emails = sorted({e.strip().lower() for e in body.emails if e.strip()})
    people: list[User] = []
    if body.visibility == "users":
        if not emails:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "指定成员时至少填一个邮箱")
        # the answer says which emails are registered: rate-limited so it cannot be used to list them
        ratelimit.check("share_lookup", user=str(user.id))
        ratelimit.hit("share_lookup", user=str(user.id))
        people = db.scalars(select(User).where(User.email.in_(emails))).all()
        missing = sorted(set(emails) - {u.email for u in people})
        if missing:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"这些邮箱没有注册：{'、'.join(missing)}")
        people = [u for u in people if u.id != inst.user_id]
    for old in db.scalars(select(InstanceShare).where(InstanceShare.instance_id == inst.id)).all():
        db.delete(old)
    db.flush()
    for u in people:
        db.add(InstanceShare(instance_id=inst.id, user_id=u.id))
    inst.visibility = body.visibility
    db.commit()
    return _sharing(db, inst)


@router.delete("/instances/{iid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_instance(iid: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    inst = _mine(db, iid, user)
    with metering.meter_lock():
        metering.meter_machine(db, inst.machine, datetime.now(timezone.utc))
        try:
            node_client.call(inst.machine, "DELETE", f"/v1/instances/{iid}", timeout=600)
        except node_client.NodeError as e:
            if e.status != 404:
                raise _node_error(e)
        inst.deleted = True
        inst.status = "stopped"
        db.commit()
