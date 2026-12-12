"""Saving instances as images: rules around running / busy / in-use (docker faked)."""

import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from surplus_node import manager as M
from surplus_node.state import Instance, State


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    calls = {"commit": [], "rmi": []}
    gate = threading.Event()

    def commit(name, tag):
        calls["commit"].append((name, tag))
        gate.wait(5)

    monkeypatch.setattr(M.docker_ops, "commit_image", commit)
    monkeypatch.setattr(M.docker_ops, "image_info", lambda tag: {"tag": tag, "size_gb": 12.3})
    monkeypatch.setattr(M.docker_ops, "exists", lambda name: True)
    monkeypatch.setattr(M.docker_ops, "image_exists", lambda tag: True)
    monkeypatch.setattr(M.docker_ops, "docker", lambda *a, **k: calls["rmi"].append(a) or "")
    m = M.Manager.__new__(M.Manager)
    m.s = NS(default_image="surplus/base:cu126", base_image_repos=["surplus/base"])
    m.state = State(tmp_path / "s.db")
    m.lock = threading.RLock()
    m.busy = {}
    m.balloon = None
    m.state.save(Instance(id="inst-00001", name="a", spec={"image": "surplus/base:cu126"}, ports={},
                          password="x" * 12, created_at=time.time(), container="sd-inst-00001"))
    return NS(m=m, calls=calls, gate=gate)


def wait_done(m, image_id):
    for _ in range(100):
        if m.state.image_get(image_id)["status"] != "saving":
            return m.state.image_get(image_id)
        time.sleep(0.02)
    raise AssertionError("still saving")


def test_running_instance_cannot_be_saved(mgr):
    inst = mgr.m.state.get("inst-00001"); inst.running = True; mgr.m.state.save(inst)
    with pytest.raises(M.InstanceError, match="先关机"):
        mgr.m.save_image("img-000001", "inst-00001")


def test_save_blocks_start_until_done_then_ready(mgr):
    img = mgr.m.save_image("img-000001", "inst-00001")
    assert img["status"] == "saving" and img["tag"] == "surplus-user/img000001:latest"
    with pytest.raises(M.InstanceError, match="正在保存镜像"):
        mgr.m.start("inst-00001")
    with pytest.raises(M.InstanceError, match="正在保存镜像"):
        mgr.m.delete("inst-00001")
    mgr.gate.set()
    done = wait_done(mgr.m, "img-000001")
    assert done["status"] == "ready" and done["size_gb"] == 12.3
    assert "inst-00001" not in mgr.m.busy
    assert mgr.calls["commit"] == [("sd-inst-00001", "surplus-user/img000001:latest")]


def test_failed_commit_is_recorded_and_unblocks(mgr, monkeypatch):
    def boom(name, tag):
        raise M.docker_ops.DockerError("no space left on device")
    monkeypatch.setattr(M.docker_ops, "commit_image", boom)
    mgr.m.save_image("img-000002", "inst-00001")
    done = wait_done(mgr.m, "img-000002")
    assert done["status"] == "failed" and "no space" in done["error"]
    assert "inst-00001" not in mgr.m.busy


def test_image_in_use_cannot_be_deleted(mgr):
    mgr.gate.set()
    mgr.m.save_image("img-000003", "inst-00001")
    wait_done(mgr.m, "img-000003")
    mgr.m.state.save(Instance(id="inst-00002", name="b", spec={"image": "surplus-user/img000003:latest"},
                              ports={}, password="x" * 12, created_at=time.time()))
    with pytest.raises(M.InstanceError, match="还有实例用着"):
        mgr.m.delete_image("img-000003")
    mgr.m.state.delete("inst-00002")
    mgr.m.delete_image("img-000003")
    assert mgr.m.state.image_get("img-000003") is None
    assert ("rmi", "surplus-user/img000003:latest") in mgr.calls["rmi"]


def test_node_init_matches_image_init():
    """The node mounts its copy of surplus-init over the image's: keep both identical."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    node = (root / "node/surplus_node/assets/surplus-init").read_text()
    image = (root / "images/base/surplus-init").read_text()
    assert node == image
