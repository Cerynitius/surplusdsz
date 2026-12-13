"""What an instance sees of the host: only its own CPUs and memory.

* /proc/{cpuinfo,stat,meminfo,uptime,loadavg,diskstats,swaps}: bind-mounted from LXCFS
  (/var/lib/lxcfs), which answers from the reading process's cgroup: the cpuset threads
  numbered from 0, the memory limit, the container's uptime and load.
* /sys/devices/system/cpu: LXCFS lists every host CPU there (htop then draws 88 meters, 86 of
  them "offline"), so the node writes its own tree per container: cpu0..cpu{n-1} for the
  threads in the cpuset, in cpuset order (the same numbering LXCFS uses in /proc/stat and
  /proc/cpuinfo), with the host's topology and cache files remapped to that numbering.
  The tree is rewritten in place whenever the cpuset changes (start, resize, CPU balloon);
  it is bind-mounted read-only, so a running container sees the change at once.
* /sys/devices/system/node: likewise per container (<container>.node): only the NUMA nodes its
  CPUs and memory sit on, numbered from 0, with cpulist/cpumap and distance remapped and meminfo
  made from the cgroup's memory limit and use (refreshed at every CPU balloon tick).
* /proc/{partitions,zoneinfo,buddyinfo,pagetypeinfo} and the sysfs block devices (the host's
  disks and per-node page counts): runc allows no bind mount over them, so the AppArmor profile
  surplus-instance (deploy/node/apparmor-surplus-instance) denies reading them.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from surplus_node.topology import format_cpulist, parse_cpulist

log = logging.getLogger(__name__)

LXCFS = Path("/var/lib/lxcfs")
LXCFS_PROC = ("cpuinfo", "diskstats", "loadavg", "meminfo", "stat", "swaps", "uptime")
HOST_CPU = Path("/sys/devices/system/cpu")
HOST_NODE = Path("/sys/devices/system/node")
APPARMOR_PROFILE = "surplus-instance"
_root = Path("/var/lib/surplus-node/vcpu")

TOPOLOGY_IDS = ("core_id", "physical_package_id", "die_id", "cluster_id", "book_id", "drawer_id")
TOPOLOGY_LISTS = ("thread_siblings", "core_siblings", "core_cpus", "package_cpus", "die_cpus", "cluster_cpus")
CACHE_FILES = ("level", "type", "size", "coherency_line_size", "ways_of_associativity", "number_of_sets",
               "physical_line_partition", "id", "allocation_policy", "write_policy")


def configure(data_root: Path) -> None:
    global _root
    _root = data_root / "vcpu"


def apparmor_ok() -> bool:
    try:
        return f"{APPARMOR_PROFILE} (enforce)" in Path("/sys/kernel/security/apparmor/profiles").read_text()
    except OSError:
        return False


# OCI runtime that drops runc's df-cluttering tmpfs masks (deploy/node/surplus-runc); only used
# together with the AppArmor profile, which denies those paths instead
RUNTIME = "surplus"
RUNTIME_PATH = Path("/usr/local/bin/surplus-runc")


def runtime_ok() -> bool:
    try:
        import json
        rt = json.loads(Path("/etc/docker/daemon.json").read_text()).get("runtimes", {})
        return RUNTIME in rt and RUNTIME_PATH.exists()
    except (OSError, ValueError):
        return False


def node_tree(container: str) -> Path:
    return _root / f"{container}.node"


def tree(container: str) -> Path:
    return _root / container


def lxcfs_ok() -> bool:
    try:
        return bool((LXCFS / "proc" / "meminfo").read_text())
    except OSError:
        return False


def mounts(container: str) -> list[str]:
    """docker create -v arguments; empty when LXCFS is not running (the instance then sees the host)."""
    if not lxcfs_ok():
        return []
    args: list[str] = []
    for f in LXCFS_PROC:
        if (LXCFS / "proc" / f).exists():
            args += ["-v", f"{LXCFS / 'proc' / f}:/proc/{f}:rw"]
    args += ["-v", f"{tree(container)}:/sys/devices/system/cpu:ro"]
    if HOST_NODE.is_dir():
        node_tree(container).mkdir(parents=True, exist_ok=True)
        args += ["-v", f"{node_tree(container)}:/sys/devices/system/node:ro"]
    if apparmor_ok():
        args += ["--security-opt", f"apparmor={APPARMOR_PROFILE}"]
        if runtime_ok():
            args += ["--runtime", RUNTIME]
    return args


def _mask(idx: list[int], n: int) -> str:
    """Kernel cpumask text: 32-bit hex words, most significant first, comma separated."""
    words = max(1, (n + 31) // 32)
    v = 0
    for i in idx:
        v |= 1 << i
    return ",".join(f"{(v >> (32 * w)) & 0xFFFFFFFF:08x}" for w in reversed(range(words)))


def _read(p: Path) -> str | None:
    try:
        return p.read_text().strip()
    except OSError:
        return None


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    if _read(p) == text:
        return
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(text + "\n")
    os.replace(tmp, p)


def sync(container: str, cpus: list[int], mems: list[int] | None = None, mem_bytes: int | None = None,
         scope: Path | None = None) -> bool:
    """Make the container's CPU and NUMA trees show exactly these host threads (and memory nodes,
    with the cgroup's limit and use when its scope is known). True if the CPU tree changed."""
    changed = _sync_cpu(container, cpus)
    try:
        _sync_node(container, sorted(set(cpus)), mems, mem_bytes, scope)
    except (OSError, ValueError) as e:
        log.debug("NUMA tree of %s: %s", container, e)
    return changed


