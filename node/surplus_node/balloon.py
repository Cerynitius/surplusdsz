"""CPU balloon (core scheduling): lend idle threads to instances that are starved of CPU.

Every running instance keeps its guaranteed threads G (its allocation; billing
only counts G). On top of that the balloon gives starved instances extra threads B:

  lendable = host threads nobody was allocated
           + threads of instances that have been idle for a while
             (the lender keeps its first `keep` threads, rounded up to whole
             physical cores, so its shell stays snappy)

  borrower = an instance using >= busy_frac of everything it has now (G + B)
             AND whose tasks are queueing for CPU (cgroup cpu.pressure "some"
             >= hungry_pressure). A job that already has one thread per CPU gains
             nothing from more CPUs, so it is not given any.

Rules that keep tenants out of each other's way:
  * Physical cores, not threads: lenders lend whole cores, borrowers take both
    hyperthreads of a core together, and a borrower is never put on the SMT
    sibling of a thread another tenant is actively using (that would slow the
    owner of a guaranteed thread down by about a third).
  * Same NUMA node first, unallocated threads before lent ones.
  * While an instance holds borrowed threads its cgroup cpu.weight drops to
    `borrower_weight`, so on a lent thread the owner wins at once (~80 % of the
    thread) instead of sharing 50/50 until the next tick takes it back.
  * A lender that wakes up gets its threads back in the same tick; the node
    calls release() before it hands threads to a new instance.
  * A borrower whose queue is gone and that leaves >= step threads unused gives a
    step back each tick.

Cpusets are applied with `docker update` and checked against the live cgroup
every tick, so a start / resize that reset them is noticed and fixed.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from surplus_node import docker_ops, vcpu
from surplus_node.topology import format_cpulist, parse_cpulist


@dataclass
class Member:
    """What the planner needs to know about one running instance."""
    id: str
    guaranteed: list[int]
    busy_cores: float                 # CPU time used per second, in threads (1.0 = one thread)
    idle_ticks: int                   # consecutive ticks below the idle threshold
    borrowed: list[int] = field(default_factory=list)
    pressure: float | None = None     # share of time some task waited for CPU (0..1); None = unknown


@dataclass
class Params:
    idle_ticks: int = 5               # ticks idle before an instance lends
    idle_cores: float = 0.2           # below this (threads busy) counts as idle
    wake_cores: float = 0.5           # a lender above this takes its threads back at once
    busy_frac: float = 0.85           # borrower: busy >= this share of G + B ...
    hungry_pressure: float = 0.10     # ... and tasks waited for CPU >= this share of the time
    max_factor: float = 1.0           # B <= max_factor * |G|
    keep: int = 2                     # threads a lender never lends (rounded up to whole cores)
    step: int = 4                     # threads gained / returned per tick


def _identity_core(c: int) -> tuple[int, ...]:
    return (c,)


def kept_threads(guaranteed: list[int], keep: int, siblings) -> set[int]:
    """The lender's first `keep` threads, rounded up to whole physical cores."""
    kept: set[int] = set()
    mine = set(guaranteed)
    for c in sorted(guaranteed):
        if len(kept) >= keep:
            break
        kept.update(t for t in siblings(c) if t in mine)
    return kept


