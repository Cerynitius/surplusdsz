"""Node agent settings. Every value can be overridden with an environment
variable of the same name prefixed with SURPLUS_NODE_ (e.g. SURPLUS_NODE_TOKEN)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class NodeSettings(BaseSettings):
    # Shared secret the platform sends as "Authorization: Bearer <token>".
    token: str = "change-me"
    listen_host: str = "0.0.0.0"
    listen_port: int = 7700

    # Where instance data disks, HAMi caches and the state DB live.
    data_root: Path = Path("/var/lib/surplus-node")
    state_db: Path = Path("/var/lib/surplus-node/state.db")

    # HAMi-core hook library on the host; bind-mounted read-only into GPU instances.
    vgpu_lib: Path = Path("/opt/surplus/hami/libvgpu.so")

    # Host keeps these logical CPUs and this much RAM for itself.
    reserved_cpus: str = "0,44,22,66"
    reserved_mem_gb: int = 16

    # Host ports handed out to instances: 3 per instance (ssh, jupyter, app).
    port_min: int = 30000
    port_max: int = 39999

    # GPU slicing. Slices are any size: memory in MiB and an SM %. Every tenant
    # loses `gpu_ctx_mib` to its CUDA context, which HAMi does not count, so that
    # much is reserved per slice. `gpu_slices` only defines the quarter/half presets.
    gpu_slices: int = 4
    gpu_ctx_mib: int = 384
    gpu_min_mem_mib: int = 1024
    gpu_min_sm_pct: int = 10
    gpu_max_tenants: int = 8
    # Kill an instance whose processes use more than limit * factor + slack.
    gpu_overuse_factor: float = 1.05
    gpu_overuse_slack_mib: int = 256
    gpu_overuse_strikes: int = 3

    default_image: str = "surplus/base:cu126"
    # images offered as "base images" (every tag of these repos); saved user images live in surplus-user/
    base_image_repos: list[str] = ["surplus/base"]
    default_disk_gb: int = 50
    max_disk_gb: int = 500
    # Limit on the container's writable layer ("system disk"): hard (XFS project quota, see
    # rootquota.py) once the containerd snapshots live on XFS with prjquota, advisory before that.
    rootfs_soft_limit_gb: int = 50

    sample_interval_s: float = 10.0
    # overload guard (guard.py): stop containers in order when available memory stays under
    # max(guard_min_free_gb, guard_min_free_pct % of RAM) or memory pressure ("full" avg10) stays high
    guard_interval_s: float = 5.0
    guard_min_free_gb: float = 6.0
    guard_min_free_pct: float = 3.0
    guard_psi_full_pct: float = 40.0
    guard_strikes: int = 3              # consecutive bad checks before acting
    guard_cooldown_s: float = 45.0      # between two stops, so freed memory shows up
    max_running_instances: int = 32     # refuse to start more than this many at once
    # CPU balloon (balloon.py): lend idle threads to instances that fill theirs
    balloon_enabled: bool = True
    balloon_interval_s: float = 2.0
    balloon_idle_ticks: int = 5         # idle this many ticks before lending
    balloon_max_factor: float = 1.0     # borrowed threads <= this x guaranteed threads
    balloon_keep_threads: int = 2       # a lender always keeps this many of its own
    balloon_step: int = 4               # threads gained / returned per tick
    balloon_hungry_pressure: float = 0.10   # borrow only while tasks wait for CPU >= this share of the time
    cpu_idle_after_s: float = 600.0     # elastic CPU: idle this long -> cores may go to new instances
    # an instance on loaned cores whose owner is busy again and no free core to move to: cpu.max caps
    # it at its other threads + this share of each such thread. cpu.weight alone does not work here:
    # with core scheduling the two cookies alternate on the core about evenly whatever the weights
    # (12-13: weight 30 -> owner 31 % of the shared threads, weight 1 -> still ~50 %)
    cpu_squeezed_share: float = 0.2
    balloon_borrower_weight: int = 30   # cpu.weight while borrowing (owners 100): owner wins a lent thread at once
    # core scheduling (coresched.py): one cookie per instance, no two tenants on one core's hyperthreads
    coresched_enabled: bool = True
    coresched_interval_s: float = 2.0
    # memory balloon (membal.py): lend spare host RAM to instances at their limit; revocable
    membal_enabled: bool = True
    membal_interval_s: float = 1.0
    membal_step_gb: float = 2.0         # limit grows / shrinks by this much per tick
    membal_max_factor: float = 1.0      # borrowed memory <= this x guaranteed memory
    membal_max_loan_gb: float = 0.0     # absolute cap per instance on top of that; 0 = none (owner 12-13: in proportion only)
    membal_margin_gb: float = 8.0       # kept free above the guard floor before lending
    # elastic shrink: an instance under membal_idle_cores of CPU for membal_idle_after_s keeps only
    # membal_idle_keep_frac of its unused guaranteed memory reserved (the rest may be lent, revocably);
    # its memory.max stays at its guarantee, and it is back to the full reservation once busy
    membal_idle_after_s: float = 600.0
    membal_idle_cores: float = 0.05
    membal_idle_keep_frac: float = 0.5

    model_config = SettingsConfigDict(env_prefix="SURPLUS_NODE_", env_file="/etc/surplus-node.env", extra="ignore")

    @property
    def reserved_cpu_set(self) -> set[int]:
        return {int(x) for x in self.reserved_cpus.split(",") if x.strip()}


@lru_cache
def get_settings() -> NodeSettings:
    return NodeSettings()
