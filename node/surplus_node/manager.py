"""Instance lifecycle: create / start / stop / resize / delete."""

from __future__ import annotations

import secrets
import socket
import string
import threading
import time
from pathlib import Path

from surplus_node import disks, docker_ops, rootquota, vcpu
from surplus_node.allocator import Allocation, AllocationError, Allocator, Spec, check_spec, slice_frac
from surplus_node.config import NodeSettings
from surplus_node.state import Instance, State
from surplus_node.topology import Topology


class InstanceError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def _password(n: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


class Manager:
    def __init__(self, settings: NodeSettings, topo: Topology, state: State):
        self.s = settings
        self.topo = topo
        self.state = state
        self.alloc = Allocator(topo, settings.reserved_cpu_set, settings.reserved_mem_gb,
                               settings.gpu_slices, settings.gpu_ctx_mib, settings.gpu_min_mem_mib,
                               settings.gpu_min_sm_pct, settings.gpu_max_tenants)
        # one lifecycle operation at a time: allocation decisions must not race
        self.lock = threading.RLock()
        # instances whose container is being committed to an image (no start/resize/delete meanwhile)
        self.busy: dict[str, str] = {}
        self.balloon = None             # set by the app: takes lent threads back before allocation
        self.membal = None              # set by the app: takes lent memory back before allocation
        vcpu.configure(settings.data_root)
        # CPU trees of instances that kept running across a node restart (the balloon resyncs them
        # with the live cpuset at its next tick)
        for i in self.state.list():
            if i.running and i.alloc and i.container:
                try:
                    a = Allocation.from_dict(i.alloc)
                    vcpu.sync(i.container, a.cpus, a.mems, a.mem_mib << 20)
                    if a.cpu_quota is not None:     # a start-up boost cut short by a node restart
                        docker_ops.apply_quota(i.container, a)
                        docker_ops.apply_io_limits(i.container, a)
                except (OSError, docker_ops.DockerError):
                    pass

    # ---- helpers --------------------------------------------------------
    def _inst_dir(self, iid: str) -> Path:
        return self.s.data_root / "instances" / iid

    def running_allocs(self, exclude: str | None = None) -> list[Allocation]:
        return [Allocation.from_dict(i.alloc) for i in self.state.list()
                if i.running and i.alloc and i.id != exclude]

    def _get(self, iid: str) -> Instance:
        inst = self.state.get(iid)
        if not inst:
            raise InstanceError("实例不存在", 404)
        return inst

    def _not_busy(self, iid: str) -> None:
        if iid in self.busy:
            raise InstanceError(f"{self.busy[iid]}，完成后再操作", 409)

    def _pick_ports(self) -> dict:
        taken = {p for i in self.state.list() for p in i.ports.values()}
        p = self.s.port_min
        while p + 2 <= self.s.port_max:
            trio = [p, p + 1, p + 2]
            if not taken.intersection(trio) and all(_port_free(x) for x in trio):
                return {"ssh": trio[0], "jupyter": trio[1], "app": trio[2]}
            p += 3
        raise InstanceError("端口用完了", 503)

    def _validate(self, spec: Spec) -> None:
        if spec.disk_gb < 1 or spec.disk_gb > self.s.max_disk_gb:
            raise InstanceError(f"数据盘 1–{self.s.max_disk_gb} GB")
        if spec.gpu.count > len(self.topo.gpus):
            raise InstanceError(f"这台机器只有 {len(self.topo.gpus)} 张卡")
        try:
            check_spec(spec.cpus, spec.mem_gb)
        except AllocationError as e:
            raise InstanceError(str(e))
        if spec.cpus > len(self.alloc.cpu_allocatable):
            raise InstanceError(f"这台机器最多分 {len(self.alloc.cpu_allocatable)} 个 CPU 线程")
        if spec.mem_gb > self.alloc.mem_allocatable_gb:
            raise InstanceError(f"这台机器最多分 {self.alloc.mem_allocatable_gb} GB 内存")
        self._normalize_gpu(spec)

    def _normalize_gpu(self, spec: Spec) -> None:
        """Turn the request into the exact limits it will run with, so the stored
        spec (and the platform's price) says what the instance gets."""
        g = spec.gpu
        if g.count <= 0 or not self.topo.gpus:
            g.count, g.share, g.mem_mib, g.sm_pct, g.frac = 0, 0, 0, 0, 0.0
            return
        card = min(c.memory_mib for c in self.topo.gpus)
        try:
            mem, sm = self.alloc.normalize(g, card)
        except AllocationError as e:
            raise InstanceError(str(e), 400)
        g.share = 0
        if mem is None:
            g.mem_mib, g.sm_pct, g.frac = 0, 0, float(g.count)
        else:
            g.mem_mib, g.sm_pct, g.frac = mem, sm, slice_frac(card, mem, sm, self.s.gpu_ctx_mib)

    # ---- lifecycle ------------------------------------------------------
    def create(self, iid: str, name: str, spec: Spec, password: str | None, ssh_pubkey: str | None,
               start: bool = True) -> Instance:
        with self.lock:
            if self.state.get(iid):
                raise InstanceError("实例 id 已存在", 409)
            spec.image = spec.image or self.s.default_image
            self._validate(spec)
            if not docker_ops.image_exists(spec.image):
                raise InstanceError(f"镜像 {spec.image} 不在这台机器上", 400)
            inst = Instance(id=iid, name=name, spec=spec.to_dict(), ports=self._pick_ports(),
                            password=password or _password(), created_at=time.time(), ssh_pubkey=ssh_pubkey)
            disks.create(self.s.data_root, iid, spec.disk_gb)
            self.state.save(inst)
            self.state.event(iid, "created", name)
        if start:
            try:
                return self.start(iid)
            except InstanceError as e:
                inst = self._get(iid)
                inst.note = f"已创建但未能开机：{e}"
                self.state.save(inst)
                raise
        return inst

    def start(self, iid: str, gpu_mode: str = "normal") -> Instance:
        with self.lock:
            inst = self._get(iid)
            self._not_busy(iid)
            if inst.running and docker_ops.is_running(inst.container or ""):
                return inst
            running = sum(1 for i in self.state.list() if i.running)
            if running >= self.s.max_running_instances:
                raise InstanceError(f"这台机器同时最多开 {self.s.max_running_instances} 个实例，现在已经开了 {running} 个", 409)
            spec = Spec.from_dict(inst.spec)
            if gpu_mode == "none":
                spec.gpu.count = 0
            prefer = Allocation.from_dict(inst.alloc) if inst.alloc else None
            idle = self.balloon.idle_threads() if self.balloon is not None else frozenset()
            try:
                alloc = self.alloc.allocate(spec, self.running_allocs(exclude=iid), prefer, idle=idle)
            except AllocationError as e:
                raise InstanceError(str(e), 409)
            if self.balloon is not None:
                self.balloon.release(alloc.held)
            if self.membal is not None:
                for rid in self.membal.make_room(alloc.mem_gb):
                    self.state.event(iid, "membal_made_room", f"开机前收回实例 {rid[:8]} 借用的内存")
            disks.mount(self.s.data_root, iid)
            sig = docker_ops.gpu_signature(alloc)
            name = docker_ops.container_name(iid)
            exists = docker_ops.exists(name)
            try:
                if exists and inst.container_gpus == sig:
                    docker_ops.update_resources(name, alloc)
                else:
                    image = spec.image
                    if exists:
                        # GPU config changed: carry the system disk over via a snapshot
                        image = docker_ops.snapshot(name, iid)
                        docker_ops.remove(name)
                    docker_ops.create(
                        iid=iid, hostname=inst.name, image=image, alloc=alloc, ports=inst.ports,
                        data_dir=disks.paths(self.s.data_root, iid)[1], inst_dir=self._inst_dir(iid),
                        vgpu_lib=self.s.vgpu_lib, password=inst.password, ssh_pubkey=inst.ssh_pubkey,
                    )
                    inst.container_gpus = sig
                # the HAMi shared region of the previous run may carry other limits
                stale = self._inst_dir(iid) / "hami" / "cudevshr.cache"
                if stale.exists():
                    stale.unlink()
                self._root_quota(iid, name)
                docker_ops.start(name)
                docker_ops.boot_boost(name, alloc)
                self._io_limits(iid, name, alloc)
            except docker_ops.DockerError as e:
                self.state.event(iid, "start_failed", str(e))
                raise InstanceError(f"容器启动失败：{e}", 500)
            inst.container = name
            inst.alloc = alloc.to_dict()
            inst.running = True
            inst.gpu_mode = gpu_mode
            inst.started_at = time.time()
            inst.note = None
            self.state.save(inst)
            self.state.event(iid, "started", f"gpu_mode={gpu_mode} cpus={alloc.cpu_quota if alloc.cpu_quota is not None else len(alloc.cpus)} "
                                             f"mem={alloc.mem_gb}G gpus={[(g.index, g.mem_limit_mib or 'whole', g.sm_limit_pct) for g in alloc.gpus]}")
            return inst

    def rotate_password(self, iid: str) -> dict:
        """New root password and Jupyter token (e.g. after the owner stops sharing)."""
        with self.lock:
            inst = self._get(iid)
            self._not_busy(iid)
            new = _password()
            docker_ops.write_secret(self._inst_dir(iid), new)
            name = inst.container or docker_ops.container_name(iid)
            restarted, foreign_keys = False, []
            if docker_ops.exists(name):
                if not docker_ops.has_secret_mount(name):
                    # made before the password file existed: its next start would set the old
                    # password again from the environment, so recreate it then (disk kept)
                    inst.container_gpus = ""
                if inst.running and docker_ops.is_running(name):
                    try:
                        restarted, keys = docker_ops.rotate_password(name, new)
                    except docker_ops.DockerError as e:
                        raise InstanceError(f"改密码失败：{e}", 500)
                    own = (inst.ssh_pubkey or "").strip()
                    foreign_keys = [k for k in keys if k != own]
            inst.password = new
            self.state.save(inst)
            self.state.event(iid, "password_rotated", "密码和 Jupyter 令牌已更换")
            return {"password": new, "running": inst.running, "jupyter_restarted": restarted,
                    "other_ssh_keys": len(foreign_keys)}

    def stop(self, iid: str, note: str | None = None) -> Instance:
        with self.lock:
            inst = self._get(iid)
            if inst.container and docker_ops.exists(inst.container):
                try:
                    docker_ops.stop(inst.container)
                except docker_ops.DockerError as e:
                    raise InstanceError(f"关机失败：{e}", 500)
            inst.running = False
            inst.note = note
            self.state.save(inst)
            self.state.event(iid, "stopped", note or "")
            return inst

    def force_stop(self, iid: str, reason: str) -> None:
        try:
            self.stop(iid, note=reason)
            self.state.event(iid, "force_stopped", reason)
        except InstanceError:
            pass

    def resize(self, iid: str, spec: Spec) -> Instance:
        """Change cpus / mem / gpu / disk of a stopped instance (disk can only grow)."""
        with self.lock:
            inst = self._get(iid)
            self._not_busy(iid)
            if inst.running:
                raise InstanceError("先关机再改配置", 409)
            old = Spec.from_dict(inst.spec)
            spec.image = old.image
            self._validate(spec)
            if spec.disk_gb < old.disk_gb:
                raise InstanceError("数据盘只能扩容不能缩")
            if spec.disk_gb > old.disk_gb:
                disks.resize(self.s.data_root, iid, spec.disk_gb)
            inst.spec = spec.to_dict()
            self.state.save(inst)
            self.state.event(iid, "resized", str(inst.spec))
            return inst

    def delete(self, iid: str) -> None:
        with self.lock:
            inst = self._get(iid)
            self._not_busy(iid)
            if inst.container and docker_ops.exists(inst.container):
                docker_ops.remove(inst.container)
            docker_ops.remove_image(f"surplus-snap/{iid[:12]}:latest")
            disks.destroy(self.s.data_root, iid)
            self.state.delete(iid)
            self.state.event(iid, "deleted", "")

    # ---- reconciliation -------------------------------------------------
    # ---- images -----------------------------------------------------------
    @staticmethod
    def image_tag(image_id: str) -> str:
        return f"surplus-user/{image_id.replace('-', '')[:12]}:latest"

    def base_images(self) -> list[dict]:
        out = []
        for tag in docker_ops.list_tags(self.s.base_image_repos):
            try:
                out.append({**docker_ops.image_info(tag), "default": tag == self.s.default_image})
            except docker_ops.DockerError:
                pass
        return out

    def save_image(self, image_id: str, iid: str) -> dict:
        """Commit a stopped instance's system disk (not the data disk) to a new image.
        Runs in the background; the record goes saving -> ready | failed."""
        with self.lock:
            inst = self._get(iid)
            self._not_busy(iid)
            if self.state.image_get(image_id):
                raise InstanceError("镜像 id 已存在", 409)
            if inst.running:
                raise InstanceError("先关机再保存镜像（和开机时保存相比，关机保存不会漏掉正在写的文件）", 409)
            if not inst.container or not docker_ops.exists(inst.container):
                raise InstanceError("这个实例还没开过机，系统盘里没有可保存的内容", 409)
            img = {"id": image_id, "tag": self.image_tag(image_id), "instance_id": iid,
                   "status": "saving", "created_at": time.time()}
            self.state.image_save(img)
            self.busy[iid] = "正在保存镜像"
            self.state.event(iid, "image_saving", img["tag"])
        threading.Thread(target=self._commit, args=(img, inst.container), daemon=True,
                         name=f"commit-{iid[:8]}").start()
        return img

    def _commit(self, img: dict, container: str) -> None:
        iid = img["instance_id"]
        try:
            docker_ops.commit_image(container, img["tag"])
            img.update(status="ready", size_gb=docker_ops.image_info(img["tag"])["size_gb"])
            self.state.event(iid, "image_saved", f"{img['tag']} {img['size_gb']} GB")
        except Exception as e:  # docker error, timeout, disk full ...
            img.update(status="failed", error=str(e)[-500:])
            self.state.event(iid, "image_failed", img["error"])
        finally:
            img["done_at"] = time.time()
            self.state.image_save(img)
            self.busy.pop(iid, None)

    def delete_image(self, image_id: str) -> None:
        with self.lock:
            img = self.state.image_get(image_id)
            if not img:
                raise InstanceError("镜像不存在", 404)
            if img["status"] == "saving":
                raise InstanceError("镜像还在保存，完成后再删", 409)
            users = [i.name for i in self.state.list() if i.spec.get("image") == img["tag"]]
            if users:
                raise InstanceError(f"还有实例用着这个镜像：{'、'.join(users)}；先释放这些实例", 409)
            if docker_ops.image_exists(img["tag"]):
                try:
                    docker_ops.docker("rmi", img["tag"], timeout=600)
                except docker_ops.DockerError as e:
                    raise InstanceError(f"删除镜像失败：{e}", 500)
            self.state.image_delete(image_id)

    def _io_limits(self, iid: str, name: str, alloc: Allocation) -> None:
        if alloc.cpu_quota is None:
            return
        try:
            docker_ops.apply_io_limits(name, alloc)
        except (OSError, docker_ops.DockerError) as e:
            self.state.event(iid, "io_limit_failed", str(e)[:300])

    def _root_quota(self, iid: str, name: str) -> None:
        """Hard system-disk limit where the filesystem allows it; never blocks a start."""
        try:
            note = rootquota.apply(iid, docker_ops.container_id(name), self.s.rootfs_soft_limit_gb)
            if note:
                self.state.event(iid, "rootfs_quota", note)
        except Exception as e:
            self.state.event(iid, "rootfs_quota_failed", repr(e)[:300])

    def quota_all(self) -> None:
        """At node start (e.g. right after the snapshots moved to XFS): every existing container."""
        for inst in self.state.list():
            name = inst.container or docker_ops.container_name(inst.id)
            if docker_ops.exists(name):
                self._root_quota(inst.id, name)

    def reconcile(self) -> None:
        """Mark instances whose container exited on its own (crash, `poweroff`, host reboot)."""
        with self.lock:
            for inst in self.state.list():
                if inst.running and not docker_ops.is_running(inst.container or ""):
                    inst.running = False
                    inst.note = inst.note or "容器已退出（实例内关机、进程崩溃或宿主机重启）"
                    self.state.save(inst)
                    self.state.event(inst.id, "exited", inst.note)

    def remount_all(self) -> None:
        # state.db holds instance passwords; instance dirs hold their disks
        for p in (self.s.data_root, self.s.state_db):
            try:
                p.chmod(0o700 if p.is_dir() else 0o600)
            except OSError:
                pass
        for inst in self.state.list():
            try:
                disks.mount(self.s.data_root, inst.id)
            except Exception as e:
                self.state.event(inst.id, "mount_failed", repr(e)[:300])
        # data disks and the XFS image holding the system disks (rootfs-xfs-migrate.sh)
        failed = disks.direct_io_all(self.s.data_root, [str(rootquota.ROOTFS_IMAGE)])
        if failed:
            self.state.event(None, "loop_dio_failed", " ".join(failed))
