"""Read the host's CPU / NUMA / memory / GPU layout from sysfs and nvidia-smi."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SYS_CPU = Path("/sys/devices/system/cpu")
SYS_NODE = Path("/sys/devices/system/node")


def parse_cpulist(text: str) -> list[int]:
    out: list[int] = []
    for part in text.strip().split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def format_cpulist(cpus: list[int]) -> str:
    return ",".join(str(c) for c in sorted(cpus))


@dataclass
class Core:
    """One physical core and its hardware threads."""
    node: int
    threads: list[int]


@dataclass
class Gpu:
    index: int
    uuid: str
    name: str
    bus_id: str
    memory_mib: int
    numa_node: int


@dataclass
class Topology:
    cpu_model: str
    nodes: dict[int, list[Core]] = field(default_factory=dict)
    mem_total_gb: float = 0.0
    gpus: list[Gpu] = field(default_factory=list)

    @property
    def all_threads(self) -> list[int]:
        return sorted(t for cores in self.nodes.values() for c in cores for t in c.threads)

    def node_of(self, cpu: int) -> int:
        for n, cores in self.nodes.items():
            for c in cores:
                if cpu in c.threads:
                    return n
        raise KeyError(cpu)


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def _mem_total_gb() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) / 1024 / 1024
    return 0.0


def read_gpus() -> list[Gpu]:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,uuid,name,pci.bus_id,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.strip().splitlines():
        idx, uuid, name, bus, mem = [x.strip() for x in line.split(",")]
        # nvidia-smi gives 00000000:02:00.0; sysfs wants 0000:02:00.0
        sysfs_bus = bus[-12:].lower()
        try:
            numa = int(Path(f"/sys/bus/pci/devices/{sysfs_bus}/numa_node").read_text())
        except (OSError, ValueError):
            numa = 0
        gpus.append(Gpu(int(idx), uuid, name, bus, int(mem), max(numa, 0)))
    return gpus


def read_topology() -> Topology:
    topo = Topology(cpu_model=_cpu_model(), mem_total_gb=_mem_total_gb(), gpus=read_gpus())
    seen: set[int] = set()
    node_dirs = sorted(SYS_NODE.glob("node[0-9]*")) or [None]
    for nd in node_dirs:
        if nd is None:
            node, cpus = 0, parse_cpulist((SYS_CPU / "online").read_text())
        else:
            node, cpus = int(nd.name[4:]), parse_cpulist((nd / "cpulist").read_text())
        cores: list[Core] = []
        for cpu in cpus:
            if cpu in seen:
                continue
            sib = parse_cpulist((SYS_CPU / f"cpu{cpu}/topology/thread_siblings_list").read_text())
            seen.update(sib)
            cores.append(Core(node=node, threads=sorted(sib)))
        topo.nodes[node] = cores
    return topo
