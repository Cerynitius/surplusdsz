"""Shedding order and trigger of the overload guard, with docker and /proc faked."""

from collections import deque
from types import SimpleNamespace as NS

import pytest

from surplus_node import guard as G
from surplus_node.monitor import Sample


class FakeState:
    def __init__(self, insts):
        self.insts = insts
        self.events = []

    def list(self):
        return self.insts

    def event(self, iid, kind, detail=""):
        self.events.append((iid, kind, detail))


class FakeManager:
    def __init__(self, insts):
        self.state = FakeState(insts)
        self.stopped = []

    def force_stop(self, iid, reason):
        self.stopped.append((iid, reason))
        for i in self.state.insts:
            if i.id == iid:
                i.running = False


def settings(**kw):
    base = dict(guard_interval_s=5, guard_min_free_gb=6, guard_min_free_pct=3, guard_psi_full_pct=40,
                guard_strikes=3, guard_cooldown_s=45)
    return NS(**{**base, **kw})


def samples(now, pattern):
    """pattern: list of (seconds_ago, busy) oldest first"""
    return deque(Sample(now - ago, 50.0 if busy else 0.5, 1, 0, 0) for ago, busy in pattern)


@pytest.fixture
def world(monkeypatch):
    now = 10_000.0
    insts = [
        NS(id="old-busy", name="old-busy", running=True, started_at=1000),
        NS(id="new-busy", name="new-busy", running=True, started_at=9000),
        NS(id="idle-short", name="idle-short", running=True, started_at=2000),
        NS(id="idle-long", name="idle-long", running=True, started_at=3000),
        NS(id="off", name="off", running=False, started_at=500),
    ]
    mon = NS(samples={
        "old-busy": samples(now, [(60, True), (10, True)]),
        "new-busy": samples(now, [(60, False), (10, True)]),
        "idle-short": samples(now, [(600, True), (120, False), (10, False)]),
        "idle-long": samples(now, [(3600, False), (1800, False), (10, False)]),
    })
    containers = {"c-orphan": "gone-instance", "c1": "old-busy", "c2": "new-busy",
                  "c3": "idle-short", "c4": "idle-long"}
    stopped_containers = []
    monkeypatch.setattr(G.docker_ops, "container_ids", lambda: containers)
    monkeypatch.setattr(G.docker_ops, "is_running", lambda cid: cid not in stopped_containers)
    monkeypatch.setattr(G.docker_ops, "stop", lambda cid, timeout=20: stopped_containers.append(cid))
    monkeypatch.setattr(G.Guard, "fix_oom_scores", lambda self: 0)
    mgr = FakeManager(insts)
    return NS(now=now, mgr=mgr, mon=mon, stopped_containers=stopped_containers, monkeypatch=monkeypatch)


def test_order_orphan_then_idle_longest_then_newest_busy(world):
    g = G.Guard(world.mgr, world.mon, settings())
    order = [o["id"] for o in g.shed_order(world.now)]
    assert order == ["gone-instance", "idle-long", "idle-short", "new-busy", "old-busy"]


def test_no_action_while_memory_is_fine(world):
    world.monkeypatch.setattr(G, "meminfo", lambda: (100.0, 247.0))
    world.monkeypatch.setattr(G, "psi_full_avg10", lambda: 0.0)
    g = G.Guard(world.mgr, world.mon, settings())
    for k in range(10):
        g.tick(world.now + k * 5)
    assert world.mgr.stopped == [] and world.stopped_containers == []


def test_sheds_one_at_a_time_in_order_with_cooldown(world):
    world.monkeypatch.setattr(G, "meminfo", lambda: (3.0, 247.0))     # floor = max(6, 7.41) = 7.41
    world.monkeypatch.setattr(G, "psi_full_avg10", lambda: 0.0)
    g = G.Guard(world.mgr, world.mon, settings())
    t = world.now
    for _ in range(2):
        g.tick(t); t += 5
    assert world.stopped_containers == []                            # 2 strikes: not yet
    g.tick(t); t += 5
    assert world.stopped_containers == ["c-orphan"]                   # 3rd strike: orphan first
    for _ in range(5):
        g.tick(t); t += 5                                             # inside the 45 s cooldown
    assert world.mgr.stopped == []
    for _ in range(8):
        g.tick(t); t += 5
    assert [i for i, _ in world.mgr.stopped] == ["idle-long"]
    assert "空闲了 61 分钟" in world.mgr.stopped[0][1] and "宿主机内存不足" in world.mgr.stopped[0][1]


def test_memory_pressure_alone_triggers(world):
    world.monkeypatch.setattr(G, "meminfo", lambda: (100.0, 247.0))
    world.monkeypatch.setattr(G, "psi_full_avg10", lambda: 55.0)
    g = G.Guard(world.mgr, world.mon, settings())
    for k in range(3):
        g.tick(world.now + k * 5)
    assert world.stopped_containers == ["c-orphan"]