def plan(members: list[Member], free: list[int], node_of, p: Params,
         siblings=_identity_core, no_lend: set[int] | frozenset = frozenset()) -> dict[str, list[int]]:
    """New borrowed set for every member (pure: no IO).

    `siblings(c)` gives every hardware thread of c's physical core (c included)."""
    by_id = {m.id: m for m in members}
    free_set = set(free)
    lending = {m.id for m in members if m.idle_ticks >= p.idle_ticks and m.busy_cores < p.wake_cores}
    # threads each idle lender offers; awake lenders offer nothing
    offered: dict[int, str] = {}
    for m in members:
        if m.id in lending:
            kept = kept_threads(m.guaranteed, p.keep, siblings)
            for c in m.guaranteed:
                if c not in kept and c not in no_lend:     # no_lend: elastic-CPU loans
                    offered[c] = m.id
    guaranteed_owner = {c: m.id for m in members for c in m.guaranteed}

    def sibling_clash(c: int, mid: str) -> bool:
        """c shares a physical core with a thread another tenant uses as its own right now."""
        for s in siblings(c):
            owner = guaranteed_owner.get(s)
            if s != c and owner is not None and owner != mid and offered.get(s) != owner:
                return True
        return False

    def is_hungry(m: Member, have: int) -> bool:
        if m.busy_cores < p.busy_frac * have:
            return False
        return m.pressure is None or m.pressure >= p.hungry_pressure

    new: dict[str, list[int]] = {}
    taken: set[int] = set()
    # 1. keep what is still lendable, drop what its owner wants back, what became someone's G,
    #    and what now sits next to another tenant's busy thread
    for m in members:
        keep = [c for c in m.borrowed
                if c not in taken and c not in m.guaranteed
                and (c in free_set or offered.get(c) not in (None, m.id))
                and not sibling_clash(c, m.id)]
        # a borrower with no queue left and >= step threads unused returns a step, whole cores last-in first
        have = len(m.guaranteed) + len(keep)
        calm = m.pressure is not None and m.pressure < p.hungry_pressure / 2
        # (a loan smaller than a step goes back once one thread more than the loan sits unused:
        #  12-13 a 2-thread instance holding 2 borrowed threads never had 4 unused and kept them)
        if keep and (have - m.busy_cores >= min(p.step, len(keep) + 1)) and (calm or m.busy_cores < 0.5 * have):
            keep.sort(key=lambda c: (min(siblings(c)), c))      # drop whole cores
            keep = keep[:-p.step] if len(keep) > p.step else []
        new[m.id] = keep
        taken.update(keep)

    # 2. hand out more to starved members, most starved first
    hungry = sorted(
        (m for m in members if is_hungry(m, len(m.guaranteed) + len(new[m.id]))),
        key=lambda m: (-(m.pressure or 0.0), -(m.busy_cores / max(1, len(m.guaranteed) + len(new[m.id])))))
    pool = {c for c in free_set | set(offered) if c not in taken}
    for m in hungry:
        room = int(p.max_factor * len(m.guaranteed)) - len(new[m.id])
        want = min(p.step, room)
        if want <= 0:
            continue
        home = {node_of(c) for c in m.guaranteed}
        mine = set(m.guaranteed) | set(new[m.id])

        def pair_class(c: int) -> int:
            sib = [s for s in siblings(c) if s != c]
            if all(s in mine for s in sib):
                return 0          # completes a core this instance already has
            if all(s in mine or (s in pool and s not in taken) for s in sib):
                return 1          # whole free core
            return 2              # sibling is someone's idle (lent) thread or a host thread

        cands = [c for c in pool
                 if c not in taken and guaranteed_owner.get(c) != m.id and not sibling_clash(c, m.id)]
        # unallocated before lent (lent ones are revocable), own NUMA node first,
        # then whole cores, keeping the two threads of a core next to each other
        cands.sort(key=lambda c: (c not in free_set, node_of(c) not in home, pair_class(c),
                                  min(siblings(c)), c))
        got = cands[:want]
        new[m.id] = new[m.id] + got
        taken.update(got)
    return {mid: sorted(v) for mid, v in new.items() if mid in by_id}


def _scope(cid: str) -> Path | None:
    for p in Path("/sys/fs/cgroup").glob(f"**/docker-{cid}.scope"):
        return p
    return None


def _pressure_total(path: Path) -> int | None:
    """Cumulative 'some' stall time (µs) from a cgroup *.pressure file."""
    try:
        for line in path.read_text().splitlines():
            if line.startswith("some"):
                return int(line.rsplit("total=", 1)[1])
    except (OSError, IndexError, ValueError):
        pass
    return None