def _host_nodes() -> dict[int, list[int]]:
    """host NUMA node -> its CPUs"""
    out: dict[int, list[int]] = {}
    for p in sorted(HOST_NODE.glob("node[0-9]*")):
        out[int(p.name[4:])] = parse_cpulist(_read(p / "cpulist") or "")
    return out


def _cg(scope: Path | None, name: str) -> str | None:
    return _read(scope / name) if scope is not None else None


def _sync_node(container: str, cpus: list[int], mems: list[int] | None, mem_bytes: int | None,
               scope: Path | None) -> None:
    if not HOST_NODE.is_dir():
        return
    host = _host_nodes()
    of_cpu = {c: n for n, cs in host.items() for c in cs}
    live_mems = _cg(scope, "cpuset.mems.effective")
    if live_mems:
        mems = parse_cpulist(live_mems)
    mems = sorted(set(mems or [])) or sorted({of_cpu[c] for c in cpus if c in of_cpu}) or sorted(host)[:1]
    nodes = sorted({of_cpu[c] for c in cpus if c in of_cpu} | set(mems))
    nidx = {h: k for k, h in enumerate(nodes)}
    cidx = {h: k for k, h in enumerate(cpus)}
    n = len(cpus)
    d = node_tree(container)
    d.mkdir(parents=True, exist_ok=True)
    every = format_cpulist(list(range(len(nodes))))
    for name in ("online", "possible"):
        _write(d / name, every)
    with_cpu = [nidx[x] for x in nodes if any(of_cpu.get(c) == x for c in cpus)]
    with_mem = [nidx[x] for x in mems if x in nidx]
    _write(d / "has_cpu", format_cpulist(with_cpu))
    for name in ("has_memory", "has_normal_memory"):
        _write(d / name, format_cpulist(with_mem))
    # memory: the cgroup's limit and use, split evenly over the memory nodes
    limit = _cg(scope, "memory.max")
    total = int(limit) if limit and limit.isdigit() else mem_bytes
    used = _cg(scope, "memory.current")
    used_b = int(used) if used and used.isdigit() else 0
    order = sorted(host)
    for x in nodes:
        k = nidx[x]
        nd = d / f"node{k}"
        mine = [cidx[c] for c in cpus if of_cpu.get(c) == x]
        _write(nd / "cpulist", format_cpulist(mine))
        _write(nd / "cpumap", _mask(mine, n))
        row = (_read(HOST_NODE / f"node{x}" / "distance") or "").split()
        if len(row) == len(order):
            _write(nd / "distance", " ".join(row[order.index(y)] for y in nodes))
        else:
            _write(nd / "distance", " ".join("10" if y == x else "20" for y in nodes))
        if total and x in mems:
            t_kb, u_kb = total // len(mems) // 1024, min(used_b, total) // len(mems) // 1024
        else:
            t_kb = u_kb = 0
        _write(nd / "meminfo", "\n".join(f"Node {k} {key}:{val:>16} kB" for key, val in
                                         (("MemTotal", t_kb), ("MemFree", t_kb - u_kb), ("MemUsed", u_kb))))
        for c in mine:      # nodeK/cpuJ -> ../../cpu/cpuJ, as in the kernel's tree
            link = nd / f"cpu{c}"
            if not link.is_symlink():
                link.symlink_to(f"../../cpu/cpu{c}")
        for link in nd.glob("cpu[0-9]*"):
            if link.is_symlink() and int(link.name[3:]) not in mine:
                link.unlink()
    for extra in d.glob("node[0-9]*"):
        if extra.is_dir() and int(extra.name[4:]) >= len(nodes):
            shutil.rmtree(extra, ignore_errors=True)
    # cpuJ/nodeK -> ../../node/nodeK in the CPU tree
    cd = tree(container)
    for c in cpus:
        k = nidx.get(of_cpu.get(c, -1))
        cdir = cd / f"cpu{cidx[c]}"
        if k is None or not cdir.is_dir():
            continue
        want = f"node{k}"
        for link in cdir.glob("node[0-9]*"):
            if link.name != want:
                link.unlink()
        if not (cdir / want).is_symlink():
            (cdir / want).symlink_to(f"../../node/{want}")


