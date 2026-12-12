"""Planner of the memory balloon (pure function, no docker)."""

from surplus_node.membal import GiB, MemMember, MemParams, plan_mem

P = MemParams(step=2 * GiB, max_factor=1.0, max_loan=64 * GiB)
FLOOR, MARGIN = 8 * GiB, 8 * GiB


def m(id, g, lim, cur, hard, pressure=0.0, room=None):
    return MemMember(id, g * GiB, int(lim * GiB), int(cur * GiB), int(hard * GiB), pressure, room)


def test_hungry_instance_grows_a_step():
    a = m("a", 8, 8, 7.9, 7.5)
    lim, rev = plan_mem([a], avail=200 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] == 10 * GiB and rev == []


def test_cache_only_instance_at_limit_without_stalls_does_not_grow():
    a = m("a", 8, 8, 7.9, 1.0, pressure=0.0)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 8 * GiB


def test_cache_thrashing_instance_grows():
    a = m("a", 8, 8, 7.95, 1.0, pressure=0.2)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 10 * GiB


def test_loan_capped_at_max_factor():
    a = m("a", 4, 8, 7.9, 7.8)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 8 * GiB


def test_no_lending_when_guarantees_of_others_would_not_fit():
    a = m("a", 8, 8, 7.9, 7.8)
    b = m("b", 100, 100, 2, 1)             # may still claim 98 GB of its guarantee
    lim, _ = plan_mem([a, b], avail=110 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] == 8 * GiB


def test_unused_loan_comes_back():
    a = m("a", 8, 20, 6, 5)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 9 * GiB     # hard 5 + headroom step + one step of hysteresis


def test_commitment_shortfall_trims_cache_not_anon():
    a = m("a", 8, 16, 15.9, 10)            # 6 GB cache inside the loan
    b = m("b", 100, 100, 2, 1)
    lim, rev = plan_mem([a, b], avail=100 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] == 10 * GiB + P.slack and rev == []


def test_host_short_revokes_biggest_anon_loan():
    a = m("a", 8, 16, 15.9, 15)
    c = m("c", 8, 12, 11.9, 11)
    lim, rev = plan_mem([a, c], avail=10 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert rev == ["a"] and lim["a"] == 8 * GiB and lim["c"] == 11 * GiB + P.slack   # c only loses cache


def test_new_instance_needing_room_revokes():
    a = m("a", 8, 40, 39.9, 39)
    lim, rev = plan_mem([a], avail=40 * GiB, floor=FLOOR, margin=MARGIN, p=P, revoke_need=32 * GiB)
    assert rev == ["a"] and lim["a"] == 8 * GiB


def test_numa_room_limits_growth():
    a = m("a", 8, 8, 7.9, 7.8, room=1 * GiB)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 9 * GiB


def test_headroom_of_a_step_is_kept_for_bursts():
    a = m("a", 4, 4, 2.1, 2.1)              # 1.9 GB left: a 2 GB allocation would hit the limit
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 6 * GiB
    b = m("b", 4, 6, 2.1, 2.1)              # 3.9 GB headroom: stable, no further growth or shrink
    assert plan_mem([b], 200 * GiB, FLOOR, MARGIN, P)[0]["b"] == 6 * GiB
