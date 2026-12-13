"""Memory balloon: lend spare host RAM to instances that are short of memory.

Every running instance has guaranteed memory G (its allocation; billing only
counts G) and starts with memory.max = G. The balloon moves that limit L:

  committed = sum over instances of (L - current), floored at 0
              (memory an instance may still take without asking: unused guarantee
              plus unused loan)
  spare     = MemAvailable - committed - floor - margin

  hungry    = headroom above hard memory (anon + shmem + kernel; page cache excluded)
              is below max(step, (1 - hungry_frac) x L),
              or the cgroup stalls on memory (memory.pressure "some" >= hungry_pressure)
              while sitting at its limit

Each tick a hungry instance grows by at most `step` (a loan of up to max_factor x G, in proportion
to its own size; max_loan_gb > 0 adds an absolute cap), and only while spare and the free memory
of its own NUMA nodes allow.
Loans go back in three stages, cheapest first:

  1. unused   - a limit well above what the instance uses comes down to usage + step
                (always; no process notices)
  2. trim     - when spare < 0: limits come down to hard memory + slack, so only
                page cache is dropped
  3. revoke   - when the host itself runs short (MemAvailable < floor + margin), or a
                new instance needs its guarantee: the biggest borrower drops back to
                L = G. If it holds more than G of anonymous memory, the node kills the
                largest process inside that instance (never its init or sshd), one at a
                time, waits until the memory is really freed, and only then lowers the
                limit. (Writing a limit below usage instead makes the kernel OOM-kill in
                a loop, init included, before the first victim's memory is released.)
                This is the deal of borrowed memory, and it beats the guard stopping
                whole instances.

Limits are set with `docker update --memory`, so docker, systemd and the cgroup
agree; a start resets the limit to G.
"""

from __future__ import annotations

import os
import signal
import threading
import time
from dataclasses import dataclass
import subprocess
from pathlib import Path

from surplus_node import docker_ops

GiB = 1 << 30
MiB = 1 << 20
PROTECTED = {"docker-init", "tini", "sshd", "surplus-init", "dumb-init"}
PROTECTED_MAX = 128 * MiB


@dataclass
class MemMember:
    id: str
    guaranteed: int                   # bytes
    limit: int                        # live memory.max
    current: int                      # memory.current
    hard: int                         # current minus page cache and reclaimable slab
    pressure: float | None = None     # share of time some task stalled on memory (0..1)
    node_room: int | None = None      # free memory on the instance's NUMA nodes beyond their floor
    idle: bool = False                # CPU idle for a while: part of its unused guarantee may be lent


@dataclass
class MemParams:
    step: int = 2 * GiB
    slack: int = 256 * MiB
    max_factor: float = 1.0           # loan <= max_factor x G
    max_loan: int = 0                 # absolute cap on a loan; 0 = none (loan <= max_factor x G only)
    hungry_frac: float = 0.85
    hungry_pressure: float = 0.05
    idle_keep_frac: float = 0.5       # an idle member keeps this share of its unused memory reserved