def _sync_cpu(container: str, cpus: list[int]) -> bool:
    cpus = sorted(set(cpus))
    d = tree(container)
    mark = d / ".host_cpus"
    if _read(mark) == format_cpulist(cpus) and (d / "online").exists():
        return False
    d.mkdir(parents=True, exist_ok=True)
    n = len(cpus)
    index = {h: k for k, h in enumerate(cpus)}

    def remap(text: str | None) -> list[int]:
        return sorted(index[h] for h in parse_cpulist(text or "") if h in index)

    every = format_cpulist(list(range(n))) if n else ""
    for name in ("online", "possible", "present"):
        _write(d / name, every)
    _write(d / "offline", "")
    _write(d / "isolated", "")
    _write(d / "kernel_max", _read(HOST_CPU / "kernel_max") or "8191")
    for k, h in enumerate(cpus):
        src, dst = HOST_CPU / f"cpu{h}", d / f"cpu{k}"
        _write(dst / "online", "1")
        for f in TOPOLOGY_IDS:
            v = _read(src / "topology" / f)
            if v is not None:
                _write(dst / "topology" / f, v)
        for f in TOPOLOGY_LISTS:
            v = _read(src / "topology" / f"{f}_list")
            if v is not None:
                idx = remap(v)
                _write(dst / "topology" / f"{f}_list", format_cpulist(idx))
                _write(dst / "topology" / f, _mask(idx, n))
        cache = src / "cache"
        if cache.is_dir():
            for ix in sorted(cache.glob("index*")):
                for f in CACHE_FILES:
                    v = _read(ix / f)
                    if v is not None:
                        _write(dst / "cache" / ix.name / f, v)
                idx = remap(_read(ix / "shared_cpu_list"))
                _write(dst / "cache" / ix.name / "shared_cpu_list", format_cpulist(idx))
                _write(dst / "cache" / ix.name / "shared_cpu_map", _mask(idx, n))
    # threads taken away (resize down, balloon handing borrowed threads back)
    for extra in d.glob("cpu[0-9]*"):
        if extra.is_dir() and int(extra.name[3:]) >= n:
            shutil.rmtree(extra, ignore_errors=True)
    _write(mark, format_cpulist(cpus))
    return True


def drop(container: str) -> None:
    shutil.rmtree(tree(container), ignore_errors=True)
    shutil.rmtree(node_tree(container), ignore_errors=True)
