"""Planner of the CPU balloon (pure function, no docker)."""

from surplus_node.balloon import Member, Params, plan

# two NUMA nodes: threads 0-15 on node 0, 16-31 on node 1
node_of = lambda c: 0 if c < 16 else 1
P = Params(idle_ticks=5, keep=2, step=4, max_factor=1.0)


def test_busy_instance_borrows_free_threads_first_same_node_first():
    busy = Member("busy", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0)
    out = plan([busy], free=[4, 5, 20, 21, 22, 23], node_of=node_of, p=P)
    assert out["busy"] == [4, 5, 20, 21]                 # step 4: both node-0 free threads, then node 1


def test_idle_instance_lends_all_but_keep():
    busy = Member("busy", [0, 1, 2, 3, 4, 5, 6, 7], busy_cores=8.0, idle_ticks=0)
    idle = Member("idle", [8, 9, 10, 11, 12, 13], busy_cores=0.05, idle_ticks=9)
    out = plan([busy, idle], free=[], node_of=node_of, p=P)
    assert out["busy"] == [10, 11, 12, 13]               # 8, 9 kept by the lender
    assert out["idle"] == []


def test_not_idle_long_enough_lends_nothing():
    busy = Member("busy", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0)
    idle = Member("idle", [8, 9, 10, 11, 12, 13], busy_cores=0.05, idle_ticks=2)
    assert plan([busy, idle], free=[], node_of=node_of, p=P)["busy"] == []


def test_lender_waking_up_takes_threads_back_at_once():
    busy = Member("busy", [0, 1, 2, 3], busy_cores=8.0, idle_ticks=0, borrowed=[10, 11, 12, 13])
    lender = Member("lender", [8, 9, 10, 11, 12, 13], busy_cores=3.0, idle_ticks=0)
    assert plan([busy, lender], free=[], node_of=node_of, p=P)["busy"] == []


def test_threads_that_became_guaranteed_are_dropped():
    busy = Member("busy", [0, 1, 2, 3], busy_cores=8.0, idle_ticks=0, borrowed=[4, 5])
    new = Member("new", [4, 5], busy_cores=0.0, idle_ticks=0)
    out = plan([busy, new], free=[6, 7], node_of=node_of, p=P)
    assert 4 not in out["busy"] and 5 not in out["busy"]
    assert out["busy"] == [6, 7]


def test_cap_at_max_factor_times_guaranteed():
    busy = Member("busy", [0, 1], busy_cores=4.0, idle_ticks=0, borrowed=[2, 3])
    out = plan([busy], free=[2, 3, 4, 5, 6], node_of=node_of, p=P)
    assert out["busy"] == [2, 3]                         # |B| <= 1.0 x |G| = 2


def test_one_thread_lent_to_one_borrower():
    a = Member("a", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0)
    b = Member("b", [4, 5, 6, 7], busy_cores=4.0, idle_ticks=0)
    out = plan([a, b], free=[8, 9, 10], node_of=node_of, p=P)
    assert not set(out["a"]) & set(out["b"])
    assert sorted(out["a"] + out["b"]) == [8, 9, 10]


def test_borrower_that_calmed_down_returns_a_step():
    busy = Member("busy", [0, 1, 2, 3], busy_cores=1.0, idle_ticks=0, borrowed=[4, 5, 6, 7, 8, 9])
    out = plan([busy], free=[4, 5, 6, 7, 8, 9], node_of=node_of, p=P)
    assert out["busy"] == [4, 5]                         # gave back 4 (one step)


def test_borrower_never_gets_own_guaranteed_threads():
    a = Member("a", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0)
    out = plan([a], free=[0, 1, 2, 3, 4], node_of=node_of, p=P)
    assert out["a"] == [4]


# ---- core-aware scheduling -------------------------------------------------
# 8 cores x 2 threads: core k = threads (k, k+8); node 0 = cores 0-3, node 1 = cores 4-7
sib = lambda c: (c % 8, c % 8 + 8)
node8 = lambda c: 0 if c % 8 < 4 else 1


def test_borrower_takes_both_threads_of_a_core():
    busy = Member("busy", [0, 8, 3, 11], busy_cores=4.0, idle_ticks=0, pressure=0.5)
    out = plan([busy], free=[1, 9, 2, 10, 5, 13], node_of=node8, p=P, siblings=sib)
    assert out["busy"] == [1, 2, 9, 10]          # two whole cores, own node first


def test_no_borrowing_next_to_a_busy_tenants_thread():
    owner = Member("owner", [3], busy_cores=1.0, idle_ticks=0, pressure=0.0)   # odd alloc: thread 11 is free
    busy = Member("busy", [0, 8], busy_cores=2.0, idle_ticks=0, pressure=0.5)
    out = plan([owner, busy], free=[11], node_of=node8, p=P, siblings=sib)
    assert out["busy"] == []


