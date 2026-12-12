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
