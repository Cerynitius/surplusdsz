"""GPU containers get explicit --device rules, so a host `systemctl daemon-reload` keeps their GPUs."""
import subprocess
from pathlib import Path

from surplus_node import docker_ops

SMI = "GPU-aaaa, 00000000:02:00.0\nGPU-bbbb, 00000000:03:00.0\n"


def test_device_args_name_the_instance_cards_and_control_nodes(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, SMI, ""))
    minors = {"/proc/driver/nvidia/gpus/0000:02:00.0/information": "Model: V100\nDevice Minor: \t 0\n",
              "/proc/driver/nvidia/gpus/0000:03:00.0/information": "Model: V100\nDevice Minor: \t 1\n"}
    monkeypatch.setattr(Path, "read_text", lambda self: minors[str(self)])
    monkeypatch.setattr(docker_ops.os.path, "exists", lambda p: p != "/dev/nvidia-modeset")
    args = docker_ops.nvidia_device_args(["GPU-bbbb"])
    devs = args[1::2]
    assert args[0::2] == ["--device"] * len(devs)
    assert devs == ["/dev/nvidia1", "/dev/nvidiactl", "/dev/nvidia-uvm", "/dev/nvidia-uvm-tools"]
    assert "/dev/nvidia0" not in devs          # never the other tenant's card


def test_both_cards_for_a_two_card_instance(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, SMI, ""))
    monkeypatch.setattr(Path, "read_text",
                        lambda self: "Device Minor: 0\n" if "02:00.0" in str(self) else "Device Minor: 1\n")
    monkeypatch.setattr(docker_ops.os.path, "exists", lambda p: True)
    devs = docker_ops.nvidia_device_args(["GPU-aaaa", "GPU-bbbb"])[1::2]
    assert devs[:2] == ["/dev/nvidia0", "/dev/nvidia1"]