def test_lender_keeps_whole_cores_and_lends_whole_cores():
    busy = Member("busy", [0, 8, 1, 9], busy_cores=4.0, idle_ticks=0, pressure=0.5)
    idle = Member("idle", [2, 10, 3, 11], busy_cores=0.0, idle_ticks=9)
    out = plan([busy, idle], free=[], node_of=node8, p=P, siblings=sib)
    assert out["busy"] == [3, 11]                # core 2 (threads 2, 10) kept by the lender


def test_full_but_not_queueing_gets_nothing():
    # one thread per CPU: 100 % busy but no task waits, more CPUs would not help
    busy = Member("busy", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0, pressure=0.01)
    assert plan([busy], free=[4, 5, 6, 7], node_of=node_of, p=P)["busy"] == []


def test_queue_gone_and_threads_unused_returns_a_step():
    b = Member("b", [0, 1, 2, 3], busy_cores=4.0, idle_ticks=0, borrowed=[4, 5, 6, 7], pressure=0.0)
    assert plan([b], free=[4, 5, 6, 7], node_of=node_of, p=P)["b"] == []


def test_small_loan_goes_back_when_nearly_idle():
    # 12-13: 2 own + 2 borrowed threads, busy 0.02 (Jupyter) never had 4 unused and kept the loan
    a = Member("a", [23, 67], 0.02, 0, [24, 68], 0.0)
    assert plan([a], [24, 68], lambda c: 0, P)["a"] == []


def test_small_loan_kept_while_still_used():
    a = Member("a", [23, 67], 1.5, 0, [24, 68], 0.0)
    assert plan([a], [24, 68], lambda c: 0, P)["a"] == [24, 68]


def test_plan_never_lends_elastic_loans():
    from surplus_node.balloon import Member, Params, plan
    # owner o (idle) holds 0..7; threads 4..7 are loaned to a new instance g; hungry h borrows
    o = Member("o", list(range(8)), 0.0, 99)
    g = Member("g", [4, 5, 6, 7], 4.0, 0)
    h = Member("h", [20, 21], 2.0, 0, pressure=0.5)
    new = plan([o, g, h], [], lambda c: 0, Params(keep=2, step=8), no_lend={4, 5, 6, 7})
    assert set(new["h"]).isdisjoint({4, 5, 6, 7}) and new["h"]          # h still gets o's other idle threads


def test_state_update_alloc_only_touches_a_running_instance(tmp_path):
    from surplus_node.state import Instance, State
    st = State(tmp_path / "s.db")
    i = Instance(id="a", name="a", spec={}, ports={}, password="x", created_at=0.0,
                 alloc={"cpus": [1]}, running=True, container="c1")
    st.save(i)
    assert st.update_alloc("a", "c1", {"cpus": [2]}) and st.get("a").alloc == {"cpus": [2]}
    i = st.get("a"); i.running = False; st.save(i)
    assert not st.update_alloc("a", "c1", {"cpus": [3]}) and st.get("a").alloc == {"cpus": [2]}


def test_elastic_move_skips_fractional_cores_and_caps_when_none_free(tmp_path, monkeypatch):
    """Owner wakes: the guest moves to a whole core nobody holds (not a fractional tenant's), or,
    with none left, is capped by cpu.max."""
    from types import SimpleNamespace
    from surplus_node import balloon as bm, docker_ops
    from surplus_node.allocator import Allocation
    from surplus_node.state import Instance, State
    import threading
    calls = []
    monkeypatch.setattr(docker_ops, "docker", lambda *a, **k: calls.append(a))
    core = lambda a, b: SimpleNamespace(threads=[a, b])
    topo = SimpleNamespace(nodes={0: [core(0, 4), core(1, 5), core(2, 6), core(3, 7)]}, node_of=lambda c: 0)
    st = State(tmp_path / "s.db")
    def put(iid, alloc):
        st.save(Instance(id=iid, name=iid, spec={}, ports={}, password="x", created_at=0.0,
                         alloc=alloc, running=True, container="c-" + iid))
    put("own", {"cpus": [0, 1, 4, 5], "mems": [0], "mem_gb": 1})
    put("gst", {"cpus": [1, 5], "mems": [0], "mem_gb": 1, "loaned": [1, 5]})
    put("frac", {"cpus": [2], "mems": [0], "mem_gb": 1, "cpu_quota": 0.25, "hold": [2, 6]})
    mgr = SimpleNamespace(state=st, topo=topo, lock=threading.RLock(),
                          alloc=SimpleNamespace(cpu_allocatable=list(range(8))),
                          running_allocs=lambda: [Allocation.from_dict(i.alloc) for i in st.list()])
    b = bm.Balloon.__new__(bm.Balloon)
    b.manager, b.s, b.p = mgr, SimpleNamespace(cpu_squeezed_share=0.2), bm.Params()
    b.squeezed, b._sib = {}, {0: (0, 4), 4: (0, 4), 1: (1, 5), 5: (1, 5), 2: (2, 6), 6: (2, 6), 3: (3, 7), 7: (3, 7)}
    running = [i for i in st.list() if i.alloc.get("cpu_quota") is None]
    b._elastic(running, {"own": 2.0, "gst": 2.0})
    assert st.get("gst").alloc["cpus"] == [3, 7] and st.get("gst").alloc["loaned"] == []
    # again, with core 3 now taken by someone else: no free core -> cap
    put("gst", {"cpus": [1, 5], "mems": [0], "mem_gb": 1, "loaned": [1, 5]})
    put("x", {"cpus": [3, 7], "mems": [0], "mem_gb": 1})
    running = [i for i in st.list() if i.alloc.get("cpu_quota") is None]
    b._elastic(running, {"own": 2.0, "gst": 2.0, "x": 0.0})
    assert st.get("gst").alloc["cpus"] == [1, 5] and b.squeezed["gst"] == 0.4
    # an odd guest (1 CPU on thread 1, spare 5 held) moves to a whole free core and holds all of it
    put("x", {"cpus": [], "mems": [0], "mem_gb": 1})
    put("gst", {"cpus": [1], "hold": [1, 5], "mems": [0], "mem_gb": 1, "loaned": [1]})
    b.squeezed = {}
    running = [i for i in st.list() if i.alloc.get("cpu_quota") is None]
    b._elastic(running, {"own": 2.0, "gst": 1.0, "x": 0.0})
    g = st.get("gst").alloc
    assert g["cpus"] == [3] and g["hold"] == [3, 7] and g["loaned"] == []