def step_of(m: MemMember, p: MemParams) -> int:
    """The member's step: p.step, but at most a quarter of its guarantee (at least 256 MiB).

    A 2 GiB instance asked for a 2 GiB headroom was 'hungry' while idle and sat at 2x its
    guarantee forever (12-13: a 2 GiB instance showed 4 GiB in htop right after start)."""
    return max(256 * MiB, min(p.step, m.guaranteed // 4))


def hungry(m: MemMember, p: MemParams) -> bool:
    # keep at least a step (or 1 - hungry_frac of the limit) of headroom above hard memory,
    # so an allocation of up to a step lands in lent memory instead of hitting the limit
    st = step_of(m, p)
    if m.limit - m.hard < max((1 - p.hungry_frac) * m.limit, st):
        return True
    return (m.pressure is not None and m.pressure >= p.hungry_pressure
            and m.current >= m.limit - p.slack - st // 4)


def plan_mem(members: list[MemMember], avail: int, floor: int, margin: int, p: MemParams,
             revoke_need: int = 0) -> tuple[dict[str, int], list[str]]:
    """New limit for every member, and the ids whose loan is revoked (pure: no IO).

    `revoke_need`: bytes a new instance is about to claim (counts against the host)."""
    lim = {m.id: max(m.limit, m.guaranteed) for m in members}
    revoked: list[str] = []

    def reserved(m: MemMember) -> int:
        """Memory m may still take without asking. An idle member (elastic shrink) only keeps
        idle_keep_frac of it (at least a step): the rest may go out as loans, which are revocable,
        so the moment it wakes it counts in full again and those loans come back (stages 2/3)."""
        unused = max(0, lim[m.id] - m.current)
        if not m.idle:
            return unused
        return min(unused, max(step_of(m, p), int(unused * p.idle_keep_frac)))

    def committed() -> int:
        return sum(reserved(m) for m in members)

    # 1. unused loans come down to what is used plus a step (no process notices)
    for m in members:
        if lim[m.id] <= m.guaranteed or hungry(m, p):
            continue
        st = step_of(m, p)
        need = max(m.current, int(m.hard / p.hungry_frac), m.hard + st)
        if lim[m.id] - need > 2 * st:
            lim[m.id] = max(m.guaranteed, need + st)

    spare = avail - committed() - floor - margin - revoke_need
    # 2. short on commitments: drop borrowers' page cache, biggest loan first
    if spare < 0:
        for m in sorted(members, key=lambda m: -(lim[m.id] - m.guaranteed)):
            if spare >= 0:
                break
            target = max(m.guaranteed, m.hard + p.slack)
            if lim[m.id] > target:
                cut = min(lim[m.id] - target, -spare)
                lim[m.id] -= cut
                spare += max(0, min(cut, lim[m.id] + cut - m.current))

    # 3. the host itself is short, or a new instance needs room: revoke whole loans
    real = avail - floor - margin - revoke_need
    if real < 0:
        # page cache is already counted in MemAvailable: only anonymous memory over G frees anything
        for m in sorted(members, key=lambda m: -(m.hard - m.guaranteed)):
            if real >= 0 or m.hard <= m.guaranteed:
                break
            real += m.hard - m.guaranteed
            lim[m.id] = m.guaranteed
            revoked.append(m.id)
        return lim, revoked

    # 4. grow hungry members, most stalled first
    if spare > 0:
        for m in sorted((m for m in members if hungry(m, p)),
                        key=lambda m: (-(m.pressure or 0.0), -(m.hard / max(1, lim[m.id])))):
            loan = int(p.max_factor * m.guaranteed)
            cap = m.guaranteed + (min(loan, p.max_loan) if p.max_loan > 0 else loan)
            inc = min(step_of(m, p), cap - lim[m.id], spare)
            if m.node_room is not None:
                inc = min(inc, m.node_room)
            if inc < 256 * MiB:
                continue
            lim[m.id] += inc
            spare -= inc
    return lim, revoked


# ---- host / cgroup readers ---------------------------------------------------
def _kv(path: Path) -> dict[str, int]:
    out = {}
    try:
        for line in path.read_text().splitlines():
            k, _, v = line.partition(" ")
            if v.strip().isdigit():
                out[k] = int(v)
    except OSError:
        pass
    return out


def host_available() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return 0


def node_available() -> dict[int, tuple[int, int]]:
    """NUMA node -> (roughly available bytes, total bytes)."""
    out = {}
    for nd in Path("/sys/devices/system/node").glob("node[0-9]*"):
        d = {}
        try:
            for line in (nd / "meminfo").read_text().splitlines():
                f = line.split()
                d[f[2].rstrip(":")] = int(f[3]) * 1024
        except (OSError, IndexError, ValueError):
            continue
        avail = d.get("MemFree", 0) + d.get("Active(file)", 0) // 2 + d.get("Inactive(file)", 0)
        out[int(nd.name[4:])] = (avail, d.get("MemTotal", 0))
    return out


def _pressure_total(path: Path) -> int | None:
    try:
        for line in path.read_text().splitlines():
            if line.startswith("some"):
                return int(line.rsplit("total=", 1)[1])
    except (OSError, IndexError, ValueError):
        pass
    return None


def _read_int(path: Path) -> int | None:
    try:
        t = path.read_text().strip()
        return None if t == "max" else int(t)
    except (OSError, ValueError):
        return None


class MemBalloon:
    def __init__(self, manager, settings, floor_fn):
        self.manager = manager
        self.s = settings
        self.floor_fn = floor_fn             # total bytes -> floor bytes (the guard's floor)
        self.p = MemParams(step=int(settings.membal_step_gb * GiB),
                           max_factor=settings.membal_max_factor,
                           idle_keep_frac=settings.membal_idle_keep_frac,
                           max_loan=int(settings.membal_max_loan_gb * GiB))
        self.lock = threading.Lock()
        self.limits: dict[str, int] = {}
        self.last: dict[str, MemMember] = {}
        self._psi: dict[str, tuple[float, int]] = {}
        self._cpu: dict[str, tuple[float, int]] = {}      # id -> (time, cpu usage_usec)
        self._idle_since: dict[str, float] = {}
        self.idle: dict[str, bool] = {}
        self._stop = threading.Event()

    def start(self) -> None:
        if self.s.membal_enabled:
            threading.Thread(target=self._loop, daemon=True, name="membal").start()

    def _loop(self) -> None:
        while not self._stop.wait(self.s.membal_interval_s):
            try:
                self.tick()
            except Exception as e:
                self.manager.state.event(None, "membal_error", repr(e)[:500])

    # ---- measurement ------------------------------------------------------
    def _scope(self, inst) -> Path | None:
        b = getattr(self.manager, "balloon", None)
        return b._scope_of(inst.id, inst.container) if b is not None else None

    def _member(self, inst, scope: Path, nodes: dict[int, tuple[int, int]], floor: int) -> MemMember | None:
        import time
        cur = _read_int(scope / "memory.current")
        if cur is None:
            return None
        g = int(float(inst.alloc["mem_gb"]) * GiB)
        lim = _read_int(scope / "memory.max") or g
        st = _kv(scope / "memory.stat")
        cache = st.get("active_file", 0) + st.get("inactive_file", 0) + st.get("slab_reclaimable", 0)
        hard = max(0, cur - cache)
        pres = None
        tot = _pressure_total(scope / "memory.pressure")
        now = time.time()
        last = self._psi.get(inst.id)
        if tot is not None:
            self._psi[inst.id] = (now, tot)
            if last and now > last[0]:
                pres = min(1.0, max(0.0, (tot - last[1]) / 1e6 / (now - last[0])))
        room = None
        mems = inst.alloc.get("mems") or []
        if mems and nodes:
            total = sum(t for _, t in nodes.values()) or 1
            room = sum(max(0, nodes[n][0] - floor * nodes[n][1] // total) for n in mems if n in nodes)
        return MemMember(inst.id, g, lim, cur, hard, pres, room, self._is_idle(inst, scope, hard, now))

    def _is_idle(self, inst, scope: Path, hard: int, now: float) -> bool:
        """Elastic shrink: idle = under membal_idle_cores of CPU for membal_idle_after_s. Waking
        (CPU above that, or anonymous memory growing by a step) ends it at once."""
        try:
            usec = int(next(l.split()[1] for l in (scope / "cpu.stat").read_text().splitlines()
                            if l.startswith("usage_usec")))
        except (OSError, StopIteration, ValueError):
            return False
        last = self._cpu.get(inst.id)
        self._cpu[inst.id] = (now, usec)
        prev = self.last.get(inst.id)
        busy = (usec - last[1]) / 1e6 / (now - last[0]) if last and now > last[0] else 1.0
        grew = prev is not None and hard > prev.hard + step_of(prev, self.p)
        if busy >= self.s.membal_idle_cores or grew:
            self._idle_since.pop(inst.id, None)
        else:
            self._idle_since.setdefault(inst.id, now)
        since = self._idle_since.get(inst.id)
        idle = since is not None and now - since >= self.s.membal_idle_after_s
        if idle != self.idle.get(inst.id, False):
            self.idle[inst.id] = idle
            self.manager.state.event(inst.id, "mem_idle" if idle else "mem_wake",
                                     "idle: half of the unused guaranteed memory may be lent" if idle
                                     else "busy again: the whole guarantee is reserved again")
        return idle

    def _pin_swap(self, inst, scope: Path) -> None:
        """Instances get no swap (docker --memory-swap = --memory, i.e. memory.swap.max 0).
        runc never tells systemd about that limit, so every `systemctl daemon-reload` (package
        installs, deploys) resets the scope to MemorySwapMax=infinity: the instance could then
        swap onto the host and LXCFS shows it the host's whole swap. Put it back, and record it
        in the scope unit so the next reload keeps it."""
        f = scope / "memory.swap.max"
        try:
            if f.read_text().strip() == "0":
                return
        except OSError:
            return
        try:
            subprocess.run(["systemctl", "set-property", "--runtime", scope.name, "MemorySwapMax=0"],
                           capture_output=True, timeout=10)
            if f.read_text().strip() != "0":
                f.write_text("0")
            self.manager.state.event(inst.id, "swap_pinned", "memory.swap.max reset to 0")
        except (OSError, subprocess.SubprocessError):
            pass

    def _collect(self):
        running = [i for i in self.manager.state.list() if i.running and i.alloc and i.container]
        total = int(self.manager.topo.mem_total_gb * GiB)
        floor = int(self.floor_fn(total / GiB) * GiB)
        nodes = node_available()
        members, insts = [], {}
        for inst in running:
            scope = self._scope(inst)
            if scope:
                self._pin_swap(inst, scope)
            m = self._member(inst, scope, nodes, floor) if scope else None
            if m:
                members.append(m)
                insts[m.id] = inst
        ids = {i.id for i in running}
        for d in (self.limits, self.last, self._psi, self._cpu, self._idle_since, self.idle):
            for k in [k for k in d if k not in ids]:
                d.pop(k, None)
        return members, insts, floor

    # ---- control ------------------------------------------------------------
    def _scope_pids(self, scope: Path) -> list[int]:
        pids = []
        for procs in sorted(set([scope / "cgroup.procs", *scope.glob("**/cgroup.procs")])):
            try:
                pids += [int(x) for x in procs.read_text().split()]
            except (OSError, ValueError):
                pass
        return pids

    def _kill_biggest(self, inst, scope: Path) -> tuple[str, int, int] | None:
        """SIGKILL the process with the most resident anonymous memory in the instance
        (never its init / sshd); return (description, pid, its anonymous bytes)."""
        best = None
        for pid in self._scope_pids(scope):
            try:
                st = dict(l.split(":", 1) for l in Path(f"/proc/{pid}/status").read_text().splitlines() if ":" in l)
                comm = st.get("Name", "").strip()
                nspid = st.get("NSpid", "").split()
                anon = int(st.get("RssAnon", "0 kB").split()[0]) * 1024
                # a tenant can name any process "sshd": the name only protects small processes
                if (nspid and nspid[-1] == "1") or (comm in PROTECTED and anon < PROTECTED_MAX):
                    continue
            except (OSError, ValueError):
                continue
            if best is None or anon > best[0]:
                best = (anon, pid, comm)
        if best is None or best[0] < 64 * MiB:
            return None
        try:
            os.kill(best[1], signal.SIGKILL)
        except OSError:
            return None
        return f"{best[2]} (pid {best[1]}, {best[0] / GiB:.1f} GB)", best[1], best[0]

    def _revoke(self, inst, m: MemMember, scope: Path | None) -> None:
        """Back to the guarantee: kill the biggest processes until usage fits, then lower the limit."""
        g = m.guaranteed
        killed = []
        if scope is not None:
            deadline = time.time() + 20
            while time.time() < deadline:
                cur = _read_int(scope / "memory.current") or 0
                st = _kv(scope / "memory.stat")
                hard = cur - st.get("active_file", 0) - st.get("inactive_file", 0) - st.get("slab_reclaimable", 0)
                if hard + self.p.slack <= g:
                    break
                hit = self._kill_biggest(inst, scope)
                if hit is None:
                    break
                what, pid, anon = hit
                killed.append(what)
                # an exiting process frees its memory over a while: wait until it is gone and
                # most of it is back before judging again, or the next process dies for nothing
                for _ in range(150):
                    time.sleep(0.1)
                    gone = not Path(f"/proc/{pid}").exists()
                    if gone and (_read_int(scope / "memory.current") or 0) <= cur - int(0.9 * anon):
                        break
        cur = (_read_int(scope / "memory.current") or 0) if scope is not None else 0
        st = _kv(scope / "memory.stat") if scope is not None else {}
        hard = max(0, cur - st.get("active_file", 0) - st.get("inactive_file", 0) - st.get("slab_reclaimable", 0))
        new = max(g, hard + self.p.slack)
        mib = -(-new // MiB)
        self.limits[m.id] = mib * MiB
        if mib * MiB == m.limit and not killed:
            return
        docker_ops.docker("update", "--memory", f"{mib}m", "--memory-swap", f"{mib}m", inst.container, timeout=60)
        self.manager.state.event(m.id, "membal_revoked",
                                 f"宿主机内存紧张，借用的内存收回：上限 {m.limit / GiB:.1f} → {mib * MiB / GiB:.1f} GB"
                                 + (f"，结束了占用最多的进程 {'、'.join(killed)}" if killed else ""))

    def _apply(self, inst, m: MemMember, new: int, revoked: bool, scope: Path | None = None) -> None:
        if revoked:
            self._revoke(inst, m, scope)
            return
        new = max(new, min(m.limit, m.hard + self.p.slack))    # lowering never cuts into hard memory
        if new == m.limit:
            self.limits[m.id] = new
            return
        mib = max(1, new // MiB)
        docker_ops.docker("update", "--memory", f"{mib}m", "--memory-swap", f"{mib}m", inst.container, timeout=60)
        self.limits[m.id] = mib * MiB
        g = m.guaranteed
        if (m.limit > g) != (new > g):
            self.manager.state.event(m.id, "balloon_mem",
                                     f"borrowing {(new - g) / GiB:.1f} GB" if new > g else "returned borrowed memory")

    def _run(self, revoke_need: int = 0) -> list[str]:
        members, insts, floor = self._collect()
        lim, revoked = plan_mem(members, host_available(), floor, int(self.s.membal_margin_gb * GiB),
                                self.p, revoke_need)
        for m in members:
            self.last[m.id] = m
            try:
                self._apply(insts[m.id], m, lim[m.id], m.id in revoked,
                            self._scope(insts[m.id]) if m.id in revoked else None)
            except docker_ops.DockerError as e:
                self.manager.state.event(m.id, "membal_apply_failed", str(e)[:300])
        return revoked

    def tick(self) -> None:
        with self.lock:
            self._run()

    def make_room(self, need_gb: float) -> list[str]:
        """Called before a new instance takes `need_gb` of guaranteed memory."""
        if not self.s.membal_enabled:
            return []
        with self.lock:
            return self._run(int(need_gb * GiB))

    def revoke_biggest(self) -> str | None:
        """Guard hook: drop the biggest loan in use back to G now."""
        with self.lock:
            members, insts, _ = self._collect()
            cands = [m for m in members if m.limit > m.guaranteed and m.current > m.guaranteed]
            if not cands:
                return None
            m = max(cands, key=lambda m: m.current - m.guaranteed)
            try:
                self._apply(insts[m.id], m, m.guaranteed, m.hard > m.guaranteed, self._scope(insts[m.id]))
            except docker_ops.DockerError:
                return None
            return m.id

    def loans_in_use(self) -> list[dict]:
        """Instances using memory beyond their guarantee, biggest first (for the guard's order)."""
        out = [(m.current - m.guaranteed, m) for m in self.last.values()
               if self.limits.get(m.id, m.limit) > m.guaranteed and m.current > m.guaranteed]
        return [{"id": m.id, "gb": round(x / GiB, 1)} for x, m in sorted(out, key=lambda t: -t[0])]

    def view(self, iid: str) -> dict | None:
        m = self.last.get(iid)
        if m is None:
            return None
        lim = self.limits.get(iid, m.limit)
        return {"mem_guaranteed_gb": round(m.guaranteed / GiB, 1), "mem_limit_gb": round(lim / GiB, 1),
                "mem_borrowed_gb": round(max(0, lim - m.guaranteed) / GiB, 1),
                "mem_used_gb": round(m.current / GiB, 2), "mem_hard_gb": round(m.hard / GiB, 2),
                "mem_wait_pct": None if m.pressure is None else round(100 * m.pressure, 1),
                "mem_idle": m.idle,
                "mem_idle_lendable_gb": round(max(0, lim - m.current) * (1 - self.p.idle_keep_frac) / GiB, 1) if m.idle else 0}
