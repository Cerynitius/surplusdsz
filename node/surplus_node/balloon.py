"""CPU balloon: lend idle threads to instances that are using all of theirs.

Every running instance keeps its guaranteed threads G (its allocation; billing
only counts G). On top of that the balloon gives busy instances extra threads B:

  lendable = host threads nobody was allocated
           + threads of instances that have been idle for a while
             (the lender keeps `keep` threads of its own so its shell stays snappy)

  borrower = an instance using >= busy_frac of everything it has now (G + B)

Each tick (a few seconds) a borrower grows by at most `step` threads, up to
max_factor x |G|, preferring threads on its own NUMA node; a lent thread goes to
one borrower at a time. A lender that wakes up gets its threads back in the same
tick, and the node calls release() before it hands threads to a new instance, so
a guaranteed thread is never shared for longer than one tick. Borrowers that no
longer fill what they have give threads back a step at a time.

The cpuset is applied with `docker update` and checked against the live cgroup
every tick, so a start / resize that reset it is noticed and fixed.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from surplus_node import docker_ops
from surplus_node.topology import format_cpulist, parse_cpulist


@dataclass
class Member:
    """What the planner needs to know about one running instance."""
    id: str
    guaranteed: list[int]
    busy_cores: float                 # CPU time used per second, in threads (1.0 = one thread)
    idle_ticks: int                   # consecutive ticks below the idle threshold
    borrowed: list[int] = field(default_factory=list)


@dataclass
class Params:
    idle_ticks: int = 5               # ticks idle before an instance lends
    idle_cores: float = 0.2           # below this (threads busy) counts as idle
    wake_cores: float = 0.5           # a lender above this takes its threads back at once
    busy_frac: float = 0.85           # borrower: busy >= this share of G + B
    shrink_frac: float = 0.5          # borrower below this share of G + B gives a step back
    max_factor: float = 1.0           # B <= max_factor * |G|
    keep: int = 2                     # threads a lender never lends
    step: int = 4                     # threads gained / returned per tick


def plan(members: list[Member], free: list[int], node_of, p: Params) -> dict[str, list[int]]:
    """New borrowed set for every member (pure: no IO)."""
    by_id = {m.id: m for m in members}
    # threads each idle lender offers; awake lenders offer nothing
    offered: dict[int, str] = {}
    for m in members:
        if m.idle_ticks >= p.idle_ticks and m.busy_cores < p.wake_cores:
            for c in sorted(m.guaranteed)[p.keep:]:
                offered[c] = m.id
    guaranteed_owner = {c: m.id for m in members for c in m.guaranteed}

    new: dict[str, list[int]] = {}
    taken: set[int] = set()
    # 1. keep what is still lendable, drop what its owner wants back or that became someone's G
    for m in members:
        keep = [c for c in m.borrowed
                if c not in taken and c not in m.guaranteed
                and (c in free or offered.get(c) not in (None, m.id))]
        # a borrower that no longer fills what it has returns a step
        have = len(m.guaranteed) + len(keep)
        if keep and m.busy_cores < p.shrink_frac * have:
            keep = keep[:-p.step] if len(keep) > p.step else []
        new[m.id] = keep
        taken.update(keep)

    # 2. hand out more to members filling everything they have, hungriest first
    hungry = sorted(
        (m for m in members
         if m.busy_cores >= p.busy_frac * (len(m.guaranteed) + len(new[m.id]))),
        key=lambda m: -(m.busy_cores / max(1, len(m.guaranteed) + len(new[m.id]))))
    pool = [c for c in sorted(set(free) | set(offered)) if c not in taken]
    for m in hungry:
        room = int(p.max_factor * len(m.guaranteed)) - len(new[m.id])
        want = min(p.step, room)
        if want <= 0:
            continue
        home = {node_of(c) for c in m.guaranteed}
        # free threads before lent ones, own NUMA node before others
        cands = sorted((c for c in pool if c not in taken and guaranteed_owner.get(c) != m.id),
                       key=lambda c: (c not in free, node_of(c) not in home, c))
        got = cands[:want]
        new[m.id] = new[m.id] + got
        taken.update(got)
    return {mid: sorted(v) for mid, v in new.items() if mid in by_id}


def _scope(cid: str) -> Path | None:
    for p in Path("/sys/fs/cgroup").glob(f"**/docker-{cid}.scope"):
        return p
    return None


class Balloon:
    def __init__(self, manager, settings):
        self.manager = manager
        self.s = settings
        self.p = Params(idle_ticks=settings.balloon_idle_ticks, max_factor=settings.balloon_max_factor,
                        keep=settings.balloon_keep_threads, step=settings.balloon_step)
        self.lock = threading.Lock()
        self.borrowed: dict[str, list[int]] = {}
        self.idle: dict[str, int] = {}
        self.busy: dict[str, float] = {}
        self._cpu: dict[str, tuple[float, int]] = {}      # iid -> (ts, usage_usec)
        self._scopes: dict[str, Path] = {}
        self._stop = threading.Event()

    def start(self) -> None:
        if self.s.balloon_enabled:
            threading.Thread(target=self._loop, daemon=True, name="balloon").start()

    def _loop(self) -> None:
        while not self._stop.wait(self.s.balloon_interval_s):
            try:
                self.tick()
            except Exception as e:
                self.manager.state.event(None, "balloon_error", repr(e)[:500])

    # ---- measurement ------------------------------------------------------
    def _scope_of(self, iid: str, container: str) -> Path | None:
        p = self._scopes.get(iid)
        if p is None or not p.exists():
            cid = next((c for c, i in docker_ops.container_ids().items() if i == iid), None)
            p = _scope(cid) if cid else None
            if p:
                self._scopes[iid] = p
        return p

    def _busy_cores(self, iid: str, scope: Path) -> float | None:
        try:
            usec = int(next(l.split()[1] for l in (scope / "cpu.stat").read_text().splitlines()
                            if l.startswith("usage_usec")))
        except (OSError, StopIteration, ValueError):
            return None
        now = time.time()
        last = self._cpu.get(iid)
        self._cpu[iid] = (now, usec)
        if not last or now <= last[0]:
            return None
        return (usec - last[1]) / 1e6 / (now - last[0])

    # ---- control ------------------------------------------------------------
    def _apply(self, scope: Path | None, container: str, cpus: list[int]) -> None:
        want = format_cpulist(sorted(cpus))
        try:
            live = (scope / "cpuset.cpus").read_text().strip() if scope else None
        except OSError:
            live = None
        if live is not None and parse_cpulist(live) == sorted(cpus):
            return
        docker_ops.docker("update", "--cpuset-cpus", want, container, timeout=30)

    def release(self, cpus: list[int]) -> None:
        """Take these threads back from every borrower now (called before they are allocated)."""
        cpus = set(cpus)
        with self.lock:
            for inst in self.manager.state.list():
                b = self.borrowed.get(inst.id)
                if not b or not cpus.intersection(b) or not inst.running or not inst.alloc:
                    continue
                self.borrowed[inst.id] = [c for c in b if c not in cpus]
                try:
                    self._apply(self._scopes.get(inst.id), inst.container,
                                inst.alloc["cpus"] + self.borrowed[inst.id])
                except docker_ops.DockerError:
                    pass

    def tick(self) -> None:
        with self.lock:
            running = [i for i in self.manager.state.list() if i.running and i.alloc and i.container]
            members, scopes = [], {}
            for inst in running:
                scope = self._scope_of(inst.id, inst.container)
                scopes[inst.id] = scope
                busy = self._busy_cores(inst.id, scope) if scope else None
                if busy is None:
                    busy = self.busy.get(inst.id, 0.0)
                self.busy[inst.id] = busy
                self.idle[inst.id] = self.idle.get(inst.id, 0) + 1 if busy < self.p.idle_cores else 0
                members.append(Member(inst.id, list(inst.alloc["cpus"]), busy, self.idle[inst.id],
                                      list(self.borrowed.get(inst.id, []))))
            ids = {m.id for m in members}
            for d in (self.borrowed, self.idle, self.busy, self._cpu, self._scopes):
                for k in [k for k in d if k not in ids]:
                    d.pop(k, None)
            allocated = {c for m in members for c in m.guaranteed}
            free = [c for c in self.manager.alloc.cpu_allocatable if c not in allocated]
            new = plan(members, free, self.manager.topo.node_of, self.p)
            for inst in running:
                b = new.get(inst.id, [])
                self.borrowed[inst.id] = b
                try:
                    self._apply(scopes[inst.id], inst.container, list(inst.alloc["cpus"]) + b)
                except docker_ops.DockerError as e:
                    self.manager.state.event(inst.id, "balloon_apply_failed", str(e)[:300])

    def view(self, iid: str) -> dict | None:
        b = self.borrowed.get(iid)
        if b is None:
            return None
        lent = 0
        mine = None
        for inst in self.manager.state.list():
            if inst.id == iid and inst.alloc:
                mine = set(inst.alloc["cpus"])
        if mine:
            lent = sum(1 for other, cs in self.borrowed.items() if other != iid for c in cs if c in mine)
        return {"borrowed_threads": len(b), "lent_threads": lent,
                "busy_threads": round(self.busy.get(iid, 0.0), 2)}
