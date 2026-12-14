"""Allocator tests on a synthetic copy of the E5 box: 2 sockets x 22 cores x 2 threads,
GPUs on socket 0."""

import pytest

from surplus_node.allocator import AllocationError, Allocator, GpuRequest, Spec, slice_limits
from surplus_node.topology import Core, Gpu, Topology


def e5(gpus: int = 2) -> Topology:
    t = Topology(cpu_model="E5-2696 v4", mem_total_gb=247.0)
    for node in (0, 1):
        base = node * 22
        t.nodes[node] = [Core(node, [base + i, base + i + 44]) for i in range(22)]
    t.gpus = [Gpu(i, f"GPU-{i}", "Tesla V100-SXM2-16GB", f"0000:0{2+i}:00.0", 16384, 0) for i in range(gpus)]
    return t


def mk(t=None) -> Allocator:
    return Allocator(t or e5(), {0, 44, 22, 66}, 16, 4, 384)


def test_slice_limits():
    assert slice_limits(16384, 4, 4, 384) == (None, None)
    mem, sm = slice_limits(16384, 1, 4, 384)
    assert sm == 25 and mem == (16384 - 4 * 384) // 4
    assert slice_limits(16384, 2, 4, 384)[1] == 50


def test_gpu_instance_stays_on_gpu_socket_and_takes_whole_cores():
    a = mk().allocate(Spec(8, 32, GpuRequest(1, 1)), [])
    assert all(c < 22 or 44 <= c < 66 for c in a.cpus)       # node 0
    assert a.mems == [0]
    assert len(a.cpus) == 8
    cores = {c % 44 for c in a.cpus}
    assert len(cores) == 4                                    # 4 physical cores x 2 threads
    assert a.gpus[0].mem_limit_mib == 3712 and a.gpus[0].sm_limit_pct == 25 and a.gpus[0].frac == 0.25


def test_cpu_only_prefers_non_gpu_socket():
    a = mk().allocate(Spec(16, 32), [])
    assert a.mems == [1]
    assert not a.gpus


def test_best_fit_keeps_whole_card_free():
    al = mk()
    first = al.allocate(Spec(4, 8, GpuRequest(1, 1)), [])
    second = al.allocate(Spec(4, 8, GpuRequest(1, 2)), [first])
    assert second.gpus[0].uuid == first.gpus[0].uuid          # packs onto the same card
    whole = al.allocate(Spec(4, 8, GpuRequest(1, 4)), [first, second])
    assert whole.gpus[0].uuid != first.gpus[0].uuid and whole.gpus[0].mem_limit_mib is None


def test_gpu_exhaustion():
    al = mk(e5(1))
    a = al.allocate(Spec(4, 8, GpuRequest(1, 4)), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(4, 8, GpuRequest(1, 1)), [a])


def test_memory_cap():
    al = mk()
    a = al.allocate(Spec(4, 200), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(4, 40), [a])                        # 247-16 = 231 allocatable


def test_cpu_spills_across_sockets_and_no_overlap():
    al = mk()
    a = al.allocate(Spec(60, 64), [])
    b = al.allocate(Spec(24, 64), [a])
    assert not set(a.cpus) & set(b.cpus)
    assert not ({0, 44, 22, 66} & (set(a.cpus) | set(b.cpus)))
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1), [a, b])                      # 84 allocatable, all used


def test_sticky_prefers_previous_gpu_and_cpus():
    al = mk()
    a = al.allocate(Spec(4, 8, GpuRequest(1, 1)), [])
    other = al.allocate(Spec(4, 8, GpuRequest(1, 4)), [a])
    again = al.allocate(Spec(4, 8, GpuRequest(1, 1)), [other], prefer=a)
    assert again.gpus[0].uuid == a.gpus[0].uuid and again.cpus == a.cpus


def test_multi_gpu_needs_whole_cards():
    al = mk()
    part = al.allocate(Spec(2, 4, GpuRequest(1, 1)), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(8, 32, GpuRequest(2, 4)), [part])
    two = al.allocate(Spec(8, 32, GpuRequest(2, 4)), [])
    assert len(two.gpus) == 2 and all(g.mem_limit_mib is None for g in two.gpus)


