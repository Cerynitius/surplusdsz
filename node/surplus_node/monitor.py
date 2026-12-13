"""Usage sampling (CPU, RAM, GPU memory, GPU SM%) per instance, plus the host-side
GPU memory backstop: HAMi-core limits are enforced inside the container, where a
root user could get around them, so the host watches real usage per container
and stops an instance that keeps exceeding its slice."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from surplus_node import docker_ops, rootquota

CGROUP_RE = re.compile(r"docker-([0-9a-f]{64})\.scope")
WINDOW_S = 6 * 3600


@dataclass
class Sample:
    ts: float
    cpu_pct: float        # 100 = one thread fully busy
    mem_gb: float
    gpu_mem_mib: float
    gpu_sm_pct: float     # summed over the instance's processes, per card average


def _run(cmd: list[str], timeout: float = 30) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _to_gb(s: str) -> float:
    m = re.match(r"([\d.]+)\s*([KMGT]i?B|B)", s.strip())
    if not m:
        return 0.0
    v, u = float(m.group(1)), m.group(2)
    mult = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4,
            "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[u]
    return v * mult / 1024**3


def _pct(v: str | None) -> float:
    """docker stats percentage; '--' while a container is starting or being removed."""
    try:
        return float((v or "0").rstrip("%") or 0)
    except ValueError:
        return 0.0


def pid_container(pid: int) -> str | None:
    try:
        m = CGROUP_RE.search(Path(f"/proc/{pid}/cgroup").read_text())
        return m.group(1) if m else None
    except OSError:
        return None


# GPU memory (MiB per card uuid) held by processes that are not in any instance: other people's
# jobs run on the host directly. The allocator keeps it out of what it hands to instances.
FOREIGN_GPU_MIB: dict[str, float] = {}
# card uuid -> utilization.gpu % of the whole card (instances and outside jobs alike), for display
GPU_UTIL_PCT: dict[str, int] = {}


def sample_all() -> dict[str, dict]:
    """instance id -> {cpu_pct, mem_gb, gpu_mem: {uuid: mib}, gpu_sm_pct}"""
    global FOREIGN_GPU_MIB, GPU_UTIL_PCT
    ids = docker_ops.container_ids()
    by_name = {}
    out: dict[str, dict] = {}
    for line in _run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], 60).splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        cid = next((c for c in ids if c.startswith(d.get("ID", "~"))), None)
        if not cid:
            continue
        iid = ids[cid]
        by_name[d.get("Name")] = iid
        out[iid] = {
            "cpu_pct": _pct(d.get("CPUPerc")),
            "mem_gb": _to_gb(d.get("MemUsage", "0B / 0B").split("/")[0]),
            "gpu_mem": {}, "gpu_sm_pct": 0.0,
        }
    pid_iid: dict[int, str] = {}
    foreign: dict[str, float] = {}
    for line in _run(["nvidia-smi", "--query-compute-apps=pid,gpu_uuid,used_memory",
                      "--format=csv,noheader,nounits"]).splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        pid, uuid, mib = int(parts[0]), parts[1], parts[2]
        cid = pid_container(pid)
        if not cid or cid not in ids:
            if mib.replace(".", "").isdigit():
                foreign[uuid] = foreign.get(uuid, 0.0) + float(mib)
            continue
        iid = ids[cid]
        pid_iid[pid] = iid
        rec = out.setdefault(iid, {"cpu_pct": 0.0, "mem_gb": 0.0, "gpu_mem": {}, "gpu_sm_pct": 0.0})
        rec["gpu_mem"][uuid] = rec["gpu_mem"].get(uuid, 0) + (float(mib) if mib.replace(".", "").isdigit() else 0)
    if pid_iid:
        for line in _run(["nvidia-smi", "pmon", "-c", "1", "-s", "u"]).splitlines():
            if line.startswith("#"):
                continue
            f = line.split()
            if len(f) < 4 or not f[1].isdigit():
                continue
            pid = int(f[1])
            if pid in pid_iid and f[3] not in ("-", ""):
                try:
                    out[pid_iid[pid]]["gpu_sm_pct"] += float(f[3])
                except ValueError:
                    pass
    FOREIGN_GPU_MIB = foreign
    util: dict[str, int] = {}
    for line in _run(["nvidia-smi", "--query-gpu=uuid,utilization.gpu", "--format=csv,noheader,nounits"]).splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) == 2 and parts[1].isdigit():
            util[parts[0]] = int(parts[1])
    GPU_UTIL_PCT = util
    return out


class Monitor:
    def __init__(self, manager, interval: float, overuse_factor: float, slack_mib: int, strikes: int):
        self.manager = manager
        self.interval = interval
        self.factor = overuse_factor
        self.slack = slack_mib
        self.max_strikes = strikes
        self.samples: dict[str, deque[Sample]] = {}
        self.strikes: dict[str, int] = {}
        self.rootfs: dict[str, float] = {}
        self._stop = threading.Event()
        self._last_rootfs = 0.0

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="monitor").start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            t0 = time.time()
            try:
                self.tick()
            except Exception as e:  # keep sampling no matter what
                self.manager.state.event(None, "monitor_error", repr(e)[:500])
            self._stop.wait(max(1.0, self.interval - (time.time() - t0)))

    def tick(self) -> None:
        now = time.time()
        data = sample_all()
        self.manager.alloc.foreign = dict(FOREIGN_GPU_MIB)
        self.manager.reconcile()
        for inst in self.manager.state.list():
            if not inst.running:
                self.strikes.pop(inst.id, None)
                continue
            d = data.get(inst.id, {"cpu_pct": 0.0, "mem_gb": 0.0, "gpu_mem": {}, "gpu_sm_pct": 0.0})
            n_gpu = max(1, len((inst.alloc or {}).get("gpus", [])))
            s = Sample(now, d["cpu_pct"], d["mem_gb"], sum(d["gpu_mem"].values()), d["gpu_sm_pct"] / n_gpu)
            q = self.samples.setdefault(inst.id, deque())
            q.append(s)
            while q and q[0].ts < now - WINDOW_S:
                q.popleft()
            self._enforce(inst, d["gpu_mem"])
        if now - self._last_rootfs > 600:
            self._last_rootfs = now
            try:
                self.rootfs = docker_ops.rootfs_sizes()
            except docker_ops.DockerError:
                pass

    def _enforce(self, inst, gpu_mem: dict[str, float]) -> None:
        over = []
        for g in (inst.alloc or {}).get("gpus", []):
            limit = g.get("mem_limit_mib")
            used = gpu_mem.get(g["uuid"], 0.0)
            if limit is not None and used > limit * self.factor + self.slack:
                over.append(f"GPU{g['index']} 用了 {used:.0f} MiB，上限 {limit} MiB")
        if not over:
            self.strikes.pop(inst.id, None)
            return
        self.strikes[inst.id] = self.strikes.get(inst.id, 0) + 1
        if self.strikes[inst.id] >= self.max_strikes:
            self.strikes.pop(inst.id, None)
            self.manager.force_stop(inst.id, "显存超出份额，已自动关机：" + "；".join(over))

    def series(self, iid: str, window_s: float = 3600, points: int = 120) -> dict:
        """Usage over time, averaged into at most `points` buckets, for charts."""
        now = time.time()
        xs = [s for s in self.samples.get(iid, ()) if s.ts >= now - window_s]
        width = max(window_s / max(points, 1), self.interval)
        buckets: dict[int, list[Sample]] = {}
        for smp in xs:
            buckets.setdefault(int((smp.ts - (now - window_s)) // width), []).append(smp)
        out = []
        for k in sorted(buckets):
            b = buckets[k]
            n = len(b)
            out.append({"ts": round(sum(x.ts for x in b) / n),
                        "cpu_pct": round(sum(x.cpu_pct for x in b) / n, 1),
                        "mem_gb": round(sum(x.mem_gb for x in b) / n, 2),
                        "gpu_mem_mib": round(sum(x.gpu_mem_mib for x in b) / n),
                        "gpu_sm_pct": round(sum(x.gpu_sm_pct for x in b) / n, 1)})
        return {"window_s": window_s, "interval_s": self.interval, "points": out}

    def summary(self, iid: str, window_s: float = WINDOW_S) -> dict | None:
        q = self.samples.get(iid)
        if not q:
            return None
        now = time.time()
        xs = [s for s in q if s.ts >= now - window_s]
        if not xs:
            return None

        def stat(vals: list[float]) -> dict:
            v = sorted(vals)
            return {"now": round(vals[-1], 2), "peak": round(v[-1], 2),
                    "p95": round(v[min(len(v) - 1, int(0.95 * len(v)))], 2),
                    "avg": round(sum(v) / len(v), 2)}

        return {
            "window_s": round(now - xs[0].ts),
            "samples": len(xs),
            "cpu_pct": stat([s.cpu_pct for s in xs]),
            "mem_gb": stat([s.mem_gb for s in xs]),
            "gpu_mem_mib": stat([s.gpu_mem_mib for s in xs]),
            "gpu_sm_pct": stat([s.gpu_sm_pct for s in xs]),
            "rootfs_gb": round(self.rootfs.get(iid, 0.0), 2),
            # hard system-disk limit when the node enforces one (rootquota), else None
            "rootfs_limit_gb": self.manager.s.rootfs_soft_limit_gb if rootquota.enforced() else None,
        }
