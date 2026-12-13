"""HTTP API of the node agent. The platform is its only client."""

from __future__ import annotations

import hmac
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from surplus_node.allocator import Allocation, Spec, slice_limits
from surplus_node.config import get_settings
from surplus_node.manager import InstanceError, Manager
from surplus_node.balloon import Balloon
from surplus_node.guard import Guard
from surplus_node.membal import MemBalloon
from surplus_node.coresched import CoreSched
from surplus_node.monitor import Monitor
from surplus_node.state import State
from surplus_node.topology import read_topology
from surplus_node import disks, docker_ops, files
from surplus_node import monitor as monitor_mod

settings = get_settings()
# the platform reaches every node with its token; a default or short one gives the node away
if settings.token in ("", "change-me") or len(settings.token) < 24:
    raise SystemExit("SURPLUS_NODE_TOKEN is missing, the default or shorter than 24 characters: refusing to start")
state = State(settings.state_db)
topo = read_topology()
manager = Manager(settings, topo, state)
monitor = Monitor(manager, settings.sample_interval_s, settings.gpu_overuse_factor,
                  settings.gpu_overuse_slack_mib, settings.gpu_overuse_strikes)
guard = Guard(manager, monitor, settings)
balloon = Balloon(manager, settings)
manager.balloon = balloon
membal = MemBalloon(manager, settings, guard.floor_gb)
manager.membal = membal
guard.membal = membal
coresched = CoreSched(manager, settings)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    manager.remount_all()
    manager.reconcile()
    # system-disk quotas (a no-op until the snapshots are on XFS); `project -s` walks big layers
    threading.Thread(target=manager.quota_all, daemon=True, name="rootquota").start()
    monitor.start()
    guard.start()
    balloon.start()
    membal.start()
    coresched.start()
    yield


app = FastAPI(title="surplus-node", lifespan=lifespan)


def auth(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token, settings.token):
        raise HTTPException(401, "bad token")


@app.exception_handler(files.FileError)
async def _file_error(_req: Request, e: files.FileError):
    return JSONResponse({"detail": e.msg}, status_code=e.status)


@app.exception_handler(InstanceError)
async def _instance_error(_req: Request, e: InstanceError):
    return JSONResponse({"detail": str(e)}, status_code=e.status)


class GpuIn(BaseModel):
    count: int = Field(0, ge=0, le=16)
    mem_mib: int = Field(0, ge=0, le=1_000_000)   # 0 = whole card
    sm_pct: int = Field(0, ge=0, le=100)           # 0 = in proportion to memory
    share: int = Field(0, ge=0, le=64)             # legacy n/gpu_slices
    frac: float = Field(0, ge=0, le=16)            # ignored on input, recomputed


class SpecIn(BaseModel):
    cpus: float = Field(ge=0.25, le=512)     # < 1: CPU quota on a shared core (0.25 steps)
    mem_gb: float = Field(ge=0.5, le=4096)   # 0.25 GB steps
    gpu: GpuIn = GpuIn()
    disk_gb: int = Field(50, ge=1, le=10000)
    image: str = ""


class CreateIn(BaseModel):
    id: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
    name: str = Field(min_length=1, max_length=60)
    spec: SpecIn
    password: str | None = Field(None, min_length=8, max_length=64)
    ssh_pubkey: str | None = Field(None, max_length=4000)
    start: bool = True


class ImageIn(BaseModel):
    id: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
    instance_id: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")


class StartIn(BaseModel):
    gpu_mode: str = Field("normal", pattern="^(normal|none)$")


def _balloon_view(iid: str) -> dict | None:
    """CPU and memory balloon state of a running instance."""
    cpu, mem = balloon.view(iid), membal.view(iid)
    if cpu is None and mem is None:
        return None
    return {**(cpu or {"borrowed_threads": 0, "lent_threads": 0, "busy_threads": 0.0}), **(mem or {})}


_jupyter_cache: dict[str, tuple[float, bool | None]] = {}


def _has_jupyter(tag: str | None) -> bool | None:
    """Whether the instance's image ships JupyterLab (surplus.jupyter label), cached 10 min."""
    import time
    tag = tag or settings.default_image
    hit = _jupyter_cache.get(tag)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    try:
        val = docker_ops.image_info(tag).get("jupyter")
    except Exception:
        val = None
    _jupyter_cache[tag] = (time.monotonic(), val)
    return val