class Balloon:
    def __init__(self, manager, settings):
        self.manager = manager
        self.s = settings
        self.p = Params(idle_ticks=settings.balloon_idle_ticks, max_factor=settings.balloon_max_factor,
                        keep=settings.balloon_keep_threads, step=settings.balloon_step,
                        hungry_pressure=settings.balloon_hungry_pressure)
        self.lock = threading.Lock()
        self.borrowed: dict[str, list[int]] = {}
        self.idle: dict[str, int] = {}
        self.busy: dict[str, float] = {}
        self.pressure: dict[str, float | None] = {}
        self._cpu: dict[str, tuple[float, int, int | None]] = {}   # iid -> (ts, usage_usec, psi_some_usec)
        self._scopes: dict[str, Path] = {}
        self.idle_since: dict[str, float] = {}    # elastic CPU: below idle_cores since
        self.squeezed: dict[str, float] = {}      # iid -> cpu.max cap (cores) while an owner of its loaned threads is busy
        self._sib: dict[int, tuple[int, ...]] = {
            t: tuple(c.threads) for cores in manager.topo.nodes.values() for c in cores for t in c.threads}
        self._stop = threading.Event()

    def siblings(self, c: int) -> tuple[int, ...]:
        return self._sib.get(c, (c,))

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

    def _measure(self, iid: str, scope: Path) -> tuple[float | None, float | None]:
        """(busy threads, share of time some task waited for CPU) since the last tick."""
        try:
            usec = int(next(l.split()[1] for l in (scope / "cpu.stat").read_text().splitlines()
                            if l.startswith("usage_usec")))
        except (OSError, StopIteration, ValueError):
            return None, None
        stall = _pressure_total(scope / "cpu.pressure")
        now = time.time()
        last = self._cpu.get(iid)
        self._cpu[iid] = (now, usec, stall)
        if not last or now <= last[0]:
            return None, None
        dt = now - last[0]
        busy = (usec - last[1]) / 1e6 / dt
        pres = None
        if stall is not None and last[2] is not None:
            pres = min(1.0, max(0.0, (stall - last[2]) / 1e6 / dt))
        return busy, pres

    # ---- control ------------------------------------------------------------
    def _apply(self, scope: Path | None, container: str, cpus: list[int], borrowing: bool,
               cap: float | None = None) -> None:
        """cap: cpu.max in cores (elastic CPU, yielding to a busy owner); None = no cap."""
        want = format_cpulist(sorted(cpus))
        try:
            live = (scope / "cpuset.cpus").read_text().strip() if scope else None
        except OSError:
            live = None
        if live is None or parse_cpulist(live) != sorted(cpus):
            docker_ops.docker("update", "--cpuset-cpus", want, container, timeout=30)
        # also after a node restart: the instance's /sys/devices/system/cpu follows the cpuset
        try:
            vcpu.sync(container, cpus, scope=scope)
        except OSError:
            pass
        if scope is not None:
            weight = str(self.s.balloon_borrower_weight if borrowing or cap is not None else 100)
            f = scope / "cpu.weight"
            try:
                if f.read_text().strip() != weight:
                    f.write_text(weight)
            except OSError:
                pass
            want_max = (f"{max(1000, int(cap * docker_ops.CPU_PERIOD_US))} {docker_ops.CPU_PERIOD_US}"
                        if cap is not None else f"max {docker_ops.CPU_PERIOD_US}")
            f = scope / "cpu.max"
            try:
                if f.read_text().strip() != want_max:
                    f.write_text(want_max)
            except OSError:
                pass

    def release(self, cpus: list[int]) -> None:
        """Take these threads (and their SMT siblings) back from every borrower now
        (called before they are allocated)."""
        cpus = {s for c in cpus for s in self.siblings(c)}
        with self.lock:
            for inst in self.manager.state.list():
                b = self.borrowed.get(inst.id)
                if not b or not cpus.intersection(b) or not inst.running or not inst.alloc:
                    continue
                self.borrowed[inst.id] = [c for c in b if c not in cpus]
                try:
                    self._apply(self._scopes.get(inst.id), inst.container,
                                inst.alloc["cpus"] + self.borrowed[inst.id], bool(self.borrowed[inst.id]),
                                self.squeezed.get(inst.id))
                except docker_ops.DockerError:
                    pass

    # ---- elastic CPU ------------------------------------------------------------
    def idle_threads(self) -> set[int]:
        """Whole cores of whole-core instances idle for cpu_idle_after_s (they keep their first
        balloon_keep_threads, rounded up to whole cores) that are not loaned out already: a new
        instance may be placed there when free whole cores run out."""
        now = time.time()
        allocs = [i.alloc for i in self.manager.state.list() if i.running and i.alloc]
        loaned = {c for a in allocs for c in (a.get("loaned") or [])}
        out: set[int] = set()
        for inst in self.manager.state.list():
            a = inst.alloc
            if not (inst.running and a) or a.get("cpu_quota") is not None or a.get("loaned"):
                continue
            since = self.idle_since.get(inst.id)
            if since is None or now - since < self.s.cpu_idle_after_s:
                continue
            # held, not cpus: an odd instance's spare thread makes its last core whole (and idle)
            own = [c for c in (a.get("hold") or a["cpus"]) if c not in loaned]
            kept = kept_threads(own, self.p.keep, self.siblings)
            out |= {c for c in own if c not in kept}
        # whole cores only
        return {c for c in out if all(s in out for s in self.siblings(c))}

    def _elastic(self, running: list, busy: dict[str, float]) -> None:
        """Instances holding loaned threads: drop loans whose owner is gone; when an owner is busy
        again, move off its threads to free whole cores, or (none free) yield by cpu.weight."""
        owners: dict[int, str] = {}
        for inst in running:
            # held, not cpus: an odd instance's spare thread is its own (it may have been placed on)
            for c in (inst.alloc.get("hold") or inst.alloc["cpus"]):
                if c not in (inst.alloc.get("loaned") or []):
                    owners[c] = inst.id
        # every running instance, fractional ones included (their whole core is theirs)
        held = {c for a in self.manager.running_allocs() for c in a.held}
        for inst in running:
            loaned = list(inst.alloc.get("loaned") or [])
            if not loaned:
                self.squeezed.pop(inst.id, None)
                continue
            gone = [c for c in loaned if c not in owners]
            awake = [c for c in loaned if c in owners and busy.get(owners[c], 0.0) >= self.p.wake_cores]
            if not gone and not awake:
                if self.squeezed.pop(inst.id, None) is not None:
                    self.manager.state.event(inst.id, "cpu_unsqueezed", "owner idle again")
                continue
            alloc = dict(inst.alloc)
            loaned = [c for c in loaned if c not in gone]
            if awake:
                want = sorted({s for c in awake for s in self.siblings(c)} & set(alloc["cpus"]))
                free_cores = []
                for node in sorted(self.manager.topo.nodes, key=lambda n: n not in alloc["mems"]):
                    for core in self.manager.topo.nodes[node]:
                        if all(t in self.manager.alloc.cpu_allocatable and t not in held for t in core.threads):
                            free_cores.append(list(core.threads))
                whole = []
                for core in free_cores:
                    if len(whole) >= len(want):
                        break
                    whole += core
                if len(whole) >= len(want):
                    new = whole[:len(want)]       # an odd count leaves the last core's spare thread empty
                    alloc["cpus"] = sorted([c for c in alloc["cpus"] if c not in want] + new)
                    alloc["mems"] = sorted({self.manager.topo.node_of(c) for c in alloc["cpus"]})
                    gone_cores = {s for c in want for s in self.siblings(c)}
                    if alloc.get("hold"):         # odd request: it holds whole cores
                        alloc["hold"] = sorted((set(alloc["hold"]) - gone_cores) | set(whole))
                    loaned = [c for c in loaned if c not in gone_cores]
                    held |= set(whole)
                    self.squeezed.pop(inst.id, None)        # cap goes; recomputed next tick if still needed
                    try:
                        docker_ops.docker("update", "--cpuset-mems", ",".join(map(str, alloc["mems"])),
                                          "--cpuset-cpus", format_cpulist(alloc["cpus"]), inst.container, timeout=30)
                    except docker_ops.DockerError as e:
                        self.manager.state.event(inst.id, "cpu_move_failed", str(e)[:300])
                        continue
                    self.manager.state.event(inst.id, "cpu_moved",
                                             f"owner of {len(want)} loaned threads is busy: moved to free cores")
                else:
                    cap = round(len(alloc["cpus"]) - len(want) * (1 - self.s.cpu_squeezed_share), 2)
                    if self.squeezed.get(inst.id) != cap:
                        if inst.id not in self.squeezed:
                            self.manager.state.event(inst.id, "cpu_squeezed",
                                                     f"owner of {len(want)} loaned threads is busy and no free core: "
                                                     f"capped at {cap} CPUs until one frees up")
                        self.squeezed[inst.id] = cap
            alloc["loaned"] = loaned
            if not loaned:
                self.squeezed.pop(inst.id, None)
            if self.manager.state.update_alloc(inst.id, inst.container, alloc):
                inst.alloc = alloc

    def tick(self) -> None:
        with self.lock:
            running = [i for i in self.manager.state.list() if i.running and i.alloc and i.container]
            members, scopes = [], {}
            # fractional-CPU instances (a quota on a shared core) neither lend nor borrow; their
            # whole core is still off limits to borrowers
            shared_held = {c for i in running if i.alloc.get("cpu_quota") is not None for c in (i.alloc.get("hold") or i.alloc["cpus"])}
            running = [i for i in running if i.alloc.get("cpu_quota") is None]
            for inst in running:
                scope = self._scope_of(inst.id, inst.container)
                scopes[inst.id] = scope
                busy, pres = self._measure(inst.id, scope) if scope else (None, None)
                if busy is None:
                    busy, pres = self.busy.get(inst.id, 0.0), self.pressure.get(inst.id)
                self.busy[inst.id] = busy
                self.pressure[inst.id] = pres
                self.idle[inst.id] = self.idle.get(inst.id, 0) + 1 if busy < self.p.idle_cores else 0
                if busy < self.p.idle_cores:
                    self.idle_since.setdefault(inst.id, time.time())
                else:
                    self.idle_since.pop(inst.id, None)
                members.append(Member(inst.id, list(inst.alloc["cpus"]), busy, self.idle[inst.id],
                                      list(self.borrowed.get(inst.id, [])), pres))
            ids = {m.id for m in members}
            for d in (self.borrowed, self.idle, self.busy, self.pressure, self._cpu, self._scopes,
                      self.idle_since, self.squeezed):
                for k in [k for k in d if k not in ids]:
                    d.pop(k, None)
            # elastic CPU: new instances on idle owners' cores move off (or yield) once owners wake.
            # Moves pick free cores, so they run under the manager lock that start() allocates
            # under (never two instances on one core); if a start is busy, try again next tick.
            # Non-blocking: start() holds the manager lock and then calls release() (balloon lock).
            if self.manager.lock.acquire(blocking=False):
                try:
                    fresh = {i.id: i for i in self.manager.state.list()}
                    for inst in running:
                        f = fresh.get(inst.id)
                        if f is not None and f.running and f.container == inst.container:
                            inst.alloc = f.alloc
                    self._elastic(running, self.busy)
                finally:
                    self.manager.lock.release()
            by_id = {i.id: i for i in running}
            for m in members:
                m.guaranteed = list(by_id[m.id].alloc["cpus"])
            no_lend = {c for i in running for c in (i.alloc.get("loaned") or [])}
            allocated = {c for m in members for c in m.guaranteed} | shared_held
            free = [c for c in self.manager.alloc.cpu_allocatable if c not in allocated]
            new = plan(members, free, self.manager.topo.node_of, self.p, self.siblings, no_lend)
            for inst in running:
                b = new.get(inst.id, [])
                if bool(b) != bool(self.borrowed.get(inst.id)):
                    self.manager.state.event(inst.id, "balloon_cpu",
                                             f"borrowing {len(b)} threads" if b else "returned all borrowed threads")
                self.borrowed[inst.id] = b
                try:
                    self._apply(scopes[inst.id], inst.container, list(inst.alloc["cpus"]) + b,
                                bool(b), self.squeezed.get(inst.id))
                except docker_ops.DockerError as e:
                    self.manager.state.event(inst.id, "balloon_apply_failed", str(e)[:300])

    def view(self, iid: str) -> dict | None:
        b = self.borrowed.get(iid)
        if b is None:
            return None
        lent = 0
        mine = None
        mine_held: set[int] = set()
        for inst in self.manager.state.list():
            if inst.id == iid and inst.alloc:
                mine = set(inst.alloc["cpus"])
                mine_held = set(inst.alloc.get("hold") or inst.alloc["cpus"])
        loaned_out = 0
        my_loaned: list[int] = []
        if mine:
            lent = sum(1 for other, cs in self.borrowed.items() if other != iid for c in cs if c in mine)
            for inst in self.manager.state.list():
                if inst.running and inst.alloc:
                    ln = inst.alloc.get("loaned") or []
                    if inst.id == iid:
                        my_loaned = ln
                    else:
                        loaned_out += sum(1 for c in ln if c in mine_held)
        pres = self.pressure.get(iid)
        since = self.idle_since.get(iid)
        return {"borrowed_threads": len(b), "lent_threads": lent,
                "cpu_loaned_out": loaned_out,                 # my idle cores given to a newer instance
                "cpu_on_loan": len(my_loaned),                # my cores that belong to an idle instance
                "cpu_squeezed": iid in self.squeezed,
                "cpu_squeezed_cap": self.squeezed.get(iid),
                "cpu_idle_s": round(time.time() - since) if since else 0,
                "busy_threads": round(self.busy.get(iid, 0.0), 2),
                "cpu_wait_pct": None if pres is None else round(100 * pres, 1)}
