"""Thin wrapper around the docker CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from surplus_node.allocator import Allocation

LABEL = "surplus.instance"


class DockerError(Exception):
    pass


def docker(*args: str, timeout: float = 600) -> str:
    p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise DockerError((p.stderr or p.stdout).strip()[-800:])
    return p.stdout


def container_name(iid: str) -> str:
    return f"sd-{iid[:12]}"


# Bump when the security options baked into containers change: a stopped instance whose
# container was made with older options is recreated (system disk kept) on its next start.
SECURITY_VERSION = "sec3"
INIT_SCRIPT = Path(__file__).resolve().parent / "assets" / "surplus-init"


def gpu_signature(alloc: Allocation | None) -> str:
    """What is baked into a container at create time (security options, devices, HAMi limits)."""
    if not alloc or not alloc.gpus:
        return f"{SECURITY_VERSION}|none"
    return f"{SECURITY_VERSION}|" + json.dumps([[g.uuid, g.mem_limit_mib, g.sm_limit_pct] for g in alloc.gpus])


def create(*, iid: str, hostname: str, image: str, alloc: Allocation, ports: dict, data_dir: Path,
           inst_dir: Path, vgpu_lib: Path, password: str, ssh_pubkey: str | None) -> str:
    name = container_name(iid)
    shm = max(1, min(alloc.mem_gb // 2, 32))
    args = [
        "create", "--name", name, "--hostname", hostname[:63] or name,
        "--label", f"{LABEL}={iid}", "--init",
        # no raw sockets (ARP spoofing / sniffing other tenants on the bridge), no device nodes
        "--cap-drop", "NET_RAW", "--cap-drop", "MKNOD",
        # the kernel OOM killer takes instance processes before the platform and system services
        "--oom-score-adj", "500",
        "--cpuset-cpus", ",".join(map(str, alloc.cpus)), "--cpuset-mems", ",".join(map(str, alloc.mems)),
        "--memory", f"{alloc.mem_gb}g", "--memory-swap", f"{alloc.mem_gb}g",
        "--shm-size", f"{shm}g", "--pids-limit", "8192", "--ulimit", "memlock=-1:-1",
        "-p", f"{ports['ssh']}:22", "-p", f"{ports['jupyter']}:8888", "-p", f"{ports['app']}:6006",
        "-v", f"{data_dir}:/root/data",
        # the node's own init (TLS Jupyter, host keys) also for saved user images
        "-v", f"{INIT_SCRIPT}:/usr/local/bin/surplus-init:ro",
        "-e", f"SURPLUS_PASSWORD={password}",
        "-e", f"SURPLUS_SSH_PUBKEY={ssh_pubkey or ''}",
        # OMP/MKL thread counts are set by surplus-init from the live cpuset at every
        # start; a -e value here would go stale after `docker update` on resize
    ]
    if alloc.gpus:
        uuids = ",".join(g.uuid for g in alloc.gpus)
        args += ["--gpus", f'"device={uuids}"', "-e", "NVIDIA_DRIVER_CAPABILITIES=compute,utility"]
        limited = [g for g in alloc.gpus if g.mem_limit_mib is not None]
        if limited:
            hami = inst_dir / "hami"
            hami.mkdir(parents=True, exist_ok=True)
            preload = inst_dir / "ld.so.preload"
            preload.write_text("/usr/local/hami/libvgpu.so\n")
            args += [
                "-v", f"{vgpu_lib}:/usr/local/hami/libvgpu.so:ro",
                "-v", f"{preload}:/etc/ld.so.preload:ro",
                "-v", f"{hami}:/var/run/hami",
                "-e", "CUDA_DEVICE_MEMORY_SHARED_CACHE=/var/run/hami/cudevshr.cache",
                "-e", "LIBCUDA_LOG_LEVEL=0",
            ]
            for i, g in enumerate(alloc.gpus):
                if g.mem_limit_mib is not None:
                    args += ["-e", f"CUDA_DEVICE_MEMORY_LIMIT_{i}={g.mem_limit_mib}m",
                             "-e", f"CUDA_DEVICE_SM_LIMIT_{i}={g.sm_limit_pct}"]
    args.append(image)
    docker(*args)
    return name


def update_resources(name: str, alloc: Allocation) -> None:
    docker("update", "--cpuset-cpus", ",".join(map(str, alloc.cpus)),
           "--cpuset-mems", ",".join(map(str, alloc.mems)),
           "--memory", f"{alloc.mem_gb}g", "--memory-swap", f"{alloc.mem_gb}g", name)


def snapshot(name: str, iid: str) -> str:
    """Commit the container's writable layer so it can be recreated with a new GPU config."""
    tag = f"surplus-snap/{iid[:12]}:latest"
    docker("commit", "--pause=false", name, tag, timeout=3600)
    return tag


