"""Hard limit on an instance's system disk (its container's writable layer).

Docker here uses the containerd image store: every container's writable layer is a snapshot
directory .../io.containerd.snapshotter.v1.overlayfs/snapshots/<n>/{fs,work}. When that tree
lives on XFS mounted with prjquota (deploy/node/rootfs-xfs-migrate.sh), each instance's snapshot
directory gets its own project with a block limit:

* writes past the limit fail with "Disk quota exceeded" inside the instance only;
* `df /` inside the instance shows the limit as its size (XFS statfs reports the project
  quota of a PROJINHERIT directory, and overlayfs answers statfs from its upper directory).

On any other filesystem (plain ext4 before the migration) nothing is set and the limit stays
advisory (the page shows rootfs_soft_limit_gb as a suggestion).
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

GiB = 1 << 30


def upperdir(container_id: str) -> Path | None:
    """Writable layer of a created or running container (containerd namespace moby)."""
    try:
        out = subprocess.run(["ctr", "-n", "moby", "snapshots", "--snapshotter", "overlayfs", "mounts",
                              "/surplus-unused", container_id], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"upperdir=([^,\s]+)", out.stdout)
    return Path(m.group(1)) if m else None


def _unescape(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def filesystem(path: Path, mountinfo: str | None = None) -> tuple[str, str, set[str]] | None:
    """(mount point, fs type, super options) of the filesystem holding path."""
    if mountinfo is None:
        try:
            mountinfo = Path("/proc/self/mountinfo").read_text()
        except OSError:
            return None
    p = str(path)
    best = None
    for line in mountinfo.splitlines():
        left, _, right = line.partition(" - ")
        f, r = left.split(), right.split()
        if len(f) < 5 or len(r) < 3:
            continue
        mp = _unescape(f[4])
        if p == mp or p.startswith(mp.rstrip("/") + "/"):
            if best is None or len(mp) >= len(best[0]):
                best = (mp, r[0], set(r[2].split(",")) | set(f[5].split(",")))
    return best


def quota_capable(path: Path, mountinfo: str | None = None) -> str | None:
    """Mount point if path is on XFS with project quota enforced, else None."""
    fs = filesystem(path, mountinfo)
    if fs and fs[1] == "xfs" and fs[2] & {"prjquota", "pquota"}:
        return fs[0]
    return None


def project_id(iid: str) -> int:
    """Stable per instance: the first 7 hex digits of its id, above the ids people use by hand."""
    hexpart = re.sub(r"[^0-9a-f]", "", iid.lower())[:7] or "0"
    return 1_000_000 + int(hexpart, 16)


def _xfs_quota(mp: str, *cmds: str) -> str:
    args = ["xfs_quota", "-x"]
    for c in cmds:
        args += ["-c", c]
    r = subprocess.run(args + [mp], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise OSError(f"xfs_quota: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


def usage(mp: str, pid: int) -> tuple[int, int]:
    """(used, hard limit) of a project in bytes (0, 0 when it has neither)."""
    out = _xfs_quota(mp, "report -p -b -N -n")
    for line in out.splitlines():
        f = line.split()
        if f and f[0] in (f"#{pid}", str(pid)) and len(f) > 3 and f[1].isdigit() and f[3].isdigit():
            return int(f[1]) * 1024, int(f[3]) * 1024
    return 0, 0


def projid_of(path: Path) -> int | None:
    try:
        r = subprocess.run(["xfs_io", "-c", "lsproj", str(path)], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"projid\s*=\s*(\d+)", r.stdout)
    return int(m.group(1)) if m else None


SNAP_ROOT = Path("/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs")
ROOTFS_IMAGE = Path("/var/lib/surplus-rootfs.xfs")  # rootfs-xfs-migrate.sh's IMG
_capable: tuple[float, bool] | None = None


def enforced() -> bool:
    """Are system-disk limits hard on this node (snapshots on XFS with project quota)? Cached 60 s."""
    import time
    global _capable
    if _capable is None or time.monotonic() - _capable[0] > 60:
        _capable = (time.monotonic(), quota_capable(SNAP_ROOT) is not None)
    return _capable[1]


def apply(iid: str, container_id: str, limit_gb: int) -> str | None:
    """Put the container's writable layer under a project quota of limit_gb (a layer that already
    holds more gets what it holds + 5 GB, so it is not cut off mid-write). Returns a
    note for the event log, or None when the layer is not on a quota-capable filesystem."""
    up = upperdir(container_id)
    if up is None:
        return None
    snap = up.parent  # snapshots/<n>: fs (upper) + work, which overlayfs also writes to
    mp = quota_capable(snap)
    if mp is None:
        return None
    pid = project_id(iid)
    tagged = projid_of(snap) == pid and projid_of(up) == pid
    if not tagged:
        _xfs_quota(mp, f"project -s -p {snap} {pid}")  # walks the layer: only when not done yet
    used, hard = usage(mp, pid)
    limit = limit_gb * GiB if used <= limit_gb * GiB else used + 5 * GiB
    if tagged and hard and (hard == limit or limit_gb * GiB < hard and used > limit_gb * GiB):
        return None  # already in place (an over-limit layer keeps the room it was given)
    _xfs_quota(mp, f"limit -p bhard={limit // (1 << 20)}m {pid}")
    return f"system disk limit {limit / GiB:.0f} GB (project {pid}, used {used / GiB:.1f} GB)"