def free_slice(mem, sm=0):
    return GpuRequest(1, mem_mib=mem, sm_pct=sm)


def test_free_size_slice_limits_and_frac():
    a = mk().allocate(Spec(4, 8, free_slice(5000, 40)), [])
    g = a.gpus[0]
    assert (g.mem_limit_mib, g.sm_limit_pct) == (5000, 40)
    assert g.frac == 0.4                         # SM share is the larger part
    b = mk().allocate(Spec(4, 8, free_slice(6000)), [])
    # SM follows memory when not given: (6000 + 384) / 16384 = 39 %
    assert b.gpus[0].sm_limit_pct == 39 and b.gpus[0].frac == 0.39   # max(6384/16384, 39 %)


def test_free_size_packs_until_memory_runs_out():
    al = mk(e5(1))
    allocs = []
    for _ in range(3):
        allocs.append(al.allocate(Spec(1, 1, free_slice(4500, 20)), allocs))
    # 3 x (4500 + 384) = 14652; a 4th slice needs 4500 + 384 more than the 1732 left
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(4500, 20)), allocs)
    small = al.allocate(Spec(1, 1, free_slice(1300, 20)), allocs)
    assert small.gpus[0].mem_limit_mib == 1300
    free = al.gpu_free(al.topo.gpus[0], al.gpu_usage(allocs + [small])[al.topo.gpus[0].uuid])
    # 16384 - 3 x 4884 - 1684 = 48 MiB left, less than one more context reserve
    assert free["mem_mib"] == 0 and free["sm_pct"] == 20


def test_free_size_sm_runs_out():
    al = mk(e5(1))
    a = al.allocate(Spec(1, 1, free_slice(2000, 70)), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(2000, 40)), [a])
    al.allocate(Spec(1, 1, free_slice(2000, 30)), [a])


def test_free_size_bounds():
    al = mk()
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(512)), [])        # under 1 GiB
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(2000, 5)), [])    # under 10 %
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(16200, 50)), [])  # more than a card
    whole = al.allocate(Spec(1, 1, free_slice(16000, 100)), [])
    assert whole.gpus[0].mem_limit_mib is None and whole.gpus[0].frac == 1.0


def test_whole_card_needs_empty_card_and_blocks_slices():
    al = mk(e5(1))
    part = al.allocate(Spec(1, 1, free_slice(1024, 10)), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, GpuRequest(1)), [part])      # count 1, no size = whole card
    whole = al.allocate(Spec(1, 1, GpuRequest(1)), [])
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(1024, 10)), [whole])


def test_best_fit_packs_slices_on_one_card():
    al = mk()
    a = al.allocate(Spec(1, 1, free_slice(3000, 20)), [])
    b = al.allocate(Spec(1, 1, free_slice(3000, 20)), [a])
    assert a.gpus[0].uuid == b.gpus[0].uuid
    whole = al.allocate(Spec(1, 1, GpuRequest(1)), [a, b])
    assert whole.gpus[0].uuid != a.gpus[0].uuid


def test_tenant_cap():
    al = Allocator(e5(1), set(), 16, 4, 384, gpu_max_tenants=3)
    allocs = []
    for _ in range(3):
        allocs.append(al.allocate(Spec(1, 1, free_slice(1024, 10)), allocs))
    with pytest.raises(AllocationError):
        al.allocate(Spec(1, 1, free_slice(1024, 10)), allocs)


def test_old_quarter_allocation_still_loads():
    from surplus_node.allocator import Allocation
    old = {"cpus": [1], "mems": [0], "mem_gb": 1,
           "gpus": [{"uuid": "GPU-0", "index": 0, "share": 1, "mem_limit_mib": 3712, "sm_limit_pct": 25}]}
    a = Allocation.from_dict(old)
    assert a.gpus[0].frac == 0.25
    u = mk().gpu_usage([a])["GPU-0"]
    assert u["mem_mib"] == 3712 + 384 and u["sm_pct"] == 25 and u["tenants"] == 1