def _instance_jupyter(inst) -> bool | None:
    """A running instance: is JupyterLab installed in it (members may install it themselves)?
    Checked once per start. Stopped: what its image's label says."""
    if inst.running and inst.container:
        key = f"ct:{inst.container}:{inst.started_at}"
        hit = _jupyter_cache.get(key)
        if hit:
            return hit[1]
        try:
            docker_ops.docker("exec", inst.container, "test", "-x", "/opt/venv/bin/jupyter", timeout=10)
            val = True
        except Exception:
            val = False
        _jupyter_cache[key] = (0.0, val)
        _jupyter_cache[f"last:{inst.id}"] = (0.0, val)
        return val
    last = _jupyter_cache.get(f"last:{inst.id}")
    return last[1] if last else _has_jupyter((inst.spec or {}).get("image"))


def _view(inst) -> dict:
    used, size = disks.usage_gb(settings.data_root, inst.id)
    return {
        "id": inst.id, "name": inst.name, "spec": inst.spec, "running": inst.running,
        "gpu_mode": inst.gpu_mode, "alloc": inst.alloc, "ports": inst.ports, "password": inst.password,
        "note": inst.note, "created_at": inst.created_at, "started_at": inst.started_at,
        "data_disk": {"used_gb": round(used, 2), "size_gb": round(size, 2)},
        "usage": monitor.summary(inst.id),
        "balloon": _balloon_view(inst.id) if inst.running else None,
        "jupyter": _instance_jupyter(inst),
    }


@app.get("/v1/node", dependencies=[Depends(auth)])
def node():
    u = manager.alloc.usage(manager.running_allocs())
    # elastic CPU: whole cores of long-idle instances a new instance may take when free cores run out
    u["cpus_idle_lendable"] = len(manager.balloon.idle_threads()) if manager.balloon is not None else 0
    gpus = []
    for g in topo.gpus:
        used = u["gpu_used"][g.uuid]
        free = manager.alloc.gpu_free(g, used)
        foreign = int(manager.alloc.foreign.get(g.uuid, 0))
        # bar on the home page: card memory taken by instances (limits + context) and by jobs
        # outside the platform; a whole-card instance fills it
        taken = 1.0 if used["whole"] else (used["mem_mib"] + foreign) / max(1, g.memory_mib)
        gpus.append({
            "index": g.index, "uuid": g.uuid, "name": g.name, "memory_mib": g.memory_mib,
            "numa_node": g.numa_node, "tenants": used["tenants"], "used_frac": round(min(1.0, taken), 4),
            "util_pct": monitor_mod.GPU_UTIL_PCT.get(g.uuid),
            "whole_taken": used["whole"], "free_mem_mib": free["mem_mib"], "free_sm_pct": free["sm_pct"],
            "whole_card_free": free["whole_card"],
            "external_mib": foreign,
        })
    # presets the UI offers next to free-form sizes
    shares = []
    mem0 = topo.gpus[0].memory_mib if topo.gpus else 0
    for share in [s for s in range(1, settings.gpu_slices + 1) if settings.gpu_slices % s == 0]:
        mem, sm = slice_limits(mem0, share, settings.gpu_slices, settings.gpu_ctx_mib)
        shares.append({"share": share, "of": settings.gpu_slices,
                       "mem_mib": mem if mem is not None else mem0, "sm_pct": sm if sm is not None else 100,
                       "whole": mem is None})
    limits = {"min_mem_mib": settings.gpu_min_mem_mib, "min_sm_pct": settings.gpu_min_sm_pct,
              "max_mem_mib": mem0 - settings.gpu_ctx_mib, "ctx_mib": settings.gpu_ctx_mib,
              "max_tenants": settings.gpu_max_tenants}
    return {
        "cpu_model": topo.cpu_model,
        "numa_nodes": {n: sum(len(c.threads) for c in cores) for n, cores in topo.nodes.items()},
        "capacity": u, "gpus": gpus, "gpu_shares": shares, "gpu_limits": limits,
        "instances": {"total": len(state.list()), "running": sum(1 for i in state.list() if i.running)},
    }


@app.get("/v1/instances", dependencies=[Depends(auth)])
def list_instances():
    return [_view(i) for i in state.list()]


@app.get("/v1/instances/{iid}", dependencies=[Depends(auth)])
def get_instance(iid: str):
    inst = state.get(iid)
    if not inst:
        raise HTTPException(404, "实例不存在")
    return _view(inst)


@app.post("/v1/instances", dependencies=[Depends(auth)])
def create_instance(body: CreateIn):
    inst = manager.create(body.id, body.name, Spec.from_dict(body.spec.model_dump()),
                          body.password, body.ssh_pubkey, body.start)
    return _view(inst)


