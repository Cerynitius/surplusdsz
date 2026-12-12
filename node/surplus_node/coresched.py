"""Linux core scheduling: tasks of different instances never run on the two
hyperthreads of one physical core at the same time.

On CPUs that report MDS / MMIO / TAA as "SMT vulnerable" a process can read data
another process leaves in core-internal buffers while both run on sibling threads.
Instances get whole cores (allocator.py), but borrowed threads, the host's own
processes and any leftover split core could still pair two tenants. Core scheduling
closes that: each instance gets its own cookie, and the kernel only co-schedules
tasks with equal cookies on a core (else the sibling idles).

The cookie is created on the container's init and pushed to every process in its
cgroup. Children inherit it on fork; processes started from outside (docker exec)
are tagged by the next sweep, a couple of seconds later.

All prctl calls run on this module's own OS thread: SHARE_FROM changes the cookie of
the calling thread.
"""

from __future__ import annotations

import ctypes
import errno
import threading
from pathlib import Path

PR_SCHED_CORE = 62
GET, CREATE, SHARE_TO, SHARE_FROM = 0, 1, 2, 3
PIDTYPE_PID, PIDTYPE_TGID = 0, 1

_libc = ctypes.CDLL(None, use_errno=True)
_libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]


class CoreSchedError(OSError):
    pass


def _prctl(op: int, pid: int, typ: int, ptr: int = 0) -> None:
    if _libc.prctl(PR_SCHED_CORE, op, pid, typ, ptr) != 0:
        e = ctypes.get_errno()
        raise CoreSchedError(e, f"prctl(PR_SCHED_CORE, {op}, {pid}): {errno.errorcode.get(e, e)}")


def cookie(pid: int) -> int:
    c = ctypes.c_ulong(0)
    _prctl(GET, pid, PIDTYPE_PID, ctypes.addressof(c))
    return c.value


def supported() -> bool:
    try:
        cookie(0)          # pid 0 = this thread
        return True
    except CoreSchedError:
        return False


def scope_pids(scope: Path) -> list[int]:
    pids: list[int] = []
    for procs in sorted(set([scope / "cgroup.procs", *scope.glob("**/cgroup.procs")])):
        try:
            pids += [int(x) for x in procs.read_text().split()]
        except (OSError, ValueError):
            pass
    return pids


def init_pid(pids: list[int]) -> int | None:
    """The container's init: the process that is pid 1 in its own namespace."""
    for pid in pids:
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("NSpid:") and line.split()[-1] == "1":
                    return pid
        except OSError:
            continue
    return None


def tag_scope(scope: Path) -> int:
    """Give every process in the container the container's cookie; returns how many changed.
    Must run on the CoreSched thread."""
    pids = scope_pids(scope)
    init = init_pid(pids)
    if init is None:
        return 0
    if cookie(init) == 0:
        _prctl(CREATE, init, PIDTYPE_TGID)
    want = cookie(init)
    joined = False
    changed = 0
    for pid in pids:
        try:
            if cookie(pid) == want:
                continue
            if not joined:
                _prctl(SHARE_FROM, init, PIDTYPE_PID)   # this thread takes the instance's cookie
                joined = True
            _prctl(SHARE_TO, pid, PIDTYPE_TGID)
            changed += 1
        except CoreSchedError as e:
            if e.errno != errno.ESRCH:                  # exited meanwhile: fine
                raise
    return changed


class CoreSched:
    def __init__(self, manager, settings):
        self.manager = manager
        self.s = settings
        self.ok: bool | None = None
        self.tagged: dict[str, int] = {}
        self._stop = threading.Event()

    def start(self) -> None:
        if self.s.coresched_enabled:
            threading.Thread(target=self._loop, daemon=True, name="coresched").start()

    def _loop(self) -> None:
        self.ok = supported()
        if not self.ok:
            self.manager.state.event(None, "coresched_unsupported", "kernel has no core scheduling (CONFIG_SCHED_CORE)")
            return
        while not self._stop.wait(self.s.coresched_interval_s):
            try:
                self.tick()
            except Exception as e:
                self.manager.state.event(None, "coresched_error", repr(e)[:500])

    def tick(self) -> None:
        b = getattr(self.manager, "balloon", None)
        running = [i for i in self.manager.state.list() if i.running and i.container]
        for inst in running:
            scope = b._scope_of(inst.id, inst.container) if b is not None else None
            if scope is None:
                continue
            try:
                n = tag_scope(scope)
            except CoreSchedError as e:
                self.manager.state.event(inst.id, "coresched_failed", str(e)[:300])
                continue
            self.tagged[inst.id] = self.tagged.get(inst.id, 0) + n
        for k in [k for k in self.tagged if k not in {i.id for i in running}]:
            self.tagged.pop(k, None)