def test_tenants_never_share_a_physical_core():
    al = mk()
    allocs = []
    for n in (3, 1, 5, 2, 1):
        allocs.append(al.allocate(Spec(n, 4), allocs))
    for a in allocs:
        assert all((c + 44) % 88 in a.held for c in a.held)      # every held core complete
        assert set(a.cpus) <= set(a.held)
    cores = [{c % 44 for c in a.held} for a in allocs]
    assert sum(len(c) for c in cores) == len(set().union(*cores))  # no core in two instances
    # odd requests hold the whole last core but run on exactly what they asked for
    assert [len(a.cpus) for a in allocs] == [3, 1, 5, 2, 1]
    assert [len(a.held) for a in allocs] == [4, 2, 6, 2, 2]


def test_restart_keeps_only_whole_cores_of_the_old_allocation():
    al = mk()
    a = al.allocate(Spec(4, 4), [])
    again = al.allocate(Spec(4, 4), [], prefer=a)
    assert again.cpus == a.cpus


# ---- fractional CPU / sub-GB memory -------------------------------------------------------
def test_half_cpu_half_gb_gets_a_quota_on_one_thread_of_a_held_core():
    a = mk().allocate(Spec(0.5, 0.5), [])
    assert a.cpu_quota == 0.5 and len(a.cpus) == 1
    assert sorted(a.held) == sorted([a.cpus[0], a.cpus[0] + 44]) or sorted(a.held) == sorted([a.cpus[0], a.cpus[0] - 44])
    assert a.mem_mib == 512 and a.mems == [1]                 # CPU-only: off the GPU socket


def test_fractional_instances_pack_onto_one_core_up_to_one_cpu():
    al = mk()
    a = al.allocate(Spec(0.5, 0.5), [])
    b = al.allocate(Spec(0.25, 1), [a])
    c = al.allocate(Spec(0.25, 1), [a, b])
    assert a.cpus == b.cpus == c.cpus                         # 0.5 + 0.25 + 0.25 = 1.0
    d = al.allocate(Spec(0.5, 1), [a, b, c])
    assert d.cpus != a.cpus and set(d.held).isdisjoint(a.held)
    u = al.usage([a, b, c, d])
    assert u["cpus_used"] == 4                                # two whole cores held
    assert u["shared_cores"][a.cpus[0]] == {"hold": sorted(a.held), "quota": 1.0, "tenants": 3}


def test_whole_core_instances_never_land_on_a_shared_core():
    al = mk()
    a = al.allocate(Spec(0.5, 1), [])
    for n in (1, 2, 8):
        w = al.allocate(Spec(n, 4), [a])
        assert set(w.cpus).isdisjoint(a.held)


def test_fractional_restart_keeps_its_thread_when_it_still_fits():
    al = mk()
    a = al.allocate(Spec(0.5, 1), [])
    b = al.allocate(Spec(0.5, 1), [a])
    again = al.allocate(Spec(0.5, 1), [b], prefer=a)
    assert again.cpus == a.cpus


def test_resize_fractional_to_whole_and_back():
    al = mk()
    a = al.allocate(Spec(0.5, 1), [])
    w = al.allocate(Spec(2, 2), [], prefer=a)
    assert w.cpu_quota is None and len(w.cpus) == 2 and w.hold == []
    f = al.allocate(Spec(0.75, 1), [], prefer=w)
    assert f.cpu_quota == 0.75 and len(f.cpus) == 1


@pytest.mark.parametrize("cpus,mem", [(0.1, 1), (0.3, 1), (1.5, 2), (0.5, 0.25), (1, 0.6), (0, 1)])
def test_odd_sizes_are_refused(cpus, mem):
    with pytest.raises(AllocationError):
        mk().allocate(Spec(cpus, mem), [])


def test_fractional_gpu_instance_stays_on_the_gpu_socket():
    a = mk().allocate(Spec(0.5, 2, GpuRequest(1, 1)), [])
    assert a.mems == [0] and a.cpu_quota == 0.5


def test_spec_and_allocation_round_trip_keep_integers_integral():
    from surplus_node.allocator import Allocation
    assert Spec.from_dict({"cpus": 2.0, "mem_gb": 4.0}).to_dict()["cpus"] == 2
    a = mk().allocate(Spec(0.5, 0.75), [])
    b = Allocation.from_dict(a.to_dict())
    assert b.cpu_quota == 0.5 and b.hold == a.hold and b.mem_gb == 0.75 and b.mem_mib == 768
    old = Allocation.from_dict({"cpus": [1, 45], "mems": [0], "mem_gb": 4})   # before this change
    assert old.cpu_quota is None and old.held == [1, 45] and old.mem_mib == 4096