def test_odd_instance_borrows_its_own_spare_thread_first_and_nobody_else_does():
    sib = lambda c: (c % 16, c % 16 + 16)
    # one CPU on thread 0; its core's spare thread 16 is free but held
    one = Member("one", [0], busy_cores=1.0, idle_ticks=0, pressure=0.5)
    other = Member("o", [2, 18], busy_cores=2.0, idle_ticks=0, pressure=0.5)
    out = plan([one, other], free=[16, 3, 19], node_of=lambda c: 0, p=P, siblings=sib)
    assert out["one"] == [16]
    assert 16 not in out["o"]


def test_idle_odd_instance_lends_its_last_core_and_gets_it_back(tmp_path, monkeypatch):
    """An idle 3-CPU instance (threads 0,1,8, spare 9 held) offers core 1/9 like a 4-thread one
    would; a new instance placed there moves off as soon as the owner is busy again."""
    import threading, time
    from types import SimpleNamespace
    from surplus_node import balloon as bm, docker_ops
    from surplus_node.allocator import Allocation
    from surplus_node.state import Instance, State
    monkeypatch.setattr(docker_ops, "docker", lambda *a, **k: None)
    core = lambda a, b: SimpleNamespace(threads=[a, b])
    topo = SimpleNamespace(nodes={0: [core(i, i + 8) for i in range(8)]}, node_of=lambda c: 0)
    st = State(tmp_path / "s.db")
    def put(iid, alloc):
        st.save(Instance(id=iid, name=iid, spec={}, ports={}, password="x", created_at=0.0,
                         alloc=alloc, running=True, container="c-" + iid))
    mgr = SimpleNamespace(state=st, topo=topo, lock=threading.RLock(),
                          alloc=SimpleNamespace(cpu_allocatable=list(range(16))),
                          running_allocs=lambda: [Allocation.from_dict(i.alloc) for i in st.list()])
    b = bm.Balloon.__new__(bm.Balloon)
    b.manager, b.s, b.p = mgr, SimpleNamespace(cpu_idle_after_s=0, cpu_squeezed_share=0.2), bm.Params(keep=2)
    b._sib = {t: tuple(c.threads) for c in topo.nodes[0] for t in c.threads}
    b.squeezed = {}
    put("own", {"cpus": [0, 1, 8], "hold": [0, 1, 8, 9], "mems": [0], "mem_gb": 1})
    b.idle_since = {"own": time.time() - 10}
    assert b.idle_threads() == {1, 9}
    # a 2-thread guest placed there: both threads (spare included) are loaned
    put("gst", {"cpus": [1, 9], "mems": [0], "mem_gb": 1, "loaned": [1, 9]})
    assert b.idle_threads() == set()                     # loaned once only
    running = list(st.list())
    b._elastic(running, {"own": 0.0, "gst": 2.0})        # owner idle: stays
    assert st.get("gst").alloc["cpus"] == [1, 9]
    running = list(st.list())
    b._elastic(running, {"own": 1.0, "gst": 2.0})        # owner busy: guest moves to a free core
    g = st.get("gst").alloc
    assert set(g["cpus"]).isdisjoint({0, 1, 8, 9}) and len(g["cpus"]) == 2 and g["loaned"] == []
