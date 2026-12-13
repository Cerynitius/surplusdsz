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
    # a 4 GB instance's step is a quarter of its guarantee (1 GB)
    a = m("a", 4, 4, 3.2, 3.2)              # 0.8 GB left: a 1 GB allocation would hit the limit
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 5 * GiB
    b = m("b", 4, 5, 3.2, 3.2)              # 1.8 GB headroom: stable, no further growth or shrink
    assert plan_mem([b], 200 * GiB, FLOOR, MARGIN, P)[0]["b"] == 5 * GiB
    c = m("c", 8, 8, 6.1, 6.1)              # from 8 GB on the step stays 2 GB
    assert plan_mem([c], 200 * GiB, FLOOR, MARGIN, P)[0]["c"] == 10 * GiB


def test_small_idle_instance_is_not_hungry():
    # 12-13: a 2 GiB instance using 100 MiB was 'hungry' (headroom < a 2 GiB step) and got 4 GiB at start
    a = m("a", 2, 2, 0.1, 0.1)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 2 * GiB


def test_small_instance_unused_loan_comes_back():
    a = m("a", 2, 4, 0.1, 0.1)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == 2 * GiB


def test_small_instance_near_its_limit_grows_a_quarter():
    a = m("a", 2, 2, 1.7, 1.7)
    assert plan_mem([a], 200 * GiB, FLOOR, MARGIN, P)[0]["a"] == int(2.5 * GiB)



def test_big_instance_loan_is_in_proportion_without_absolute_cap():
    # 128 GiB guarantee at its limit with lots of spare host memory: a loan beyond the old 64 GiB cap
    p = MemParams(step=2 * GiB, max_factor=1.0)
    a = m("a", 128, 200, 199.9, 199.5)
    assert plan_mem([a], avail=600 * GiB, floor=FLOOR, margin=MARGIN, p=p)[0]["a"] == 202 * GiB
    a = m("a", 128, 256, 255.9, 255.5)
    assert plan_mem([a], avail=600 * GiB, floor=FLOOR, margin=MARGIN, p=p)[0]["a"] == 256 * GiB   # 1.0 x G


def test_half_factor_caps_the_loan_at_half_the_guarantee():
    p = MemParams(step=2 * GiB, max_factor=0.5)
    a = m("a", 4, 5.5, 5.45, 5.4)
    assert plan_mem([a], avail=200 * GiB, floor=FLOOR, margin=MARGIN, p=p)[0]["a"] == 6 * GiB
    a = m("a", 4, 6, 5.95, 5.9)
    assert plan_mem([a], avail=200 * GiB, floor=FLOOR, margin=MARGIN, p=p)[0]["a"] == 6 * GiB


def test_idle_member_lends_half_its_unused_guarantee_and_wakes_back():
    # host: 40 GiB available; floor 8 + margin 8 -> 24 GiB to work with.
    # b: 32 GiB guarantee, idle, using 2 GiB -> 30 GiB unused guarantee
    # a: 8 GiB, hungry at its limit
    a = m("a", 8, 8, 7.9, 7.5)
    b_busy = MemMember("b", 32 * GiB, 32 * GiB, 2 * GiB, 2 * GiB, 0.0, None, False)
    lim, _ = plan_mem([a, b_busy], avail=40 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] == 8 * GiB                      # b's 30 GiB reserved in full: nothing to lend
    b_idle = MemMember("b", 32 * GiB, 32 * GiB, 2 * GiB, 2 * GiB, 0.0, None, True)
    lim, _ = plan_mem([a, b_idle], avail=40 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] == 10 * GiB and lim["b"] == 32 * GiB   # a borrows; b's own limit is untouched
    # b wakes up while a holds the loan with page cache only: a is trimmed back
    a2 = m("a", 8, 10, 9.9, 7.5)
    lim, rev = plan_mem([a2, b_busy], avail=38 * GiB, floor=FLOOR, margin=MARGIN, p=P)
    assert lim["a"] < 10 * GiB and lim["b"] == 32 * GiB