def test_io_limits_follow_the_cpu_quota():
    from surplus_node.docker_ops import io_limit_line
    al = mk()
    assert io_limit_line(al.allocate(Spec(0.25, 0.5), []), "259:0") == "259:0 rbps=100000000 wbps=100000000 riops=10000 wiops=10000"
    assert io_limit_line(al.allocate(Spec(0.75, 1), []), "259:0") == "259:0 rbps=300000000 wbps=300000000 riops=30000 wiops=30000"
    assert io_limit_line(al.allocate(Spec(2, 2), []), "259:0") == "259:0 rbps=max wbps=max riops=max wiops=max"


# ---- elastic CPU: idle owners' cores for new instances ----------------------------------------
def test_new_instance_takes_idle_cores_only_when_free_cores_run_out():
    al = mk()
    # fill everything allocatable except nothing: 84 allocatable threads (88 - 4 reserved)
    big = al.allocate(Spec(80, 8), [])
    rest = al.allocate(Spec(4, 8), [big])
    with pytest.raises(AllocationError):
        al.allocate(Spec(4, 4), [big, rest])
    idle = set(rest.cpus)                    # 'rest' has been idle for a while
    g = al.allocate(Spec(4, 4), [big, rest], idle=idle)
    assert set(g.cpus) == idle and g.loaned == sorted(idle)
    # with free cores available nothing is loaned even if idle cores are offered
    al2 = mk()
    a = al2.allocate(Spec(8, 8), [])
    b = al2.allocate(Spec(4, 4), [a], idle=set(a.cpus))
    assert b.loaned == [] and set(b.cpus).isdisjoint(a.cpus)


def test_loaned_survives_round_trip():
    from surplus_node.allocator import Allocation
    a = Allocation(cpus=[1, 45], mems=[0], mem_gb=4, loaned=[1, 45])
    assert Allocation.from_dict(a.to_dict()).loaned == [1, 45]



def test_odd_request_runs_on_its_threads_and_holds_the_spare():
    al = mk()
    one = al.allocate(Spec(1, 2), [])
    assert len(one.cpus) == 1 and len(one.held) == 2 and one.cpu_quota is None
    spare = (set(one.held) - set(one.cpus)).pop()
    assert abs(spare - one.cpus[0]) == 44                 # the same core's other thread
    three = al.allocate(Spec(3, 4), [one])
    assert len(three.cpus) == 3 and len(three.held) == 4 and spare not in three.held
    even = al.allocate(Spec(2, 2), [one, three])
    assert even.hold == [] and len(even.cpus) == 2
    # restart on the same cores keeps the same cpuset
    again = al.allocate(Spec(3, 4), [one, even], prefer=three)
    assert again.cpus == three.cpus and again.held == three.held
    # a held spare is never given to anyone else
    rest = al.allocate(Spec(76, 8), [one, three, even])
    assert set(rest.held).isdisjoint(one.held) and set(rest.held).isdisjoint(three.held)
    from surplus_node.allocator import Allocation
    b = Allocation.from_dict(one.to_dict())
    assert b.cpus == one.cpus and b.held == one.held and b.cpu_quota is None


def test_new_instance_on_an_idle_odd_owners_core_has_the_spare_on_loan():
    al = mk()
    owner = al.allocate(Spec(3, 4), [])                   # 3 threads, spare held
    spare = (set(owner.held) - set(owner.cpus)).pop()
    core = {spare, (spare + 44) % 88}                     # the owner's last core
    big = al.allocate(Spec(80, 8), [owner])               # every other core taken
    idle = core                                           # what idle_threads offers for it
    two = al.allocate(Spec(2, 2), [owner, big], idle=idle)
    assert set(two.cpus) == core and set(two.loaned) == core
    one = al.allocate(Spec(1, 2), [owner, big], idle=idle)
    assert len(one.cpus) == 1 and set(one.held) == core and set(one.loaned) == core
