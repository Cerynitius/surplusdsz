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
