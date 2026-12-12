"""Pure allocation logic: which threads, NUMA nodes, GPU slices an instance gets.

Resources are held only while an instance runs (on-demand): a stopped instance
keeps its disk but no CPU / RAM / GPU, so `start` can fail when the box is full.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from surplus_node.topology import Topology


class AllocationError(Exception):
    pass


@dataclass
class GpuRequest:
    """count > 1 means whole cards. For one card: mem_mib/sm_pct give a slice of any
    size (0 = whole card). `share` is the older n/slices form, converted on use."""
    count: int = 0
    share: int = 0
    mem_mib: int = 0
    sm_pct: int = 0
    frac: float = 0.0       # set by the node: cards' worth this request takes (pricing)


@dataclass
class Spec:
    cpus: int
    mem_gb: int
    gpu: GpuRequest = field(default_factory=GpuRequest)
    disk_gb: int = 50
    image: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "Spec":
        g = d.get("gpu") or {}
        return cls(
            cpus=int(d["cpus"]), mem_gb=int(d["mem_gb"]),
            gpu=GpuRequest(int(g.get("count", 0)), share=int(g.get("share") or 0),
                           mem_mib=int(g.get("mem_mib") or 0), sm_pct=int(g.get("sm_pct") or 0)),
            disk_gb=int(d.get("disk_gb", 50)), image=str(d.get("image") or ""),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GpuSlice:
    uuid: str
    index: int
    mem_limit_mib: int | None   # None = whole card, no HAMi limit
    sm_limit_pct: int | None
    frac: float = 1.0           # part of the card this slice takes (pricing, capacity)
    share: int = 0              # legacy field of older allocations

    @classmethod
    def from_dict(cls, d: dict) -> "GpuSlice":
        keys = {"uuid", "index", "mem_limit_mib", "sm_limit_pct", "frac", "share"}
        g = cls(**{k: v for k, v in d.items() if k in keys})
        if "frac" not in d and g.mem_limit_mib is not None:     # allocation from the n/4 era
            g.frac = (g.sm_limit_pct or 100) / 100
        return g


@dataclass
class Allocation:
    cpus: list[int]
    mems: list[int]             # NUMA nodes for --cpuset-mems
    mem_gb: int
    gpus: list[GpuSlice] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Allocation":
        return cls(cpus=list(d["cpus"]), mems=list(d["mems"]), mem_gb=int(d["mem_gb"]),
                   gpus=[GpuSlice.from_dict(g) for g in d.get("gpus", [])])


def slice_limits(memory_mib: int, share: int, slices: int, ctx_mib: int) -> tuple[int | None, int | None]:
    """HAMi memory / SM limits for the preset `share` of `slices` on one card."""
    if share >= slices:
        return None, None
    usable = memory_mib - slices * ctx_mib
    return usable * share // slices, round(100 * share / slices)


def slice_frac(memory_mib: int, mem_mib: int, sm_pct: int, ctx_mib: int) -> float:
    """Part of a card a slice takes: the larger of its memory (with the context
    reserve) and its SM share."""
    return round(min(1.0, max((mem_mib + ctx_mib) / memory_mib, sm_pct / 100)), 4)


class Allocator:
    def __init__(self, topo: Topology, reserved_cpus: set[int], reserved_mem_gb: int,
                 gpu_slices: int, gpu_ctx_mib: int, gpu_min_mem_mib: int = 1024,
                 gpu_min_sm_pct: int = 10, gpu_max_tenants: int = 8):
        self.topo = topo
        self.reserved_cpus = reserved_cpus
        self.reserved_mem_gb = reserved_mem_gb
        self.slices = gpu_slices            # only for the quarter/half presets and legacy `share`
        self.ctx_mib = gpu_ctx_mib          # per-tenant CUDA context memory HAMi does not count
        self.min_mem = gpu_min_mem_mib
        self.min_sm = gpu_min_sm_pct
        self.max_tenants = gpu_max_tenants

    # ---- capacity -------------------------------------------------------
    @property
    def mem_allocatable_gb(self) -> int:
        return int(self.topo.mem_total_gb) - self.reserved_mem_gb

    @property
    def cpu_allocatable(self) -> list[int]:
        return [c for c in self.topo.all_threads if c not in self.reserved_cpus]

    def usage(self, allocs: list[Allocation]) -> dict:
        used_cpus = {c for a in allocs for c in a.cpus}
        gpu_used = self.gpu_usage(allocs)
        free_by_node = {
            n: sum(1 for c in cores for t in c.threads if t not in used_cpus and t not in self.reserved_cpus)
            for n, cores in self.topo.nodes.items()
        }
        return {
            "cpus_total": len(self.cpu_allocatable),
            "cpus_used": len(used_cpus),
            "cpus_free_by_node": free_by_node,
            "mem_total_gb": self.mem_allocatable_gb,
            "mem_used_gb": sum(a.mem_gb for a in allocs),
            "gpu_used": gpu_used,
        }

    def gpu_usage(self, allocs: list[Allocation]) -> dict[str, dict]:
        """Per card: memory taken (limits + context reserve), SM % promised, tenants,
        and whether a whole-card instance holds it."""
        out = {g.uuid: {"mem_mib": 0, "sm_pct": 0, "tenants": 0, "whole": False, "frac": 0.0}
               for g in self.topo.gpus}
        for a in allocs:
            for s in a.gpus:
                u = out.setdefault(s.uuid, {"mem_mib": 0, "sm_pct": 0, "tenants": 0, "whole": False, "frac": 0.0})
                u["tenants"] += 1
                if s.mem_limit_mib is None:
                    u["whole"] = True
                    u["frac"] = 1.0
                else:
                    u["mem_mib"] += s.mem_limit_mib + self.ctx_mib
                    u["sm_pct"] += s.sm_limit_pct or 0
                    u["frac"] = round(u["frac"] + (s.frac or 0), 4)
        return out

    def gpu_free(self, card, u: dict) -> dict:
        """What one more slice on `card` can get."""
        if u["whole"] or u["tenants"] >= self.max_tenants:
            return {"mem_mib": 0, "sm_pct": 0, "whole_card": False}
        return {"mem_mib": max(0, card.memory_mib - u["mem_mib"] - self.ctx_mib),
                "sm_pct": max(0, 100 - u["sm_pct"]), "whole_card": u["tenants"] == 0}

    # ---- allocation -----------------------------------------------------
    def allocate(self, spec: Spec, allocs: list[Allocation], prefer: Allocation | None = None) -> Allocation:
        if spec.cpus < 1:
            raise AllocationError("至少要 1 个 CPU 线程")
        if spec.mem_gb < 1:
            raise AllocationError("内存至少 1 GB")
        u = self.usage(allocs)
        if u["mem_used_gb"] + spec.mem_gb > u["mem_total_gb"]:
            raise AllocationError(f"内存不够：还剩 {u['mem_total_gb'] - u['mem_used_gb']} GB，需要 {spec.mem_gb} GB")
        gpus = self._pick_gpus(spec.gpu, u["gpu_used"], prefer)
        gpu_nodes = [g.numa_node for g in self.topo.gpus if g.uuid in {s.uuid for s in gpus}]
        cpus = self._pick_cpus(spec.cpus, {c for a in allocs for c in a.cpus}, gpu_nodes, prefer)
        mems = sorted({self.topo.node_of(c) for c in cpus})
        return Allocation(cpus=cpus, mems=mems, mem_gb=spec.mem_gb, gpus=gpus)

    def normalize(self, req: GpuRequest, card_mib: int) -> tuple[int | None, int | None]:
        """(mem_limit_mib, sm_limit_pct) for one card; (None, None) = whole card."""
        if req.count > 1:
            return None, None
        mem, sm = req.mem_mib, req.sm_pct
        if not mem and req.share:                       # legacy n/slices request
            if req.share >= self.slices:
                return None, None
            mem, sm = slice_limits(card_mib, req.share, self.slices, self.ctx_mib)
        if not mem:
            return None, None
        if not sm:                                      # SM in proportion to memory
            sm = max(self.min_sm, min(100, round(100 * (mem + self.ctx_mib) / card_mib)))
        if mem >= card_mib - self.ctx_mib and sm >= 100:
            return None, None
        if mem < self.min_mem:
            raise AllocationError(f"显存至少 {self.min_mem} MiB")
        if not self.min_sm <= sm <= 100:
            raise AllocationError(f"算力要在 {self.min_sm}% 到 100% 之间")
        if mem > card_mib - self.ctx_mib:
            raise AllocationError(f"一张卡最多切出 {card_mib - self.ctx_mib} MiB")
        return int(mem), int(sm)

    def _pick_gpus(self, req: GpuRequest, used: dict[str, dict], prefer: Allocation | None) -> list[GpuSlice]:
        if req.count <= 0:
            return []
        preferred = {s.uuid for s in prefer.gpus} if prefer else set()
        fits = []
        for g in self.topo.gpus:
            mem, sm = self.normalize(req, g.memory_mib)
            free = self.gpu_free(g, used[g.uuid])
            ok = free["whole_card"] if mem is None else (free["mem_mib"] >= mem and free["sm_pct"] >= sm)
            if ok:
                fits.append((g, mem, sm, free))
        if len(fits) < req.count:
            whole = req.count > 1 or self.normalize(req, self.topo.gpus[0].memory_mib)[0] is None
            what = "整卡" if whole else "这么大的切片"
            raise AllocationError(f"GPU 不够：能放下{what}的卡有 {len(fits)} 张，需要 {req.count} 张")
        # sticky first (keeps the container), then best fit: the card with the least
        # free memory that still fits, so empty cards stay free for whole-card requests
        fits.sort(key=lambda f: (f[0].uuid not in preferred, f[3]["mem_mib"], f[0].index))
        out = []
        for g, mem, sm, _ in fits[: req.count]:
            frac = 1.0 if mem is None else slice_frac(g.memory_mib, mem, sm, self.ctx_mib)
            out.append(GpuSlice(uuid=g.uuid, index=g.index, mem_limit_mib=mem, sm_limit_pct=sm, frac=frac))
        return out

    def _pick_cpus(self, n: int, used: set[int], gpu_nodes: list[int], prefer: Allocation | None) -> list[int]:
        # Whole physical cores only. Two tenants on the hyperthreads of one core could read
        # each other's data through the core (MDS / MMIO / TAA report "SMT vulnerable" on
        # this class of CPU), and core scheduling (coresched.py) would make them take turns,
        # so neither would get its guarantee. An odd request gets its core's other thread
        # too (billing follows the request, not the cpuset).
        blocked = used | self.reserved_cpus

        def whole(core) -> bool:
            return all(t not in blocked for t in core.threads)

        if prefer:
            mine = set(prefer.cpus)
            keep: list[int] = []
            for cores in self.topo.nodes.values():
                for core in cores:
                    if len(keep) < n and whole(core) and all(t in mine for t in core.threads):
                        keep += core.threads
            if len(keep) >= n:
                return sorted(keep)
        free_by_node = {node: [c for c in cores if whole(c)] for node, cores in self.topo.nodes.items()}
        all_gpu_nodes = {g.numa_node for g in self.topo.gpus}

        def node_order() -> list[int]:
            nodes = list(self.topo.nodes)
            if gpu_nodes:   # GPU instance: stay on the card's socket
                return sorted(nodes, key=lambda x: (x not in gpu_nodes, -self._free_threads(free_by_node[x], blocked)))
            # CPU-only: keep the GPU sockets for GPU instances when possible
            return sorted(nodes, key=lambda x: (x in all_gpu_nodes, -self._free_threads(free_by_node[x], blocked)))

        picked: list[int] = []
        for node in node_order():
            for core in free_by_node[node]:
                if len(picked) >= n:
                    break
                picked += core.threads
            if len(picked) >= n:
                return sorted(picked)
        raise AllocationError(f"CPU 不够：完整空闲的物理核只够 {len(picked)} 个线程，需要 {n} 个")

    @staticmethod
    def _free_threads(cores, blocked) -> int:
        return sum(1 for c in cores for t in c.threads if t not in blocked)
