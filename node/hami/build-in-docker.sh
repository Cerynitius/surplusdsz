#!/bin/sh
# Build HAMi-core libvgpu.so (Release, same hook options as build.sh) inside ubuntu:24.04.
# usage: build-in-docker.sh <HAMi-core src dir> <out dir>
# CUDA 12.6 headers/stubs (same as the production build) are unpacked from NVIDIA
# cuda-driver-dev / cuda-nvml-dev / cuda-cudart-dev / cuda-crt 12.6 debs (developer.download.nvidia.cn) into ~/hami-build/cuda126.
set -e
SRC=$(cd "$1"; pwd)
OUT=$(mkdir -p "$2"; cd "$2"; pwd)
CUDA=${CUDA:-$HOME/hami-build/cuda126/usr/local/cuda-12.6/targets/x86_64-linux}
docker run --rm --network host \
  -v "$SRC":/orig:ro -v "$CUDA":/usr/local/cuda:ro -v "$OUT":/out \
  ubuntu:24.04 bash -ec '
    sed -i "s@http://archive.ubuntu.com@http://mirrors.tuna.tsinghua.edu.cn@; s@http://security.ubuntu.com@http://mirrors.tuna.tsinghua.edu.cn@" /etc/apt/sources.list.d/ubuntu.sources
    apt-get update -qq >/dev/null
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends cmake make gcc g++ libc6-dev libvulkan-dev git ca-certificates >/dev/null
    git config --global --add safe.directory /src
    export LIBRARY_PATH=/usr/local/cuda/lib/stubs
    # test/ needs nvcc (FindCUDA); only the library is built, from a copy without it.
    cp -r /orig /src && sed -i "/add_subdirectory(test)/d" /src/CMakeLists.txt
    # Production default: processes started without CUDA_DEVICE_MEMORY_SHARED_CACHE (ssh/su shells)
    # must still join the instance region, which is bind-mounted at /var/run/hami.
    sed -i "s@\"/tmp/cudevshr.cache\"@\"/var/run/hami/cudevshr.cache\"@" /src/src/multiprocess/multiprocess_memory_limit.h
    grep -q "CACHE_DEFAULT  *\"/var/run/hami/cudevshr.cache\"" /src/src/multiprocess/multiprocess_memory_limit.h
    # Production also reads LIBCUDA_LOG_LEVEL at load time, so processes that never call
    # cuInit (nvidia-smi, NVML tools) honor LIBCUDA_LOG_LEVEL=0 instead of printing warnings.
    printf "\n__attribute__((constructor)) static void surplus_log_init(void) { log_utils_init(); }\n" >> /src/src/libvgpu.c
    cmake -S /src -B /tmp/b -DDLSYM_HOOK_ENABLE=1 -DMULTIPROCESS_LIMIT_ENABLE=1 \
          -DHOOK_MEMINFO_ENABLE=1 -DHOOK_NVML_ENABLE=1 -DCMAKE_BUILD_TYPE=Release -DTEST_DEVICE_ID=0 >/tmp/cmake.log
    make -C /tmp/b -j8 vgpu 2>&1 | grep -E "warning|error|Built target" || true
    cp /tmp/b/libvgpu.so /out/libvgpu.so
    chown '"$(id -u):$(id -g)"' /out/libvgpu.so'
ls -la "$OUT/libvgpu.so"