def commit_image(name: str, tag: str) -> None:
    """Save a (stopped) instance's system disk as an image the owner can start new
    instances from. Login secrets passed at create time are blanked in the image's
    config: every new container gets its own through -e anyway."""
    docker("commit", "--pause=false",
           "--change", "ENV SURPLUS_PASSWORD=", "--change", "ENV SURPLUS_SSH_PUBKEY=",
           name, tag, timeout=7200)


def image_info(tag: str) -> dict:
    """Size (GB, including the layers it shares with its base) and the title label."""
    d = json.loads(docker("image", "inspect", "--format", "{{json .}}", tag, timeout=60))
    labels = (d.get("Config") or {}).get("Labels") or {}
    return {"tag": tag, "size_gb": round(d.get("Size", 0) / 1e9, 2),
            "created": d.get("Created"), "title": labels.get("surplus.title") or labels.get("org.opencontainers.image.title")}


def list_tags(repo_prefixes: list[str]) -> list[str]:
    out = docker("images", "--format", "{{.Repository}}:{{.Tag}}", timeout=60)
    return sorted({t for t in out.split() if not t.endswith(":<none>")
                   and any(t.split(":")[0] == p or t.startswith(p.rstrip("/") + "/") and p.endswith("/")
                           for p in repo_prefixes)})


def containers_using(tag: str) -> list[str]:
    out = docker("ps", "-a", "--filter", f"ancestor={tag}", "--format", "{{.Names}}", timeout=60)
    return out.split()


def layer_count(image: str) -> int:
    return len(json.loads(docker("image", "inspect", "--format", "{{json .RootFS.Layers}}", image)))


def start(name: str) -> None:
    docker("start", name)


def stop(name: str, timeout: int = 20) -> None:
    docker("stop", "-t", str(timeout), name)


def remove(name: str) -> None:
    docker("rm", "-f", name)


def remove_image(tag: str) -> None:
    try:
        docker("rmi", tag)
    except DockerError:
        pass


def image_exists(tag: str) -> bool:
    try:
        docker("image", "inspect", "--format", "{{.Id}}", tag, timeout=30)
        return True
    except DockerError:
        return False


def exists(name: str) -> bool:
    try:
        docker("inspect", "--format", "{{.Id}}", name, timeout=30)
        return True
    except DockerError:
        return False


def is_running(name: str) -> bool:
    try:
        return docker("inspect", "--format", "{{.State.Running}}", name, timeout=30).strip() == "true"
    except DockerError:
        return False


def container_ids() -> dict[str, str]:
    """full container id -> instance id, for every surplus container."""
    out = docker("ps", "-a", "--no-trunc", "--filter", f"label={LABEL}", "--format",
                 '{{.ID}} {{.Label "' + LABEL + '"}}', timeout=60)
    res = {}
    for line in out.splitlines():
        cid, iid = line.split()
        res[cid] = iid
    return res


def rootfs_sizes() -> dict[str, float]:
    """instance id -> writable layer size in GB (slow-ish: run rarely)."""
    out = docker("ps", "-a", "--size", "--filter", f"label={LABEL}", "--format",
                 '{{.Label "' + LABEL + '"}}\t{{.Size}}', timeout=300)
    res = {}
    for line in out.splitlines():
        iid, size = line.split("\t")
        res[iid] = _parse_size(size.split(" ")[0])
    return res


def _parse_size(s: str) -> float:
    units = {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
    for u in sorted(units, key=len, reverse=True):
        if s.endswith(u):
            return float(s[: -len(u)]) * units[u] / 1024**3
    return 0.0
