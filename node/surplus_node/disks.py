"""Per-instance data disk: a sparse ext4 image, loop-mounted on the host and
bind-mounted into the container at /root/data. The image size is a hard quota."""

from __future__ import annotations

import subprocess
from pathlib import Path


def _run(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def paths(root: Path, iid: str) -> tuple[Path, Path]:
    d = root / "instances" / iid
    return d / "data.img", d / "data"


def create(root: Path, iid: str, size_gb: int) -> Path:
    img, mnt = paths(root, iid)
    img.parent.mkdir(parents=True, exist_ok=True)
    if not img.exists():
        with open(img, "wb") as f:
            f.truncate(size_gb * 1024**3)
        # -m 0: no root-reserved blocks; lazy init keeps creation instant.
        _run("mkfs.ext4", "-q", "-F", "-m", "0", "-E", "lazy_itable_init=1,lazy_journal_init=1", str(img))
    return mount(root, iid)


def is_mounted(mnt: Path) -> bool:
    return subprocess.run(["mountpoint", "-q", str(mnt)]).returncode == 0


def mount(root: Path, iid: str) -> Path:
    img, mnt = paths(root, iid)
    mnt.mkdir(parents=True, exist_ok=True)
    if not is_mounted(mnt):
        _run("mount", "-o", "loop,noatime", str(img), str(mnt))
    dev = loop_devices().get(str(img))
    if dev:
        direct_io(dev)
    return mnt


# Loop devices must use direct I/O on their image file. Without it the loop worker writes through
# the host page cache, and those dirty pages are charged to the memory cgroup of the instance
# that wrote: a 2 GB instance writing 2 GB fast filled its limit with dirty pages the loop worker
# (GFP_NOIO) could not write back, and the kernel OOM-killed every process in it (seen 12-13
# with fio on the XFS system-disk loop). With direct I/O only the filesystem on top caches, and
# its normal per-cgroup dirty throttling applies.
def loop_devices() -> dict[str, str]:
    """backing file -> /dev/loopN for every bound loop device."""
    out = {}
    for f in Path("/sys/block").glob("loop*/loop/backing_file"):
        try:
            out[f.read_text().strip()] = "/dev/" + f.parent.parent.name
        except OSError:
            pass
    return out


def direct_io(dev: str) -> bool:
    """Switch a loop device to direct I/O (idempotent, works while mounted). False if it failed."""
    flag = Path("/sys/block") / Path(dev).name / "loop" / "dio"
    try:
        if flag.read_text().strip() == "1":
            return True
        subprocess.run(["losetup", "--direct-io=on", dev], check=True, capture_output=True, timeout=60)
        return flag.read_text().strip() == "1"
    except (OSError, subprocess.SubprocessError):
        return False


def direct_io_all(root: Path, extra: list[str] = ()) -> list[str]:
    """Every instance data disk under root plus `extra` image files; returns devices that failed."""
    failed = []
    for back, dev in loop_devices().items():
        if back.startswith(str(root) + "/") or back in extra:
            if not direct_io(dev):
                failed.append(dev)
    return failed


def resize(root: Path, iid: str, size_gb: int) -> None:
    """Grow only (shrinking ext4 online is not supported)."""
    img, mnt = paths(root, iid)
    if size_gb * 1024**3 <= img.stat().st_size:
        return
    with open(img, "r+b") as f:
        f.truncate(size_gb * 1024**3)
    loopdev = _run("findmnt", "-no", "SOURCE", str(mnt)).strip()
    _run("losetup", "-c", loopdev)
    _run("resize2fs", loopdev)


def usage_gb(root: Path, iid: str) -> tuple[float, float]:
    _, mnt = paths(root, iid)
    if not is_mounted(mnt):
        return 0.0, 0.0
    out = _run("df", "-B1", "--output=used,size", str(mnt)).splitlines()[1].split()
    return int(out[0]) / 1024**3, int(out[1]) / 1024**3


def destroy(root: Path, iid: str) -> None:
    img, mnt = paths(root, iid)
    if is_mounted(mnt):
        _run("umount", str(mnt))
    if img.exists():
        img.unlink()
    for p in sorted(img.parent.rglob("*"), reverse=True):
        if p.is_dir():
            p.rmdir()
        else:
            p.unlink()
    if img.parent.exists():
        img.parent.rmdir()
