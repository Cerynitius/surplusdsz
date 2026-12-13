"""Files on an instance's data disk (/root/data inside it) from the platform: list a directory and
upload in chunks. Works whether the instance is running or not (the disk stays loop-mounted on
the host).

The disk's contents belong to the tenant, who may have planted symlinks in it. Every path is
therefore walked one component at a time from the mount's root with O_NOFOLLOW, and the file is
opened relative to its directory, so nothing here ever follows a link out of the disk. Hard links
cannot point outside either: the disk is its own filesystem.

Upload protocol: PUT chunks in order (offset 0, then offset = bytes so far) into a hidden
".surplus-upload.<name>" next to the target; the chunk that reaches `total` renames it into place.
Re-sending a chunk (a retry after a network error) rewrites from its offset.
"""
from __future__ import annotations

import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path

MAX_CHUNK = 16 << 20
MAX_LIST = 2000
TMP_PREFIX = ".surplus-upload."


class FileError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.msg, self.status = msg, status


def parts(rel: str) -> list[str]:
    out = []
    for p in (rel or "").replace("\\", "/").split("/"):
        if p in ("", "."):
            continue
        if p == ".." or "\0" in p or len(p.encode()) > 255:
            raise FileError("路径不对：不能有 ..，每一段不超过 255 字节")
        out.append(p)
    if len(out) > 64:
        raise FileError("目录层数太多")
    return out


def _is_mount(root: Path) -> bool:
    try:
        return root.stat().st_dev != root.parent.stat().st_dev
    except OSError:
        return False


@contextmanager
def _dir(root: Path, names: list[str], create: bool = False):
    """fd of root/names... reached without following any symlink."""
    if not _is_mount(root):
        # an unmounted disk leaves a plain directory on the host disk: never write there
        raise FileError("数据盘没有挂载，稍后再试", 409)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for n in names:
            if create:
                try:
                    os.mkdir(n, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                nfd = os.open(n, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                raise FileError(f"目录不存在：{n}", 404)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise FileError(f"{n} 不是目录（或是符号链接）", 409)
                raise
            os.close(fd)
            fd = nfd
        yield fd
    finally:
        os.close(fd)


def listdir(root: Path, rel: str) -> dict:
    with _dir(root, parts(rel)) as fd:
        entries = []
        with os.scandir(fd) as it:
            for e in it:
                if e.name.startswith(TMP_PREFIX):
                    continue
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                kind = "dir" if stat.S_ISDIR(st.st_mode) else "link" if stat.S_ISLNK(st.st_mode) \
                    else "file" if stat.S_ISREG(st.st_mode) else "other"
                entries.append({"name": e.name, "kind": kind, "size": st.st_size if kind == "file" else None,
                                "mtime": int(st.st_mtime)})
                if len(entries) > MAX_LIST:
                    break
        vfs = os.statvfs(fd)
    entries.sort(key=lambda x: (x["kind"] != "dir", x["name"].lower()))
    return {"path": "/".join(parts(rel)), "entries": entries[:MAX_LIST], "truncated": len(entries) > MAX_LIST,
            "free_bytes": vfs.f_bavail * vfs.f_frsize, "total_bytes": vfs.f_blocks * vfs.f_frsize}


def _tmp_name(name: str) -> str:
    t = TMP_PREFIX + name
    return t if len(t.encode()) <= 255 else TMP_PREFIX + name.encode()[:200].decode(errors="ignore")


def write_chunk(root: Path, rel: str, offset: int, total: int, data: bytes, overwrite: bool) -> dict:
    names = parts(rel)
    if not names:
        raise FileError("要给出文件名")
    if offset < 0 or total < 0 or offset + len(data) > total:
        raise FileError("分块的位置或总大小不对")
    if len(data) > MAX_CHUNK:
        raise FileError("单个分块太大", 413)
    if not data and offset != total:
        raise FileError("空分块")
    name, tmp = names[-1], _tmp_name(names[-1])
    if name.startswith(TMP_PREFIX):
        raise FileError("文件名不能以 .surplus-upload. 开头")
    with _dir(root, names[:-1], create=True) as dfd:
        if offset == 0:
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    raise FileError(f"已经有同名的目录：{name}", 409)
                if not overwrite:
                    raise FileError(f"已经有同名文件：{name}", 409)
            except FileNotFoundError:
                pass
            vfs = os.statvfs(dfd)
            try:
                old = os.stat(tmp, dir_fd=dfd, follow_symlinks=False).st_size
            except FileNotFoundError:
                old = 0
            if vfs.f_bavail * vfs.f_frsize + old < total:
                free = vfs.f_bavail * vfs.f_frsize / 2**30
                raise FileError(f"数据盘空间不够：还剩 {free:.1f} GB，文件 {total / 2**30:.1f} GB", 507)
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
        else:
            flags = os.O_WRONLY | os.O_NOFOLLOW
        try:
            fd = os.open(tmp, flags, 0o644, dir_fd=dfd)
        except FileNotFoundError:
            # the last chunk sent again after its answer got lost: the file is already in place
            if offset + len(data) == total:
                try:
                    st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                    if stat.S_ISREG(st.st_mode) and st.st_size == total:
                        return {"received": total, "done": True}
                except FileNotFoundError:
                    pass
            raise FileError("这次上传已经中断，请重新上传这个文件", 409)
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise FileError("上传用的临时文件被换成了符号链接", 409)
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise FileError("上传用的临时文件不是普通文件", 409)
            if st.st_size < offset:
                raise FileError(f"分块不连续：已收到 {st.st_size} 字节", 409)
            try:
                os.ftruncate(fd, offset)
                if data:
                    os.pwrite(fd, data, offset)
            except OSError as e:
                if e.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise FileError("数据盘写满了", 507)
                raise
            done = offset + len(data) == total
            if done:
                os.fsync(fd)
        finally:
            os.close(fd)
        if done:
            try:
                os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
            except IsADirectoryError:
                raise FileError(f"已经有同名的目录：{name}", 409)
    return {"received": offset + len(data), "done": done}


def cancel(root: Path, rel: str) -> None:
    names = parts(rel)
    if not names:
        return
    try:
        with _dir(root, names[:-1]) as dfd:
            os.unlink(_tmp_name(names[-1]), dir_fd=dfd)
    except (FileError, FileNotFoundError):
        pass
