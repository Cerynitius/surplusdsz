"""Host overload guard. Keeps the machine reachable when its memory runs out.

Every instance has a --memory cap, but host processes, page cache pinned by
GPU drivers, or a crowd of instances can still drain the host. Left to the
kernel, the OOM killer may pick sshd, tailscaled or this agent and the machine
drops off the network. So:

1. Kernel OOM order: every instance process gets oom_score_adj = OOM_ADJ_INSTANCE
   (instances cannot lower it: containers lack CAP_SYS_RESOURCE). The platform
   and system services get negative scores from their systemd units.
2. Before the kernel has to act, when available memory stays below the floor
   (or memory pressure stays high), act one step at a time, cheapest loss first:
     0. memory lent by the memory balloon (membal.py) beyond an instance's guarantee
        is taken back, biggest loan first (the instance keeps running; processes over
        its guarantee may be OOM-killed inside it)
     a. orphan containers (surplus label, unknown to this node: nobody is billed for them)
     b. idle instances, the one idle longest first
     c. busy instances, the one started last first (least run time lost)
   Instances are stopped (never deleted) with a note saying why.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from surplus_node import docker_ops

OOM_ADJ_INSTANCE = 500
IDLE_CPU_PCT = 5.0
IDLE_GPU_SM_PCT = 1.0


def meminfo() -> tuple[float, float]:
    """(available GB, total GB)"""
    d = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        d[k] = int(v.split()[0])
    return d.get("MemAvailable", 0) / 1048576, d.get("MemTotal", 0) / 1048576


def psi_full_avg10() -> float:
    try:
        for line in Path("/proc/pressure/memory").read_text().splitlines():
            if line.startswith("full"):
                return float(line.split("avg10=")[1].split()[0])
    except (OSError, IndexError, ValueError):
        pass
    return 0.0


def _scope_pids(cid: str) -> list[int]:
    pids = []
    for scope in Path("/sys/fs/cgroup").glob(f"**/docker-{cid}.scope"):
        for procs in [scope / "cgroup.procs", *scope.glob("**/cgroup.procs")]:
            try:
                pids += [int(x) for x in procs.read_text().split()]
            except (OSError, ValueError):
                pass
    return pids


class Guard:
    def __init__(self, manager, monitor, settings):
        self.manager = manager
        self.monitor = monitor
        self.s = settings
        self.strikes = 0
        self.last_shed = 0.0
        self.last_oom_fix = 0.0
        self.membal = None              # set by the app
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="guard").start()

    def _loop(self) -> None:
        while not self._stop.wait(self.s.guard_interval_s):
            try:
                self.tick(time.time())
            except Exception as e:  # never let the guard die
                self.manager.state.event(None, "guard_error", repr(e)[:500])

    # ---- 1. kernel OOM order ---------------------------------------------
    def fix_oom_scores(self) -> int:
        changed = 0
        for cid in docker_ops.container_ids():
            for pid in _scope_pids(cid):
                f = Path(f"/proc/{pid}/oom_score_adj")
                try:
                    if int(f.read_text()) < OOM_ADJ_INSTANCE:
                        f.write_text(str(OOM_ADJ_INSTANCE))
                        changed += 1
                except (OSError, ValueError):
                    pass
        return changed

    # ---- 2. shed load before the kernel has to -----------------------------
    def floor_gb(self, total_gb: float) -> float:
        return max(self.s.guard_min_free_gb, total_gb * self.s.guard_min_free_pct / 100)

    def _idle_seconds(self, iid: str, now: float) -> float:
        """How long the instance has been idle (0 = busy now or no samples)."""
        q = self.monitor.samples.get(iid)
        if not q:
            return 0.0
        start = None
        for smp in reversed(q):
            if smp.cpu_pct > IDLE_CPU_PCT or smp.gpu_sm_pct > IDLE_GPU_SM_PCT:
                break
            start = smp.ts
        return now - start if start else 0.0

    def shed_order(self, now: float) -> list[dict]:
        """Running containers, most expendable first."""
        known = {i.id for i in self.manager.state.list()}
        names = {i.id: i.name for i in self.manager.state.list()}
        order = []
        if self.membal is not None:
            order += [{"kind": "loan", "id": x["id"], "name": names.get(x["id"]),
                       "why": f"先收回借用的 {x['gb']} GB 内存（实例不关机，超出保底的进程可能被结束）"}
                      for x in self.membal.loans_in_use()]
        for cid, iid in docker_ops.container_ids().items():
            if iid not in known and docker_ops.is_running(cid):
                order.append({"kind": "orphan", "container": cid, "id": iid, "why": "不属于任何实例的遗留容器"})
        idle, busy = [], []
        for inst in self.manager.state.list():
            if not inst.running:
                continue
            secs = self._idle_seconds(inst.id, now)
            if secs > 0:
                idle.append((secs, inst))
            else:
                busy.append((inst.started_at or 0, inst))
        order += [{"kind": "instance", "id": i.id, "name": i.name,
                   "why": f"空闲了 {secs / 60:.0f} 分钟，排在最前"} for secs, i in sorted(idle, key=lambda x: -x[0])]
        order += [{"kind": "instance", "id": i.id, "name": i.name,
                   "why": "在运行的实例里开机最晚"} for _, i in sorted(busy, key=lambda x: -x[0])]
        return order

    def tick(self, now: float) -> None:
        if now - self.last_oom_fix >= 30:
            self.last_oom_fix = now
            self.fix_oom_scores()
        avail, total = meminfo()
        psi = psi_full_avg10()
        low = avail < self.floor_gb(total) or psi >= self.s.guard_psi_full_pct
        self.strikes = self.strikes + 1 if low else 0
        if self.strikes < self.s.guard_strikes or now - self.last_shed < self.s.guard_cooldown_s:
            return
        order = self.shed_order(now)
        if not order:
            return
        victim = order[0]
        self.last_shed = now
        self.strikes = 0
        reason = (f"宿主机内存不足（可用 {avail:.1f} GB，下限 {self.floor_gb(total):.1f} GB，"
                  f"内存压力 {psi:.0f}%），"
                  + ("" if victim["kind"] == "loan" else "按顺序自动关机：") + victim["why"])
        if victim["kind"] == "loan":
            rid = self.membal.revoke_biggest() if self.membal is not None else None
            self.manager.state.event(rid or victim["id"], "guard_revoked_loan", reason)
        elif victim["kind"] == "orphan":
            try:
                docker_ops.stop(victim["container"])
            except docker_ops.DockerError:
                pass
            self.manager.state.event(victim["id"], "guard_stopped_orphan", reason)
        else:
            self.manager.force_stop(victim["id"], reason)
            self.manager.state.event(victim["id"], "guard_stopped", reason)
