# Instance base image: Ubuntu 24.04 + Python 3.12 venv with PyTorch 2.14.1 (CUDA 12.6,
# still built for Volta sm_70) + JupyterLab + sshd.
# Build on the node with the wheels already downloaded (the node's network is slow):
#   docker build -t surplus/base:cu126 --build-context wheels=$HOME/surplus-wheels images/base
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive TZ=Asia/Shanghai LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    PATH=/opt/venv/bin:$PATH PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    HF_ENDPOINT=https://hf-mirror.com

RUN sed -i 's#http://archive.ubuntu.com#http://mirrors.tuna.tsinghua.edu.cn#; s#http://security.ubuntu.com#http://mirrors.tuna.tsinghua.edu.cn#' \
        /etc/apt/sources.list.d/ubuntu.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
        openssh-server python3 python3-venv python3-dev python3-pip build-essential \
        git git-lfs curl wget ca-certificates vim nano tmux screen htop less unzip zip rsync \
        iproute2 iputils-ping procps tzdata locales sudo psmisc lsof \
 && rm -rf /var/lib/apt/lists/* \
 && sed -i 's/^#\?PermitRootLogin .*/PermitRootLogin yes/; s/^#\?PasswordAuthentication .*/PasswordAuthentication yes/; s/^AcceptEnv/#AcceptEnv/' /etc/ssh/sshd_config \
 && rm -f /etc/ssh/ssh_host_*

RUN --mount=type=bind,from=wheels,target=/wheels \
    python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --no-index -f /wheels \
        "torch==2.14.1+cu126" "torchvision==0.29.1+cu126" \
        jupyterlab ipywidgets numpy pandas matplotlib scipy scikit-learn tqdm tensorboard \
        transformers accelerate datasets peft safetensors sentencepiece \
 && /opt/venv/bin/pip config --site set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple

# transformers would fetch "hub kernels" from huggingface.co when loading a quantized model
# (load_in_4bit etc.); through the mirror that download fails with 401 and the load aborts.
# Off: the plain PyTorch layers are used. `from_pretrained(..., use_kernels=True)` still opts in.
ENV DISABLE_KERNEL_MAPPING=1
COPY surplus-init /usr/local/bin/surplus-init
# fresh host keys per instance, generated on first boot
RUN chmod +x /usr/local/bin/surplus-init \
 && printf '#!/bin/sh\n[ -f /etc/ssh/ssh_host_ed25519_key ] || ssh-keygen -A\n' > /usr/local/bin/surplus-hostkeys \
 && chmod +x /usr/local/bin/surplus-hostkeys \
 && sed -i '2i /usr/local/bin/surplus-hostkeys' /usr/local/bin/surplus-init

WORKDIR /root
EXPOSE 22 8888 6006
# the platform shows JupyterLab links only for images with surplus.jupyter="1"
LABEL surplus.jupyter="1" surplus.title="PyTorch + CUDA 12.6 + JupyterLab（默认）"
CMD ["/usr/local/bin/surplus-init"]
