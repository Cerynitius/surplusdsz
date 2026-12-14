"""Thin wrapper around the docker CLI."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path

from surplus_node.allocator import Allocation
from surplus_node import vcpu

LABEL = "surplus.instance"


class DockerError(Exception):
    pass


def docker(*args: str, timeout: float = 600, stdin: str | None = None) -> str:
    p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, input=stdin)
    if p.returncode != 0:
        raise DockerError((p.stderr or p.stdout).strip()[-800:])
    return p.stdout


def container_name(iid: str) -> str:
    return f"sd-{iid[:12]}"


# Bump when the security options baked into containers change: a stopped instance whose
# container was made with older options is recreated (system disk kept) on its next start.
# sec4: LXCFS /proc + own /sys/devices/system/cpu (an instance sees only its CPUs and memory)
# sec5: own /sys/devices/system/node; AppArmor surplus-instance (no host disks / per-node pages)
# sec6: HAMi preload also on whole cards (NVML shows only the instance's own processes)
# sec7: runtime surplus-runc (no tmpfs masks in df) + AppArmor denies host sensors/DMI/kernel info
# sec8: explicit --device for the NVIDIA nodes (a systemd daemon-reload no longer takes the GPUs away)
SECURITY_VERSION = "sec8"
INIT_SCRIPT = Path(__file__).resolve().parent / "assets" / "surplus-init"
BENCH_SCRIPT = Path(__file__).resolve().parent / "assets" / "surplus-bench"  # `surplus-bench` in every instance


def _sec() -> str:
    # created without LXCFS (it was down) -> recreated with it at the next start once it is up
    return SECURITY_VERSION + ("+lxcfs" if vcpu.lxcfs_ok() else "") + ("+aa" if vcpu.apparmor_ok() else "") + \
        ("+rt" if vcpu.apparmor_ok() and vcpu.runtime_ok() else "")


def gpu_signature(alloc: Allocation | None) -> str:
    """What is baked into a container at create time (security options, devices, HAMi limits)."""
    if not alloc or not alloc.gpus:
        return f"{_sec()}|none"
    return f"{_sec()}|" + json.dumps([[g.uuid, g.mem_limit_mib, g.sm_limit_pct] for g in alloc.gpus])


NVIDIA_CONTROL_NODES = ("/dev/nvidiactl", "/dev/nvidia-uvm", "/dev/nvidia-uvm-tools", "/dev/nvidia-modeset")


def nvidia_device_args(uuids: list[str]) -> list[str]:
    """`--device` for every node a CUDA process opens: the instance's own cards and the control nodes.

    With docker's systemd cgroup driver the device rules nvidia-container-runtime adds when the
    container starts are not part of the scope unit, so any `systemctl daemon-reload` on the host
    drops them and the container loses its GPUs (NVML "Unknown Error", cuInit 100) until it is
    restarted. Rules from --device are written into the unit and survive (NVIDIA's documented fix).
    """
    out = subprocess.run(["nvidia-smi", "--query-gpu=uuid,pci.bus_id", "--format=csv,noheader"],
                         capture_output=True, text=True, timeout=20, check=True).stdout
    # nvidia-smi gives 00000000:02:00.0; /proc/driver/nvidia wants 0000:02:00.0
    bus_of = {u.strip(): b.strip()[-12:].lower() for u, b in (l.split(",") for l in out.strip().splitlines())}
    nodes = []
    for u in uuids:
        info = Path(f"/proc/driver/nvidia/gpus/{bus_of[u]}/information").read_text()
        minor = int(re.search(r"Device Minor:\s*(\d+)", info).group(1))
        nodes.append(f"/dev/nvidia{minor}")
    nodes += [n for n in NVIDIA_CONTROL_NODES if os.path.exists(n)]
    return [a for n in nodes for a in ("--device", n)]


def create(*, iid: str, hostname: str, image: str, alloc: Allocation, ports: dict, data_dir: Path,
           inst_dir: Path, vgpu_lib: Path, password: str, ssh_pubkey: str | None) -> str:
    name = container_name(iid)
    shm = max(64, min(alloc.mem_mib // 2, 32 << 10))   # MiB
    write_secret(inst_dir, password)
    args = [
        "create", "--name", name, "--hostname", hostname[:63] or name,
        "--label", f"{LABEL}={iid}", "--init",
        # no raw sockets (ARP spoofing / sniffing other tenants on the bridge), no device nodes
        "--cap-drop", "NET_RAW", "--cap-drop", "MKNOD",
        # the kernel OOM killer takes instance processes before the platform and system services
        "--oom-score-adj", "500",
        "--cpuset-cpus", ",".join(map(str, alloc.cpus)), "--cpuset-mems", ",".join(map(str, alloc.mems)),
        "--memory", f"{alloc.mem_mib}m", "--memory-swap", f"{alloc.mem_mib}m",
        *cpu_quota_args(alloc),
        "--shm-size", f"{shm}m", "--pids-limit", "8192", "--ulimit", "memlock=-1:-1",
        "-p", f"{ports['ssh']}:22", "-p", f"{ports['jupyter']}:8888", "-p", f"{ports['app']}:6006",
        "-v", f"{data_dir}:/root/data",
        # the node's own init (TLS Jupyter, host keys) also for saved user images
        "-v", f"{INIT_SCRIPT}:/usr/local/bin/surplus-init:ro",
        "-v", f"{BENCH_SCRIPT}:/usr/local/bin/surplus-bench:ro",
        "-e", f"SURPLUS_PASSWORD={password}",
        # the current password (rotations go here; the environment keeps the first one)
        "-v", f"{inst_dir / 'secret'}:/run/surplus:ro",
        "-e", f"SURPLUS_SSH_PUBKEY={ssh_pubkey or ''}",
        # OMP/MKL thread counts are set by surplus-init from the live cpuset at every
        # start; a -e value here would go stale after `docker update` on resize
    ]
    if alloc.gpus:
        uuids = ",".join(g.uuid for g in alloc.gpus)
        args += ["--gpus", f'"device={uuids}"', "-e", "NVIDIA_DRIVER_CAPABILITIES=compute,utility"]
        try:
            args += nvidia_device_args([g.uuid for g in alloc.gpus])
        except (OSError, subprocess.SubprocessError, KeyError, AttributeError, ValueError) as e:
            # still a working GPU container; only a host daemon-reload would take its GPUs away
            print(f"surplus-node: no explicit NVIDIA --device for {name}: {e!r}", flush=True)
        # HAMi on every GPU instance: slices get their memory/SM limits from it, and all GPU
        # instances get NVML filtered to their own processes and utilisation (patched HAMi-core,
        # node/hami/); a whole card sets no limit, so nothing else changes for it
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
    vcpu.sync(name, alloc.cpus, alloc.mems, alloc.mem_mib << 20)
    args += vcpu.mounts(name)
    args.append(image)
    docker(*args)
    return name


def write_secret(inst_dir: Path, password: str) -> None:
    d = inst_dir / "secret"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    tmp = d / "password.tmp"
    tmp.write_text(password)
    os.chmod(tmp, 0o600)
    os.replace(tmp, d / "password")   # the directory is mounted, so a rename shows inside too


def has_secret_mount(name: str) -> bool:
    try:
        out = docker("inspect", "-f", "{{range .Mounts}}{{.Destination}} {{end}}", name, timeout=30)
    except DockerError:
        return False
    return "/run/surplus" in out.split()


def rotate_password(name: str, password: str) -> tuple[bool, list[str]]:
    """Change root's password and the Jupyter token in a running container. Returns whether
    Jupyter was restarted with the new token, and the authorized SSH keys found inside."""
    docker("exec", "-i", name, "chpasswd", stdin=f"root:{password}\n", timeout=60)
    restarted = False
    try:
        docker("exec", name, "grep", "-q", "new-password", "/usr/local/bin/surplus-init", timeout=30)
        docker("exec", "-i", name, "/usr/local/bin/surplus-init", "--new-password", stdin=password + "\n", timeout=60)
        restarted = True
    except DockerError:
        pass   # an older init script: root's password changed; Jupyter keeps its token until restart
    try:
        keys = docker("exec", name, "cat", "/root/.ssh/authorized_keys", timeout=30)
    except DockerError:
        keys = ""
    return restarted, [k.strip() for k in keys.splitlines() if k.strip() and not k.startswith("#")]


CPU_PERIOD_US = 100_000


def cpu_quota_args(alloc: Allocation) -> list[str]:
    """cpu.max for a fractional instance, none otherwise. --cpu-period/--cpu-quota rather than
    --cpus: `docker update --cpu-quota -1` clears it for good, while a --cpus value stays in the
    container's config (`--cpus 0` does not clear it) and comes back at the next start."""
    if alloc.cpu_quota is None:
        return ["--cpu-quota", "-1"]
    return ["--cpu-period", str(CPU_PERIOD_US), "--cpu-quota", str(int(round(alloc.cpu_quota * CPU_PERIOD_US)))]


# Start-up boost for fractional instances: for the first BOOST_S seconds after a start the CPU quota
# is lifted (the instance may use its whole thread) at a low cpu.weight, so starting sshd/Jupyter
# (a few CPU-seconds of Python imports, ~4x longer at 0.25 CPU) is quick, while busy neighbours on
# the shared thread still get their own quota first. Then the quota from the spec comes back.
BOOST_S = 30
BOOST_WEIGHT = 10


def _scope_dir(name: str) -> Path | None:
    cid = container_id(name)
    p = Path(f"/sys/fs/cgroup/system.slice/docker-{cid}.scope")
    return p if p.is_dir() else next(Path("/sys/fs/cgroup").glob(f"**/docker-{cid}.scope"), None)


def quota_line(alloc: Allocation) -> str:
    q = "max" if alloc.cpu_quota is None else str(int(round(alloc.cpu_quota * CPU_PERIOD_US)))
    return f"{q} {CPU_PERIOD_US}"


def apply_quota(name: str, alloc: Allocation) -> None:
    """Put the spec's cpu.max back (after a boost a node restart may have cut short)."""
    scope = _scope_dir(name)
    if scope:
        (scope / "cpu.max").write_text(quota_line(alloc))


def boot_boost(name: str, alloc: Allocation, seconds: float = BOOST_S) -> bool:
    if alloc.cpu_quota is None:
        return False
    try:
        scope = _scope_dir(name)
        if not scope:
            return False
        weight = (scope / "cpu.weight").read_text().strip()
        (scope / "cpu.weight").write_text(str(BOOST_WEIGHT))
        (scope / "cpu.max").write_text(f"max {CPU_PERIOD_US}")
    except (OSError, DockerError):
        return False

    def restore() -> None:
        try:
            (scope / "cpu.max").write_text(quota_line(alloc))
            (scope / "cpu.weight").write_text(weight)
        except OSError:
            pass        # container already gone
    t = threading.Timer(seconds, restore)
    t.daemon = True
    t.start()
    return True


# Disk IO for fractional instances: io.max on the physical disk under the instance storage, in
# proportion to the CPU quota (IO through the loop images is charged to the instance's cgroup at
# that disk). Whole-core instances are not limited. Proportional io.weight (iocost) was tried on
# this node's SSD and never engaged: its SLC cache makes the cost model and latency targets useless.
IO_MBPS_PER_CPU = 400
IO_IOPS_PER_CPU = 40_000
STORAGE_PATH = "/var/lib/surplus-node"


def storage_disk(path: str = STORAGE_PATH) -> str | None:
    """MAJ:MIN of the whole disk holding `path` (io.max takes disks, not partitions)."""
    st = os.stat(path)
    p = Path(f"/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}").resolve()
    if (p / "partition").exists():
        p = p.parent
    try:
        return (p / "dev").read_text().strip()
    except OSError:
        return None


def io_limit_line(alloc: Allocation, disk: str) -> str:
    if alloc.cpu_quota is None:
        return f"{disk} rbps=max wbps=max riops=max wiops=max"
    bps = int(alloc.cpu_quota * IO_MBPS_PER_CPU * 1_000_000)
    iops = int(alloc.cpu_quota * IO_IOPS_PER_CPU)
    return f"{disk} rbps={bps} wbps={bps} riops={iops} wiops={iops}"


def apply_io_limits(name: str, alloc: Allocation) -> str | None:
    disk = storage_disk()
    scope = _scope_dir(name)
    if not disk or not scope:
        return None
    line = io_limit_line(alloc, disk)
    (scope / "io.max").write_text(line)
    return line


def update_resources(name: str, alloc: Allocation) -> None:
    docker("update", "--cpuset-cpus", ",".join(map(str, alloc.cpus)),
           "--cpuset-mems", ",".join(map(str, alloc.mems)), *cpu_quota_args(alloc),
           "--memory", f"{alloc.mem_mib}m", "--memory-swap", f"{alloc.mem_mib}m", name)
    vcpu.sync(name, alloc.cpus, alloc.mems, alloc.mem_mib << 20)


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
            "created": d.get("Created"), "title": labels.get("surplus.title") or labels.get("org.opencontainers.image.title"),
            # images built from images/base carry surplus.jupyter=1|0; unknown (None) = assume it has one
            "jupyter": {"1": True, "0": False}.get(labels.get("surplus.jupyter", ""))}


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
    vcpu.drop(name)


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


def container_id(name: str) -> str:
    return docker("inspect", "--format", "{{.Id}}", name, timeout=30).strip()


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
