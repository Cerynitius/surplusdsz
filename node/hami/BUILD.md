# libvgpu.so (HAMi-core + NVML process isolation)

Source: HAMi-core upstream `b46abc6` plus `surplus-nvml-isolation.patch` (this directory).

## Build (on e5-x99)

```sh
cd ~/src/HAMi-core            # b46abc6
git apply surplus-nvml-isolation.patch
~/hami-build/build-in-docker.sh ~/src/HAMi-core ~/hami-build/candidate
```

`build-in-docker.sh` (copy in this directory) builds inside `ubuntu:24.04` with apt from the tuna mirror,
against CUDA 12.6 headers and stubs unpacked from these NVIDIA debs (developer.download.nvidia.cn) into
`~/hami-build/cuda126`:

```
cuda-driver-dev-12-6_12.6.77-1_amd64.deb   cuda-nvml-dev-12-6_12.6.77-1_amd64.deb
cuda-cudart-dev-12-6_12.6.77-1_amd64.deb   cuda-crt-12-6_12.6.85-1_amd64.deb
for d in ~/hami-build/debs126/*.deb; do dpkg-deb -x "$d" ~/hami-build/cuda126; done
```

Options are the ones in upstream `build.sh` (DLSYM_HOOK, MULTIPROCESS_LIMIT, HOOK_MEMINFO, HOOK_NVML, Release).
The script adds the two production changes on top:

- shared-region default path `/var/run/hami/cudevshr.cache` (instead of `/tmp/cudevshr.cache`);
- a constructor calling `log_utils_init()`, so `LIBCUDA_LOG_LEVEL=0` also silences processes that never call cuInit (nvidia-smi).

With CUDA 12.6 headers and no patch, the result matches the production `/opt/surplus/hami/libvgpu.so`
(md5 `ce4acd9b...`). It has the same exports, an identical `.text` instruction stream, and identical `.rodata`/`.data`.
CUDA 13 headers drop eight unversioned exports, so do not use them.

## What the patch does (inside a container that loads the lib)

- All NVML process lists contain only this container's processes, and the counts reflect that. This covers
  Compute/Graphics/MPS RunningProcesses v1/v2/v3, RunningProcessDetailList, ProcessUtilization,
  ProcessesUtilizationInfo, AccountingPids and AccountingStats.
  "Own" means the PID has a slot in the instance's shared region (host PID or container PID).
  PIDs are returned as container PIDs.
- `nvidia-smi` gets its process table from the private `nvmlInternalGetExportTable`. Slots 213/214/215 of that
  table are wrapped the same way and the process name is filled in from `/proc/<pid>/cmdline`.
  The slot numbers and the entry layout are verified for driver **580.196.07** only. On any other driver the table
  is passed through unchanged with a warning, and nvidia-smi's table falls back to upstream behaviour.
- UtilizationRates, EncoderUtilization and DecoderUtilization report the sum of this container's per-process
  samples over the last 1 s, capped at 100. They report 0 when the container has no process.
  `GetSamples` returns NOT_SUPPORTED for the utilization sample types.
- On sliced cards (`CUDA_DEVICE_MEMORY_LIMIT_<i>` set), power and energy return NOT_SUPPORTED. That covers
  PowerUsage, TotalEnergyConsumption, the power/energy FieldValues and the power samples.
  Temperature, clocks, fan, P-state and power limits stay visible.

## After a driver upgrade

Re-check the nvidia-smi table: run a job in a test container and look at `nvidia-smi` there.
If the process table again says "No running processes found" while `--query-compute-apps` lists the job,
the export table has changed. To find the new slots, break on the process-list functions reached through
`nvmlInternalGetExportTable` with gdb. Then update `SMI_TABLE_DRIVER`, `SMI_TABLE_SIZE`, the slot list and
the entry layout in `src/nvml/nvml_entry.c`.

## How it was tested (e5-x99, 2026-12-13)

Throwaway `docker run --rm` containers on one V100 used the same flags as `docker_ops.create`: preload,
`/var/run/hami` dir, `CUDA_DEVICE_MEMORY_LIMIT_0=2048m`, `CUDA_DEVICE_SM_LIMIT_0=50` and `surplus/base:cu126`.
Another tenant's 11 GB job was running on the same card. Each check was run with the production lib and with the candidate:

- nvidia-smi table, `--query-compute-apps`, `--query-gpu`, `pmon`, `dmon`, `-q -d PIDS,UTILIZATION,POWER,ACCOUNTING`
  and `--query-accounted-apps`;
- ctypes calls of every public NVML function listed above;
- with no own process, with a 1 GiB torch job in the same container, and from a second container on the same card;
- OOM above the limit (2.5 GiB allocation against 2 GiB);
- `surplus/base:lite`, two sliced GPUs in one container, and a whole-card container with the lib and no limits.