@app.post("/v1/instances/{iid}/start", dependencies=[Depends(auth)])
def start_instance(iid: str, body: StartIn = StartIn()):
    return _view(manager.start(iid, body.gpu_mode))


@app.post("/v1/instances/{iid}/password", dependencies=[Depends(auth)])
def rotate_password(iid: str):
    return manager.rotate_password(iid)


@app.post("/v1/instances/{iid}/stop", dependencies=[Depends(auth)])
def stop_instance(iid: str):
    return _view(manager.stop(iid))


@app.put("/v1/instances/{iid}/spec", dependencies=[Depends(auth)])
def resize_instance(iid: str, body: SpecIn):
    return _view(manager.resize(iid, Spec.from_dict(body.model_dump())))


@app.delete("/v1/instances/{iid}", dependencies=[Depends(auth)])
def delete_instance(iid: str):
    manager.delete(iid)
    return {"ok": True}


def _data_root(iid: str) -> Path:
    if not state.get(iid):
        raise HTTPException(404, "实例不存在")
    return disks.paths(settings.data_root, iid)[1]


@app.get("/v1/instances/{iid}/files", dependencies=[Depends(auth)])
def list_files(iid: str, path: str = ""):
    return files.listdir(_data_root(iid), path)


@app.put("/v1/instances/{iid}/files", dependencies=[Depends(auth)])
async def upload_chunk(iid: str, request: Request, path: str, offset: int, total: int, overwrite: bool = False):
    root = _data_root(iid)
    if int(request.headers.get("content-length") or 0) > files.MAX_CHUNK:
        raise HTTPException(413, "单个分块太大")
    buf = bytearray()
    async for piece in request.stream():
        buf += piece
        if len(buf) > files.MAX_CHUNK:
            raise HTTPException(413, "单个分块太大")
    return await run_in_threadpool(files.write_chunk, root, path, offset, total, bytes(buf), overwrite)


@app.delete("/v1/instances/{iid}/files/upload", dependencies=[Depends(auth)])
def cancel_upload(iid: str, path: str):
    files.cancel(_data_root(iid), path)
    return {"ok": True}


@app.get("/v1/instances/{iid}/events", dependencies=[Depends(auth)])
def instance_events(iid: str):
    return state.events(iid)


@app.get("/v1/metrics", dependencies=[Depends(auth)])
def metrics():
    """Running instances with their current allocation and usage; the platform meters from this."""
    return [
        {"id": i.id, "running": i.running, "gpu_mode": i.gpu_mode, "started_at": i.started_at,
         "alloc": i.alloc, "usage": monitor.summary(i.id, 900)}
        for i in state.list()
    ]


@app.get("/v1/instances/{iid}/series", dependencies=[Depends(auth)])
def instance_series(iid: str, window_s: int = 3600, points: int = 120):
    if not state.get(iid):
        raise HTTPException(404, "实例不存在")
    return monitor.series(iid, max(60, min(window_s, 6 * 3600)), max(10, min(points, 600)))


# ---- images -------------------------------------------------------------------
@app.get("/v1/images", dependencies=[Depends(auth)])
def list_images():
    """Base images offered on this machine, and the images saved from instances."""
    return {"default": settings.default_image, "base": manager.base_images(), "saved": state.image_list()}


@app.post("/v1/images", dependencies=[Depends(auth)])
def save_image(body: ImageIn):
    return manager.save_image(body.id, body.instance_id)


@app.get("/v1/images/{image_id}", dependencies=[Depends(auth)])
def get_image(image_id: str):
    img = state.image_get(image_id)
    if not img:
        raise HTTPException(404, "镜像不存在")
    return img


@app.delete("/v1/images/{image_id}", dependencies=[Depends(auth)])
def delete_image(image_id: str):
    manager.delete_image(image_id)
    return {"ok": True}


@app.get("/v1/guard", dependencies=[Depends(auth)])
def guard_status():
    """Memory headroom and the order instances would be stopped in if it runs out."""
    import time as _t
    from surplus_node.guard import meminfo, psi_full_avg10
    avail, total = meminfo()
    return {"mem_available_gb": round(avail, 1), "mem_total_gb": round(total, 1),
            "floor_gb": round(guard.floor_gb(total), 1), "psi_full_avg10": psi_full_avg10(),
            "strikes": guard.strikes, "stop_order": guard.shed_order(_t.time())}


@app.get("/health")
def health():
    return {"ok": True}
